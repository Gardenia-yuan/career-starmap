"""API tests for Phase 3 job matching route without external services."""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.testclient import TestClient
import pytest

from app.models import JDMatchResult, MatchResponse, MatchScore, ResumeData
from app.routers.match import router


class FakeMatcher:
    def __init__(self) -> None:
        self.calls: list[dict] = []

    async def match_async(self, resume, top_k, target_role):
        self.calls.append(
            {"resume": resume, "top_k": top_k, "target_role": target_role}
        )
        return MatchResponse(
            resume=resume,
            matches=[
                JDMatchResult(
                    evidence_id="jd_test",
                    title="Python Engineer",
                    company="Example",
                    city="Beijing",
                    match_score=MatchScore(
                        hybrid_score=90.0,
                        llm_score=80.0,
                        ats_score=70.0,
                        overall=79.5,
                    ),
                    skill_overlap=["Python"],
                    missing_skills=["Docker"],
                )
            ],
            total_jds_considered=4,
        )


@pytest.fixture
def client(monkeypatch):
    app = FastAPI()
    app.include_router(router)
    matcher = FakeMatcher()
    app.state.matcher = matcher

    async def fake_convert(content: bytes, filename: str) -> str:
        assert content == b"resume-content"
        assert filename == "resume.pdf"
        return "# Resume"

    def fake_parse(markdown: str) -> ResumeData:
        assert markdown == "# Resume"
        return ResumeData(summary="Python engineer", technical_skills=["Python"])

    monkeypatch.setattr("app.routers.match.convert_document", fake_convert)
    monkeypatch.setattr("app.routers.match.parse_markdown_to_resume", fake_parse)
    with TestClient(app) as test_client:
        yield test_client, matcher


def test_match_jobs_returns_ranked_response(client) -> None:
    test_client, matcher = client
    response = test_client.post(
        "/api/v1/match/jobs",
        files={"file": ("resume.pdf", b"resume-content", "application/pdf")},
        data={"top_k": "3", "target_role": " 后端工程师 "},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["total_jds_considered"] == 4
    assert body["matches"][0]["title"] == "Python Engineer"
    assert body["matches"][0]["match_score"]["overall"] == 79.5
    assert matcher.calls == [
        {
            "resume": ResumeData(summary="Python engineer", technical_skills=["Python"]),
            "top_k": 3,
            "target_role": "后端工程师",
        }
    ]


def test_match_jobs_rejects_unsupported_file(client) -> None:
    test_client, matcher = client
    response = test_client.post(
        "/api/v1/match/jobs",
        files={"file": ("resume.txt", b"plain text", "text/plain")},
    )

    assert response.status_code == 400
    assert "Unsupported file type" in response.json()["detail"]
    assert matcher.calls == []


def test_match_jobs_rejects_invalid_top_k(client) -> None:
    test_client, matcher = client
    response = test_client.post(
        "/api/v1/match/jobs",
        files={"file": ("resume.pdf", b"resume-content", "application/pdf")},
        data={"top_k": "21"},
    )

    assert response.status_code == 422
    assert matcher.calls == []


def test_match_jobs_returns_503_without_matcher(monkeypatch) -> None:
    app = FastAPI()
    app.include_router(router)
    with TestClient(app) as test_client:
        response = test_client.post(
            "/api/v1/match/jobs",
            files={"file": ("resume.pdf", b"resume-content", "application/pdf")},
        )

    assert response.status_code == 503
