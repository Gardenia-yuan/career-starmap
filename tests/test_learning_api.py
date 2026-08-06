"""API tests for Phase 5 learning-path generation."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from app.models import (
    Confidence,
    GapAnalysisResponse,
    LearnerProfile,
    LearningPath,
    LearningPlanResult,
    LearningResource,
    LearningSession,
    LevelCurrent,
    LevelRequired,
    ResumeData,
    SkillGap,
    SkillGaps,
    SkillRequirement,
    SkillRequirements,
    TopicItem,
)
from app.routers.learning import router


def _gap_analysis() -> GapAnalysisResponse:
    resume = ResumeData(summary="Python developer", technical_skills=["Python"])
    requirements = SkillRequirements(
        skill_requirements=[SkillRequirement(name="Django", required_level=LevelRequired.intermediate)]
    )
    gaps = SkillGaps(
        skill_gaps=[
            SkillGap(
                name="Django",
                is_gap=True,
                required_level=LevelRequired.intermediate,
                current_level=LevelCurrent.unlearned,
                reason="简历未提及 Django",
                level_confidence=Confidence.high,
            )
        ]
    )
    return GapAnalysisResponse(
        resume=resume,
        target_role="后端工程师",
        skill_requirements=requirements,
        skill_gaps=gaps,
        overall_match_rate=50.0,
    )


class FakeLearningPlanner:
    def __init__(self) -> None:
        self.calls: list[GapAnalysisResponse] = []

    def plan_from_gap_analysis(self, analysis: GapAnalysisResponse) -> LearningPlanResult:
        self.calls.append(analysis)
        profile = LearnerProfile(
            target_role=analysis.target_role,
            current_skills=["Python"],
            missing_skills=["Django"],
            profile_summary="已有 Python 基础。",
        )
        path = LearningPath(
            goal_role=analysis.target_role,
            total_sessions=1,
            total_estimated_hours=12,
            sessions=[
                LearningSession(
                    session_id=1,
                    title="Django 实践",
                    objectives=["完成一个后端服务"],
                    skills=["Django"],
                    estimated_hours=12,
                    topics=[
                        TopicItem(
                            name="Django",
                            estimated_minutes=720,
                            resources=[
                                LearningResource(
                                    title="Django 官方文档",
                                    url="https://docs.djangoproject.com/",
                                )
                            ],
                        )
                    ],
                )
            ],
        )
        return LearningPlanResult(learner_profile=profile, learning_path=path)


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(router)
    planner = FakeLearningPlanner()
    app.state.learning_planner = planner
    with TestClient(app) as test_client:
        yield test_client, planner


def test_learning_path_returns_profile_and_structured_sessions(client) -> None:
    test_client, planner = client
    analysis = _gap_analysis()
    response = test_client.post("/api/v1/plan/learning-path", json=analysis.model_dump(mode="json"))

    assert response.status_code == 200
    body = response.json()
    assert body["gap_analysis"]["target_role"] == "后端工程师"
    assert body["learner_profile"]["missing_skills"] == ["Django"]
    assert body["learning_path"]["sessions"][0]["topics"][0]["resources"][0]["url"].startswith(
        "https://docs.djangoproject.com/"
    )
    assert planner.calls == [analysis]


def test_learning_path_returns_503_without_initialized_planner() -> None:
    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as test_client:
        response = test_client.post(
            "/api/v1/plan/learning-path",
            json=_gap_analysis().model_dump(mode="json"),
        )

    assert response.status_code == 503
