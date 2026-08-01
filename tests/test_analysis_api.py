"""API tests for the Phase 4 skill gap analysis route."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from app.models import (
    Confidence,
    GapAnalysisResponse,
    LevelCurrent,
    LevelRequired,
    ResumeData,
    SkillGap,
    SkillGaps,
    SkillRequirement,
    SkillRequirements,
)
from app.routers.analysis import router


class FakeGapAnalyzer:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    def analyze(self, resume, target_role, target_job_description=None):
        self.calls.append(
            {
                "resume": resume,
                "target_role": target_role,
                "target_job_description": target_job_description,
            }
        )
        requirements = SkillRequirements(
            skill_requirements=[
                SkillRequirement(name="Python", required_level=LevelRequired.advanced)
            ]
        )
        gaps = SkillGaps(
            skill_gaps=[
                SkillGap(
                    name="Python",
                    is_gap=True,
                    required_level=LevelRequired.advanced,
                    current_level=LevelCurrent.intermediate,
                    reason="项目经验深度不足",
                    level_confidence=Confidence.high,
                )
            ]
        )
        return GapAnalysisResponse(
            resume=resume,
            target_role=target_role,
            skill_requirements=requirements,
            skill_gaps=gaps,
            overall_match_rate=66.7,
        )


@pytest.fixture
def client(monkeypatch):
    app = FastAPI()
    app.include_router(router)
    analyzer = FakeGapAnalyzer()
    app.state.gap_analyzer = analyzer

    async def fake_convert(content: bytes, filename: str) -> str:
        assert content == b"resume-content"
        assert filename == "resume.pdf"
        return "# Resume"

    def fake_parse(markdown: str) -> ResumeData:
        assert markdown == "# Resume"
        return ResumeData(summary="Python developer", technical_skills=["Python"])

    monkeypatch.setattr("app.routers.analysis.convert_document", fake_convert)
    monkeypatch.setattr("app.routers.analysis.parse_markdown_to_resume", fake_parse)
    with TestClient(app) as test_client:
        yield test_client, analyzer


def test_analyze_gap_returns_structured_response(client) -> None:
    test_client, analyzer = client
    response = test_client.post(
        "/api/v1/analyze/gap",
        files={"file": ("resume.pdf", b"resume-content", "application/pdf")},
        data={
            "target_role": " 后端工程师 ",
            "target_job_description": "需要 Python 和 Docker。",
        },
    )

    assert response.status_code == 200
    body = response.json()
    assert body["target_role"] == "后端工程师"
    assert body["overall_match_rate"] == 66.7
    assert body["skill_gaps"]["skill_gaps"][0]["is_gap"] is True
    assert analyzer.calls[0]["target_job_description"] == "需要 Python 和 Docker。"


def test_analyze_gap_rejects_unsupported_file(client) -> None:
    test_client, analyzer = client
    response = test_client.post(
        "/api/v1/analyze/gap",
        files={"file": ("resume.txt", b"plain text", "text/plain")},
        data={"target_role": "后端工程师"},
    )

    assert response.status_code == 400
    assert analyzer.calls == []


def test_analyze_gap_requires_target_role(client) -> None:
    test_client, analyzer = client
    response = test_client.post(
        "/api/v1/analyze/gap",
        files={"file": ("resume.pdf", b"resume-content", "application/pdf")},
        data={"target_role": ""},
    )

    assert response.status_code == 422
    assert analyzer.calls == []


def test_analyze_gap_returns_503_without_analyzer() -> None:
    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as test_client:
        response = test_client.post(
            "/api/v1/analyze/gap",
            files={"file": ("resume.pdf", b"resume-content", "application/pdf")},
            data={"target_role": "后端工程师"},
        )

    assert response.status_code == 503
