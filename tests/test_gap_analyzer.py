"""Unit tests for Phase 4 requirement mapping and skill gap analysis."""

from __future__ import annotations

from app.agents.skill_gap_identifier import SkillGapIdentifier
from app.agents.skill_requirement_mapper import SkillRequirementMapper
from app.models import (
    Education,
    LevelCurrent,
    LevelRequired,
    ResumeData,
    SkillRequirement,
    SkillRequirements,
)
from app.services.gap_analyzer import GapAnalyzer
from rag.models import JobRecord


class FakeAgent:
    def __init__(self, response):
        self.response = response
        self.calls = []

    def invoke(self, input_dict, task_prompt):
        self.calls.append({"input": input_dict, "task_prompt": task_prompt})
        return self.response


class StubEvidenceStore:
    def __init__(self, records):
        self.records = records
        self.queries = []

    def retrieve(self, query, k=5):
        self.queries.append((query, k))
        return self.records[:k]


def test_requirement_mapper_deduplicates_and_limits_to_ten() -> None:
    fake = FakeAgent(
        {
            "skill_requirements": [
                {"name": "Python", "required_level": "advanced"},
                {"name": " python ", "required_level": "beginner"},
                {"name": "Docker", "required_level": "intermediate"},
                {"name": "Kubernetes", "required_level": "intermediate"},
                {"name": "Kafka", "required_level": "intermediate"},
                {"name": "Redis", "required_level": "intermediate"},
                {"name": "MySQL", "required_level": "intermediate"},
                {"name": "FastAPI", "required_level": "beginner"},
                {"name": "Linux", "required_level": "intermediate"},
                {"name": "Git", "required_level": "beginner"},
                {"name": "Microservices", "required_level": "advanced"},
                {"name": "Cloud", "required_level": "beginner"},
            ]
        }
    )
    mapper = SkillRequirementMapper(agent=fake)

    result = mapper.map_job_requirements(
        "后端工程师",
        "需要 Python、Docker、Kubernetes、Kafka、Redis、MySQL、FastAPI、Linux 和 Git；"
        "微服务与 Cloud 属于无词表候选。",
    )

    assert len(result.skill_requirements) == 10
    assert [item.name for item in result.skill_requirements].count("Python") == 1
    assert "目标岗位：后端工程师" in fake.calls[0]["input"]["job_description"]
    assert '"Python"' in fake.calls[0]["input"]["candidate_skills"]
    assert "Microservices" not in {item.name for item in result.skill_requirements}


def test_requirement_mapper_scans_aliases_to_canonical_candidates() -> None:
    fake = FakeAgent({"skill_requirements": [{"name": "Python", "required_level": "beginner"}]})
    mapper = SkillRequirementMapper(agent=fake)

    candidates = mapper.scan_candidate_skills("使用 python3、K8s 和 Google 服务")

    assert "Python" in candidates
    assert "Kubernetes" in candidates
    assert "Go" not in candidates


def test_gap_identifier_reconciles_missing_and_inconsistent_items() -> None:
    fake = FakeAgent(
        {
            "skill_gaps": [
                {
                    "name": "Python",
                    "is_gap": False,
                    "required_level": "beginner",
                    "current_level": "intermediate",
                    "reason": "有 Python 项目经验",
                    "level_confidence": "high",
                }
            ]
        }
    )
    identifier = SkillGapIdentifier(agent=fake)
    requirements = SkillRequirements(
        skill_requirements=[
            SkillRequirement(name="Python", required_level=LevelRequired.advanced),
            SkillRequirement(name="Docker", required_level=LevelRequired.intermediate),
        ]
    )
    resume = ResumeData(technical_skills=["Python"], education=[Education(institution="BUAA")])

    result = identifier.identify_skill_gaps(resume, requirements)
    by_name = {gap.name: gap for gap in result.skill_gaps}

    assert by_name["Python"].required_level == LevelRequired.advanced
    assert by_name["Python"].current_level == LevelCurrent.intermediate
    assert by_name["Python"].is_gap is True
    assert by_name["Docker"].current_level == LevelCurrent.unlearned
    assert by_name["Docker"].is_gap is True
    assert by_name["Docker"].level_confidence.value == "low"


def test_gap_analyzer_retrieves_jd_and_calculates_match_rate() -> None:
    mapper_agent = FakeAgent(
        {
            "skill_requirements": [
                {"name": "Python", "required_level": "advanced"},
                {"name": "Docker", "required_level": "intermediate"},
            ]
        }
    )
    identifier_agent = FakeAgent(
        {
            "skill_gaps": [
                {
                    "name": "Python",
                    "is_gap": True,
                    "required_level": "advanced",
                    "current_level": "intermediate",
                    "reason": "有项目经验但深度不足",
                    "level_confidence": "high",
                },
                {
                    "name": "Docker",
                    "is_gap": True,
                    "required_level": "intermediate",
                    "current_level": "unlearned",
                    "reason": "简历未提及",
                    "level_confidence": "high",
                },
            ]
        }
    )
    store = StubEvidenceStore(
        [
            JobRecord(
                "jd_backend",
                "Python Backend Engineer",
                "Required: Python, Docker, microservices.",
                company="Example",
            )
        ]
    )
    analyzer = GapAnalyzer(
        evidence_store=store,
        requirement_mapper=SkillRequirementMapper(agent=mapper_agent),
        gap_identifier=SkillGapIdentifier(agent=identifier_agent),
    )
    resume = ResumeData(technical_skills=["Python"])

    result = analyzer.analyze(resume, "后端工程师")

    assert store.queries == [("后端工程师", 5)]
    assert result.target_role == "后端工程师"
    assert len(result.skill_gaps.skill_gaps) == 2
    assert result.overall_match_rate == 33.3
    assert "Python Backend Engineer" in mapper_agent.calls[0]["input"]["job_description"]


def test_gap_analyzer_rejects_blank_target_role() -> None:
    analyzer = GapAnalyzer(
        requirement_mapper=SkillRequirementMapper(
            agent=FakeAgent({"skill_requirements": [{"name": "Python", "required_level": "beginner"}]})
        ),
        gap_identifier=SkillGapIdentifier(
            agent=FakeAgent({"skill_gaps": []})
        ),
    )

    try:
        analyzer.analyze(ResumeData(), "  ")
    except ValueError as exc:
        assert "target_role" in str(exc)
    else:
        raise AssertionError("Expected a blank target role to be rejected.")

def test_retrieve_accuracy() -> None:
    gapAnalyzer = GapAnalyzer(evidence_store=EvidenceStore())
    records = gapAnalyzer.evidence_store.retrieve("计算机视觉", k=5)
    for record in records:
        print(f"Title: {record.title}\n")
