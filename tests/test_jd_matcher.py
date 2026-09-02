"""Unit tests for Phase 3 ATS scoring and three-stage job matching."""

from __future__ import annotations

import asyncio

import pytest

from app.models import Education, ResumeData, WorkExperience
from app.prompts.job_rerank import JOB_RERANK_TASK_PROMPT
from app.services.ats_scorer import (
    compute_ats_score,
    compute_keyword_match,
    compute_skills_coverage,
    compute_structure_completeness,
)
from app.services.matcher import (
    ATS_WEIGHT,
    HYBRID_WEIGHT,
    LLM_WEIGHT,
    JobMatcher,
    RETRIEVAL_MODE_FULL_RESUME_VECTOR,
    _normalise_retrieval_scores,
)
from rag.evidence_store import EvidenceStore
from rag.models import JobRecord


class StubRetriever:
    """In-memory retriever that avoids Chroma and network dependencies."""

    def __init__(self) -> None:
        self.documents = []
        self.queries: list[tuple[str, int, int | None]] = []
        self.vector_queries: list[tuple[str, int]] = []
        self.scores = [0.8, 0.4, 0.2]
        self.vector_retriever = self

    def add_documents(self, documents):
        self.documents.extend(documents)

    def search_with_scores(self, query: str, k: int = 12, candidate_k: int | None = None):
        self.queries.append((query, k, candidate_k))
        return list(zip(self.documents, self.scores, strict=False))[:k]

    def get_relevant_documents(self, query: str, k: int = 3):
        self.vector_queries.append((query, k))
        return list(zip(self.documents, self.scores, strict=False))[:k]


class FakeAgent:
    def __init__(self, scores: dict[str, float]) -> None:
        self.scores = scores
        self.inputs: list[dict[str, str]] = []

    def invoke(self, input_dict: dict[str, str], task_prompt: str):
        self.inputs.append(input_dict)
        assert task_prompt == JOB_RERANK_TASK_PROMPT
        return {"overall_score": self.scores[input_dict["job_title"]]}


@pytest.fixture
def resume() -> ResumeData:
    return ResumeData(
        summary="Python and Java backend engineer with five years of experience.",
        technical_skills=["Python", "Java", "MySQL", "Docker"],
        work_experience=[WorkExperience(company="Example", role="Engineer", years="2020-2025")],
        education=[Education(institution="BUAA", degree="Master", field="CS", years="2018-2020")],
    )


@pytest.fixture
def store() -> EvidenceStore:
    records = [
        JobRecord("jd_python", "Python Engineer", "Python, Docker and MySQL are required."),
        JobRecord("jd_java", "Java Engineer", "Java, Spring Cloud and MySQL are required."),
        JobRecord("jd_data", "Data Engineer", "Python, Spark and Kafka are required."),
    ]
    return EvidenceStore(records, retriever=StubRetriever())


class TestATSScorer:
    def test_three_metrics_and_weighted_score(self, resume: ResumeData) -> None:
        jd = JobRecord("jd", "Backend Engineer", "Python, Java, Docker and MySQL required.")
        result = compute_ats_score(resume, jd)

        assert result["sub_scores"] == {
            "keyword_match": 100.0,
            "skills_coverage": 100.0,
            "structure_completeness": 100.0,
        }
        assert result["overall"] == 100.0
        assert result["missing_skills"] == []

    def test_partial_skill_coverage(self, resume: ResumeData) -> None:
        jd_skills = ["Python", "Kubernetes"]

        assert compute_keyword_match(resume, jd_skills) == 50.0
        assert compute_skills_coverage(resume, jd_skills) == pytest.approx(20.0)

    def test_structure_completeness(self) -> None:
        sparse = ResumeData(summary="Only a summary", technical_skills=["Python"])
        assert compute_structure_completeness(sparse) == 50.0


