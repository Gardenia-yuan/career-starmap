"""Three-stage resume-to-JD matching service.

Stages:
1. Hybrid recall through the evidence store.
2. Concurrent, bounded LLM semantic reranking of recalled JD candidates.
3. Deterministic ATS scoring, followed by weighted score fusion.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from typing import Any, Optional

from app.agents import BaseAgent, LLMFactory
from app.models import JDMatchResult, MatchResponse, MatchScore, ResumeData
from app.prompts.job_rerank import JOB_RERANK_SYSTEM_PROMPT, JOB_RERANK_TASK_PROMPT
from app.services.ats_scorer import compute_ats_score, get_resume_text
from rag.evidence_store import EvidenceStore
from rag.models import JobRecord

logger = logging.getLogger(__name__)

LLM_WEIGHT = 0.40
ATS_WEIGHT = 0.35
HYBRID_WEIGHT = 0.25
DEFAULT_RERANK_BATCH_SIZE = 5
DEFAULT_MAX_CONCURRENCY = 3


def _hybrid_rank_score(index: int, total: int) -> float:
    """Convert the hybrid retrieval rank to a transparent 0-100 score."""
    if total <= 1:
        return 100.0
    return round(max(0.0, 100.0 * (1.0 - index / (total - 1))), 1)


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
    ) -> None:
        self.evidence_store = evidence_store
        self._no_llm = not use_llm
        self._llm: Any = None
        self._agent: Optional[BaseAgent] = None
        self.rerank_batch_size = max(1, rerank_batch_size)
        self.max_concurrency = max(1, max_concurrency)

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
    ) -> tuple[str, list[JobRecord]]:
        resume_text = get_resume_text(resume)
        query = " ".join(piece for piece in (target_role, resume_text) if piece).strip()
        if not query:
            return resume_text, []
        candidate_k = max(top_k, top_k * 2)
        return resume_text, self.evidence_store.retrieve(query, k=candidate_k)

    async def match_async(
        self,
        resume: ResumeData,
        top_k: int = 10,
        target_role: Optional[str] = None,
    ) -> MatchResponse:
        """Run all matching stages and return results sorted by fused score."""
        if top_k < 1:
            return MatchResponse(resume=resume, matches=[], total_jds_considered=0)

        resume_text, candidates = self._retrieve_candidates(resume, top_k, target_role)
        if not candidates:
            return MatchResponse(resume=resume, matches=[], total_jds_considered=0)

        ats_results = {jd.evidence_id: compute_ats_score(resume, jd) for jd in candidates}
        llm_outputs = await self.rerank_candidates(resume_text, candidates, target_role)
        matches: list[JDMatchResult] = []
        for index, jd in enumerate(candidates):
            ats = ats_results[jd.evidence_id]
            llm_output = llm_outputs.get(jd.evidence_id, {})
            # When LLM is unavailable, ATS becomes the semantic-score fallback.
            llm_score = _bounded_score(llm_output.get("overall_score"), ats["overall"])
            hybrid_score = _hybrid_rank_score(index, len(candidates))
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
    "LLM_WEIGHT",
    "ATS_WEIGHT",
    "HYBRID_WEIGHT",
    "_hybrid_rank_score",
]
