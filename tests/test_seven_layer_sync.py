from __future__ import annotations

from fastapi.testclient import TestClient

from src.platform.api import app


def test_seven_layer_platform_keeps_routes_and_adds_learning_governance_data() -> None:
    client = TestClient(app)

    health = client.get("/health")
    diagnosis = client.post(
        "/api/v1/matches/diagnose",
        json={
            "resume_profile": {"skills": ["Python"]},
            "target_role": {
                "role_name": "RAG 工程师",
                "required_skills": [
                    {
                        "skill": "RAG",
                        "status": "已验证",
                        "evidence_ids": ["jd_rag_1"],
                    }
                ],
            },
        },
    )

    assert health.status_code == 200
    assert health.json()["data"]["layers"] == 7
    assert diagnosis.status_code == 200
    data = diagnosis.json()["data"]
    assert "match" in data
    assert "learning_path" in data
    path = data["learning_path"]
    assert {
        "schema_version",
        "role_name",
        "generated_from_match_score",
        "steps",
        "evidence_ids",
        "note",
    } <= path.keys()
    assert path["steps"]
    assert path["groups"]
    assert path["dependency_edges"]
    assert path["evidence_ids"] == ["jd_rag_1"]


def test_malformed_resume_import_is_safe_and_does_not_change_upload_route() -> None:
    response = TestClient(app, raise_server_exceptions=False).post(
        "/api/v1/resumes/upload",
        files={"file": ("resume.json", b'{"skills":[}', "application/json")},
    )

    assert response.status_code in {400, 422}
    assert "JSON" in response.json()["detail"]
    assert "Traceback" not in response.text


def test_unified_platform_has_no_streamlit_route_or_entrypoint() -> None:
    route_paths = {route.path for route in app.routes}

    assert "/api/v1/matches/diagnose" in route_paths
    assert "/api/v1/learning-paths" in route_paths
    assert all("streamlit" not in path.casefold() for path in route_paths)