class TestThreeStageMatcher:
    def test_normalise_retrieval_scores_preserves_positive_score_ratios(self) -> None:
        assert _normalise_retrieval_scores([0.08, 0.04, 0.02]) == [100.0, 50.0, 25.0]

    def test_normalise_retrieval_scores_handles_negative_relevance_scores(self) -> None:
        assert _normalise_retrieval_scores([-2.0, 0.0, 2.0]) == [0.0, 50.0, 100.0]

    def test_no_llm_falls_back_to_ats(self, resume: ResumeData, store: EvidenceStore) -> None:
        matcher = JobMatcher(store, use_llm=False)
        result = matcher.match(resume, top_k=2, target_role="后端工程师")

        assert len(result.matches) == 2
        assert result.total_jds_considered == 3
        assert store.retriever.queries[0][0].startswith("后端工程师")
        for item in result.matches:
            assert item.match_score.llm_score == item.match_score.ats_score
            expected = round(
                LLM_WEIGHT * item.match_score.llm_score
                + ATS_WEIGHT * item.match_score.ats_score
                + HYBRID_WEIGHT * item.match_score.hybrid_score,
                1,
            )
            assert item.match_score.overall == expected

    def test_match_uses_fused_retrieval_scores(
        self, resume: ResumeData, store: EvidenceStore
    ) -> None:
        store.retriever.scores = [0.8, 0.79, 0.2]
        result = JobMatcher(store, use_llm=False).match(resume, top_k=3)

        hybrid_by_id = {
            item.evidence_id: item.match_score.hybrid_score
            for item in result.matches
        }
        assert hybrid_by_id == {
            "jd_python": 100.0,
            "jd_java": 98.4,
            "jd_data": 96.8,
        }

    def test_matcher_requests_the_configured_depth_for_each_field(
        self, resume: ResumeData, store: EvidenceStore
    ) -> None:
        JobMatcher(store, use_llm=False, field_candidate_k=100).match(resume, top_k=3)

        assert store.retriever.queries
        assert all(query[1:] == (100, 100) for query in store.retriever.queries)

    def test_field_depth_is_independent_from_the_fused_pool_size(
        self, resume: ResumeData, store: EvidenceStore
    ) -> None:
        JobMatcher(
            store,
            use_llm=False,
            field_candidate_k=10,
            fused_candidate_k=50,
        ).match(resume, top_k=3)

        assert store.retriever.queries
        assert all(query[1:] == (10, 10) for query in store.retriever.queries)

    def test_llm_batch_scores_all_candidates(self, resume: ResumeData, store: EvidenceStore) -> None:
        matcher = JobMatcher(store, rerank_batch_size=2, max_concurrency=2)
        fake_agent = FakeAgent(
            {"Python Engineer": 81.0, "Java Engineer": 64.0, "Data Engineer": 72.0}
        )
        matcher._agent = fake_agent
        result = asyncio.run(matcher.match_async(resume, top_k=3))

        assert len(fake_agent.inputs) == 3
        assert {input_data["job_title"] for input_data in fake_agent.inputs} == {
            "Python Engineer",
            "Java Engineer",
            "Data Engineer",
        }
        assert result.matches[0].title == "Python Engineer"
        assert all(0.0 <= item.match_score.llm_score <= 100.0 for item in result.matches)

    def test_invalid_llm_score_uses_ats_fallback(self, resume: ResumeData, store: EvidenceStore) -> None:
        matcher = JobMatcher(store)
        matcher._agent = FakeAgent(
            {"Python Engineer": 1000.0, "Java Engineer": -1.0, "Data Engineer": 70.0}
        )
        result = asyncio.run(matcher.match_async(resume, top_k=3))

        by_title = {item.title: item for item in result.matches}
        assert by_title["Python Engineer"].match_score.llm_score == 100.0
        assert by_title["Java Engineer"].match_score.llm_score == 0.0

    def test_empty_resume_is_not_retrieved(self, store: EvidenceStore) -> None:
        result = JobMatcher(store, use_llm=False).match(ResumeData(), top_k=3)
        assert result.matches == []
        assert result.total_jds_considered == 0

    def test_preference_filter_can_be_disabled_without_changing_query_fields(
        self, resume: ResumeData, store: EvidenceStore
    ) -> None:
        resume_with_preferences = resume.model_copy(
            update={"job_preferences": {"expected_work_city": "北京"}}
        )
        result = JobMatcher(
            store,
            use_llm=False,
            preference_filter_enabled=False,
        ).match(resume_with_preferences, top_k=2)

        assert len(result.matches) == 2
        assert len(store.retriever.queries) == 4

    def test_full_resume_vector_mode_uses_one_raw_text_query(self, resume: ResumeData, store: EvidenceStore) -> None:
        baseline_resume = resume.model_copy(update={"raw_text": "complete original resume text"})
        result = JobMatcher(
            store,
            use_llm=True,
            retrieval_mode=RETRIEVAL_MODE_FULL_RESUME_VECTOR,
        ).match(baseline_resume, top_k=3, target_role="Ignored role")

        assert store.retriever.vector_queries == [("complete original resume text", 3)]
        assert store.retriever.queries == []
        assert [item.match_score.overall for item in result.matches] == [100.0, 50.0, 25.0]
        assert all(item.match_score.ats_score == 0.0 for item in result.matches)
        assert all(item.match_score.llm_score == 0.0 for item in result.matches)
