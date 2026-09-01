"""Three-stage resume-to-JD matching service.

Stages:
1. Hybrid recall through the evidence store.
2. Concurrent, bounded LLM semantic reranking of recalled JD candidates.
3. Deterministic ATS scoring, followed by weighted score fusion.
"""

from __future__ import annotations

import asyncio
import logging
import math
from collections import defaultdict
from collections.abc import Sequence
from typing import Any, Optional

from app.agents import BaseAgent, LLMFactory
from app.models import JDMatchResult, MatchResponse, MatchScore, ResumeData
from app.prompts.job_rerank import JOB_RERANK_SYSTEM_PROMPT, JOB_RERANK_TASK_PROMPT
from app.services.ats_scorer import compute_ats_score, get_resume_text
from app.services.job_preference_filter import matches_job_preferences
from rag.evidence_store import EvidenceStore
from rag.models import JobRecord

logger = logging.getLogger(__name__)

LLM_WEIGHT = 0.00
ATS_WEIGHT = 0.58
HYBRID_WEIGHT = 0.42
DEFAULT_RERANK_BATCH_SIZE = 5
DEFAULT_MAX_CONCURRENCY = 3
DEFAULT_FIELD_CANDIDATE_K = 20
DEFAULT_FUSED_CANDIDATE_K = 50
RETRIEVAL_MODE_MULTI_FIELD_HYBRID = "multi_field_hybrid"
RETRIEVAL_MODE_FULL_RESUME_VECTOR = "full_resume_vector"
# Retrieval weights are applied only to the cross-field weighted RRF stage.
# Work/project context carries role responsibilities and delivered outcomes,
# so it should outweigh a bare list of technologies. The values are normalized
# again after empty fields are removed.
RETRIEVAL_FIELD_WEIGHTS: dict[str, float] = {
    "target_role": 0.15,
    "technical_skills": 0.25,
    "work_experience": 0.25,
    "projects": 0.25,
    "summary": 0.05,
    "education": 0.03,
    "certifications": 0.02,
}


def _normalise_retrieval_scores(raw_scores: Sequence[Any]) -> list[float]:
    """Convert backend-specific retrieval scores to the response's 0-100 scale.

    retrieve_with_scores can return small positive RRF scores when the local
    reranker is disabled, or BGE relevance scores when it is enabled. Neither
    is a stable global percentage. Positive scores are scaled against the best
    recalled candidate so their measured relative differences are preserved.
    Scores that include negative values use min-max scaling.
    """
    scores: list[float | None] = []
    for raw_score in raw_scores:
        try:
            score = float(raw_score)
            scores.append(score if math.isfinite(score) else None)
        except (TypeError, ValueError):
            scores.append(None)

    valid_scores = [score for score in scores if score is not None]
    if not valid_scores:
        return [0.0] * len(scores)

    best, worst = max(valid_scores), min(valid_scores)
    if best == worst:
        return [100.0 if score is not None else 0.0 for score in scores]

    if worst >= 0.0 and best > 0.0:
        return [
            round(100.0 * score / best, 1) if score is not None else 0.0
            for score in scores
        ]

    spread = best - worst
    return [
        round(100.0 * (score - worst) / spread, 1) if score is not None else 0.0
        for score in scores
    ]


def _bounded_score(value: Any, default: float = 0.0) -> float:
    """Convert arbitrary LLM output to a valid score without leaking bad data."""
    try:
        return round(min(100.0, max(0.0, float(value))), 1)
    except (TypeError, ValueError):
        return default


class JobMatcher:
    """Owns the retrieval, semantic reranking, ATS scoring and fusion pipeline."""

    def __init__(
        self,
        evidence_store: EvidenceStore,
        use_llm: bool = True,
        rerank_batch_size: int = DEFAULT_RERANK_BATCH_SIZE,
        max_concurrency: int = DEFAULT_MAX_CONCURRENCY,
        field_candidate_k: int = DEFAULT_FIELD_CANDIDATE_K,
        fused_candidate_k: int = DEFAULT_FUSED_CANDIDATE_K,
        retrieval_mode: str = RETRIEVAL_MODE_MULTI_FIELD_HYBRID,
        preference_filter_enabled: bool = True,
    ) -> None:
        if retrieval_mode not in {
            RETRIEVAL_MODE_MULTI_FIELD_HYBRID,
            RETRIEVAL_MODE_FULL_RESUME_VECTOR,
        }:
            raise ValueError(f"Unsupported retrieval mode: {retrieval_mode}")
        self.evidence_store = evidence_store
        self._no_llm = not use_llm
        self._llm: Any = None
        self._agent: Optional[BaseAgent] = None
        self.rerank_batch_size = max(1, rerank_batch_size)
        self.max_concurrency = max(1, max_concurrency)
        self.field_candidate_k = max(1, field_candidate_k)
        self.fused_candidate_k = max(1, fused_candidate_k)
        self.retrieval_mode = retrieval_mode
        self.preference_filter_enabled = preference_filter_enabled

    def _get_rerank_agent(self) -> Optional[BaseAgent]:
        """Create the agent lazily so local ATS-only use does not need an API key."""
        if self._no_llm:
            return None
        if self._agent is not None:
            return self._agent
        try:
            self._llm = self._llm or LLMFactory.create()
            self._agent = BaseAgent(
                model=self._llm,
                system_prompt=JOB_RERANK_SYSTEM_PROMPT,
                json_output=True,
                exclude_think=True,
            )
        except Exception as exc:
            logger.warning("LLM reranker initialization failed; using ATS fallback: %s", exc)
            self._no_llm = True
        return self._agent

    @staticmethod
    def _prompt_input(resume_text: str, jd: JobRecord, target_role: Optional[str]) -> dict[str, str]:
        return {
            "resume_text": resume_text[:12000],
            "target_role": (target_role or "无明确偏好")[:120],
            "job_title": jd.title[:500],
            "job_company": jd.company[:500],
            "job_city": jd.city[:200],
            "job_description": jd.description[:16000],
        }

    async def _score_one_with_llm(
        self,
        agent: BaseAgent,
        resume_text: str,
        jd: JobRecord,
        target_role: Optional[str],
        semaphore: asyncio.Semaphore,
    ) -> dict[str, Any]:
        """Run a blocking LangChain request on a worker thread under a concurrency cap."""
        async with semaphore:
            try:
                result = await asyncio.to_thread(
                    agent.invoke,
                    self._prompt_input(resume_text, jd, target_role),
                    JOB_RERANK_TASK_PROMPT,
                )
                if not isinstance(result, dict):
                    raise ValueError("rerank response is not a JSON object")
                return result
            except Exception as exc:
                logger.warning("LLM rerank failed for %s: %s", jd.evidence_id, exc)
                return {}

    async def rerank_candidates(
        self,
        resume_text: str,
        candidates: Sequence[JobRecord],
        target_role: Optional[str] = None,
    ) -> dict[str, dict[str, Any]]:
        """Rerank candidates in bounded asynchronous batches.

        A batch contains independent resume/JD pairs. Batches are issued in
        order, while requests within a batch execute concurrently. This keeps
        API pressure predictable and avoids one slow request blocking the
        event loop.
        """
        agent = self._get_rerank_agent()
        if agent is None or not candidates:
            return {}

        semaphore = asyncio.Semaphore(self.max_concurrency)
        scored: dict[str, dict[str, Any]] = {}
        for start in range(0, len(candidates), self.rerank_batch_size):
            batch = candidates[start : start + self.rerank_batch_size]
            outputs = await asyncio.gather(
                *(
                    self._score_one_with_llm(agent, resume_text, jd, target_role, semaphore)
                    for jd in batch
                )
            )
            for jd, output in zip(batch, outputs):
                if output:
                    scored[jd.evidence_id] = output
        return scored

    def _retrieve_candidates(
        self,
        resume: ResumeData,
        top_k: int,
        target_role: Optional[str],
    ) -> tuple[str, list[tuple[JobRecord, float]]]:
        """Recall jobs from independent resume dimensions and fuse by weighted RRF.

        A complete resume is a heterogeneous document: a long project
        description can otherwise drown out a short but important skill or
        target-role signal.  Each populated dimension is retrieved separately;
        only rank is fused so backend score scales do not affect the result.
        """
        resume_text = get_resume_text(resume)
        if self.retrieval_mode == RETRIEVAL_MODE_FULL_RESUME_VECTOR:
            query = str(getattr(resume, "raw_text", "")).strip() or resume_text
            if not query:
                return resume_text, []
            return resume_text, self.evidence_store.retrieve_vector_with_scores(query, k=top_k)

        queries = self._build_retrieval_queries(resume, target_role)
        if not queries:
            return resume_text, []

        # Each field recalls deeply before cross-field RRF fusion. A JD that
        # is weak in one field can still become relevant through evidence from
        # other resume dimensions, while the final scoring pool stays bounded.
        fused_candidate_k = max(top_k * 5, self.fused_candidate_k)
        field_candidate_k = self.field_candidate_k
        results_by_dimension = {}
        for dimension, (query, _weight) in queries.items():
            recalled = self.evidence_store.retrieve_with_scores(
                query,
                k=field_candidate_k,
                candidate_k=field_candidate_k,
            )
            if self.preference_filter_enabled:
                recalled = [
                    (record, score)
                    for record, score in recalled
                    if matches_job_preferences(record, resume.job_preferences)
                ]
            results_by_dimension[dimension] = recalled
        fused = self._fuse_retrieval_results(
            results_by_dimension,
            queries,
            fused_candidate_k,
        )
        return resume_text, fused

    def prefetch_retrieval_embeddings(
        self,
        resumes: Sequence[ResumeData],
        target_role: Optional[str] = None,
    ) -> None:
        """Batch-embed retrieval queries without changing retrieval semantics."""
        if self.retrieval_mode == RETRIEVAL_MODE_FULL_RESUME_VECTOR:
            queries = [
                str(getattr(resume, "raw_text", "")).strip() or get_resume_text(resume)
                for resume in resumes
            ]
        else:
            queries = [
                query
                for resume in resumes
                for query, _weight in self._build_retrieval_queries(resume, target_role).values()
            ]
        self.evidence_store.prefetch_query_embeddings(queries)

    @staticmethod
    def _build_retrieval_queries(
        resume: ResumeData,
        target_role: Optional[str],
    ) -> dict[str, tuple[str, float]]:
        """Build compact, semantically focused queries for populated fields."""

        def clean(value: Any) -> str:
            return " ".join(str(value or "").split()).strip()

        def unique(values: Sequence[Any]) -> list[str]:
            result: list[str] = []
            seen: set[str] = set()
            for value in values:
                text = clean(value)
                key = text.casefold()
                if text and key not in seen:
                    seen.add(key)
                    result.append(text)
            return result

        queries: dict[str, tuple[str, float]] = {}
        role = clean(target_role)
        if role:
            queries["target_role"] = (role, RETRIEVAL_FIELD_WEIGHTS["target_role"])

        skills = unique(getattr(resume, "technical_skills", []) or [])
        if skills:
            queries["technical_skills"] = (
                " ".join(skills),
                RETRIEVAL_FIELD_WEIGHTS["technical_skills"],
            )

        experiences: list[str] = []
        for experience in getattr(resume, "work_experience", []) or []:
            parts = [
                getattr(experience, "role", ""),
                getattr(experience, "description", ""),
                getattr(experience, "company", ""),
                getattr(experience, "years", ""),
            ]
            description = getattr(experience, "description", "")
            if isinstance(description, (list, tuple)):
                parts[1] = " ".join(unique(description))
            text = clean(" ".join(clean(part) for part in parts))
            if text:
                experiences.append(text)
        if experiences:
            queries["work_experience"] = (
                " ".join(unique(experiences)),
                RETRIEVAL_FIELD_WEIGHTS["work_experience"],
            )

        projects: list[str] = []
        for project in getattr(resume, "projects", []) or []:
            technologies = getattr(project, "technologies", []) or []
            if isinstance(technologies, (list, tuple)):
                technologies = " ".join(unique(technologies))
            text = clean(
                " ".join(
                    clean(part)
                    for part in (
                        getattr(project, "name", ""),
                        getattr(project, "description", ""),
                        technologies,
                    )
                )
            )
            if text:
                projects.append(text)
        if projects:
            queries["projects"] = (
                " ".join(unique(projects)),
                RETRIEVAL_FIELD_WEIGHTS["projects"],
            )

        summary = clean(getattr(resume, "summary", ""))
        if summary:
            queries["summary"] = (summary, RETRIEVAL_FIELD_WEIGHTS["summary"])

        education: list[str] = []
        for item in getattr(resume, "education", []) or []:
            text = clean(
                " ".join(
                    clean(getattr(item, field, ""))
                    for field in ("institution", "degree", "field", "years")
                )
            )
            if text:
                education.append(text)
        if education:
            queries["education"] = (
                " ".join(unique(education)),
                RETRIEVAL_FIELD_WEIGHTS["education"],
            )

        certifications = unique(getattr(resume, "certifications", []) or [])
        if certifications:
            queries["certifications"] = (
                " ".join(certifications),
                RETRIEVAL_FIELD_WEIGHTS["certifications"],
            )

        # Keep the original text as a last-resort query for partially parsed
        # resumes; structured dimensions remain the normal retrieval path.
        raw_text = clean(getattr(resume, "raw_text", ""))
        if not queries and raw_text:
            queries["raw_text"] = (raw_text, 1.0)

        return queries

    @staticmethod
    def _fuse_retrieval_results(
        results_by_dimension: dict[str, Sequence[tuple[JobRecord, float]]],
        queries: dict[str, tuple[str, float]],
        limit: int,
        rrf_k: int = 60,
    ) -> list[tuple[JobRecord, float]]:
        """Fuse per-dimension ranked results with weighted reciprocal rank."""
        populated = [dimension for dimension, results in results_by_dimension.items() if results]
        if not populated:
            return []

        weight_total = sum(queries[dimension][1] for dimension in populated)
        if weight_total <= 0:
            return []

        scores: defaultdict[str, float] = defaultdict(float)
        records: dict[str, JobRecord] = {}
        for dimension in populated:
            weight = queries[dimension][1] / weight_total
            seen_in_dimension: set[str] = set()
            for rank, item in enumerate(results_by_dimension[dimension], start=1):
                if not isinstance(item, (tuple, list)) or not item:
                    continue
                record = item[0]
                evidence_id = getattr(record, "evidence_id", "")
                if not evidence_id or evidence_id in seen_in_dimension:
                    continue
                seen_in_dimension.add(evidence_id)
                records.setdefault(evidence_id, record)
                scores[evidence_id] += weight / (rrf_k + rank)

        ordered_ids = sorted(
            records,
            key=lambda evidence_id: (-scores[evidence_id], evidence_id),
        )
        return [(records[evidence_id], scores[evidence_id]) for evidence_id in ordered_ids[:limit]]

    async def match_async(
        self,
        resume: ResumeData,
        top_k: int = 10,
        target_role: Optional[str] = None,
    ) -> MatchResponse:
        """Run all matching stages and return results sorted by fused score."""
        if top_k < 1:
            return MatchResponse(resume=resume, matches=[], total_jds_considered=0)

        resume_text, retrieved_candidates = self._retrieve_candidates(resume, top_k, target_role)
        if not retrieved_candidates:
            return MatchResponse(resume=resume, matches=[], total_jds_considered=0)

        candidates = [record for record, _ in retrieved_candidates]
        hybrid_scores = _normalise_retrieval_scores(
            [score for _, score in retrieved_candidates]
        )
        is_vector_baseline = self.retrieval_mode == RETRIEVAL_MODE_FULL_RESUME_VECTOR
        ats_results = {} if is_vector_baseline else {
            jd.evidence_id: compute_ats_score(resume, jd) for jd in candidates
        }
        llm_outputs = {} if is_vector_baseline else await self.rerank_candidates(
            resume_text, candidates, target_role
        )
        matches: list[JDMatchResult] = []
        for jd, hybrid_score in zip(candidates, hybrid_scores):
            ats = ats_results.get(
                jd.evidence_id,
                {"overall": 0.0, "skill_overlap": [], "missing_skills": []},
            )
            llm_output = llm_outputs.get(jd.evidence_id, {})
            if is_vector_baseline:
                llm_score = 0.0
                overall = hybrid_score
            else:
                # When LLM is unavailable, ATS becomes the semantic-score fallback.
                llm_score = _bounded_score(llm_output.get("overall_score"), ats["overall"])
                overall = (
                    LLM_WEIGHT * llm_score
                    + ATS_WEIGHT * ats["overall"]
                    + HYBRID_WEIGHT * hybrid_score
                )
            matches.append(
                JDMatchResult(
                    evidence_id=jd.evidence_id,
                    title=jd.title,
                    company=jd.company,
                    city=jd.city,
                    match_score=MatchScore(
                        hybrid_score=hybrid_score,
                        llm_score=llm_score,
                        ats_score=ats["overall"],
                        overall=round(overall, 1),
                    ),
                    skill_overlap=ats["skill_overlap"],
                    missing_skills=ats["missing_skills"],
                )
            )

        matches.sort(key=lambda item: item.match_score.overall, reverse=True)
        return MatchResponse(
            resume=resume,
            matches=matches[:top_k],
            total_jds_considered=len(candidates),
        )

    def match(
        self,
        resume: ResumeData,
        top_k: int = 10,
        target_role: Optional[str] = None,
    ) -> MatchResponse:
        """Synchronous convenience wrapper for scripts and unit tests."""
        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self.match_async(resume, top_k, target_role))
        raise RuntimeError("Call await match_async(...) from an async context.")


__all__ = [
    "JobMatcher",
    "DEFAULT_MAX_CONCURRENCY",
    "DEFAULT_RERANK_BATCH_SIZE",
    "DEFAULT_FIELD_CANDIDATE_K",
    "DEFAULT_FUSED_CANDIDATE_K",
    "RETRIEVAL_MODE_MULTI_FIELD_HYBRID",
    "RETRIEVAL_MODE_FULL_RESUME_VECTOR",
    "RETRIEVAL_FIELD_WEIGHTS",
    "LLM_WEIGHT",
    "ATS_WEIGHT",
    "HYBRID_WEIGHT",
    "_normalise_retrieval_scores",
]
