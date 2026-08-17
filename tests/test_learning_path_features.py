from __future__ import annotations

import json

from src.recommendation.learning_path import LearningPathService


def _write_json(path, value) -> None:
    path.write_text(json.dumps(value), encoding="utf-8")


def test_learning_path_adds_dependency_groups_features_and_resources(tmp_path) -> None:
    dependency_path = tmp_path / "dependencies.json"
    description_path = tmp_path / "descriptions.json"
    resources_path = tmp_path / "resources.json"
    _write_json(
        dependency_path,
        {
            "relations": [
                {
                    "id": "dep-test-1",
                    "prerequisite": "Python",
                    "dependent": "FastAPI",
                    "evidence_url": "https://fastapi.tiangolo.com/tutorial/first-steps/",
                }
            ]
        },
    )
    _write_json(
        description_path,
        {
            "descriptions": [
                {
                    "skill": "Python",
                    "description": {
                        "brief": "A general-purpose programming language.",
                        "target_roles": ["Backend engineer"],
                        "value_proposition": "Readable automation and services.",
                        "use_cases": ["API services"],
                        "core_topics": ["Functions"],
                        "evidence": [{"url": "https://docs.python.org/3/tutorial/"}],
                    },
                }
            ]
        },
    )
    _write_json(
        resources_path,
        {
            "skills": {
                "Python": {
                    "resources": [
                        {
                            "title": "Python Tutorial",
                            "url": "https://docs.python.org/3/tutorial/",
                            "provider": "Python.org",
                            "source_type": "official_documentation",
                        }
                    ]
                }
            }
        },
    )

    path = LearningPathService(
        dependency_path=dependency_path,
        descriptions_path=description_path,
        resources_path=resources_path,
        embedding_path=tmp_path / "missing-embeddings.json",
    ).build(
        {
            "role_name": "Backend engineer",
            "score": 0.5,
            "missing_required_skills": ["FastAPI"],
        }
    )
    payload = path.to_dict()

    assert [step["skill"] for step in payload["steps"]] == ["Python", "FastAPI"]
    assert payload["dependency_edges"] == [
        {"prerequisite": "Python", "dependent": "FastAPI"}
    ]
    assert [skill for group in payload["groups"] for skill in group["skills"]] == [
        "Python",
        "FastAPI",
    ]
    assert payload["features"]["Python"] == {
        "brief": "A general-purpose programming language.",
        "value_proposition": "Readable automation and services.",
        "use_cases": ["API services"],
        "core_topics": ["Functions"],
    }
    assert "target_roles" not in payload["features"]["Python"]
    assert "evidence" not in payload["features"]["Python"]
    assert payload["resources"]["Python"] == [
        {
            "title": "Python Tutorial",
            "url": "https://docs.python.org/3/tutorial/",
            "provider": "Python.org",
            "source_type": "official_documentation",
        }
    ]


def test_learning_path_missing_optional_assets_is_stable_and_empty(tmp_path) -> None:
    missing = tmp_path / "missing.json"
    service = LearningPathService(
        dependency_path=missing,
        descriptions_path=missing,
        resources_path=missing,
        embedding_path=missing,
    )
    match = {
        "role_name": "Platform engineer",
        "score": 0.4,
        "missing_required_skills": ["Unknown A", "Unknown B", "Unknown C"],
    }

    first = service.build(match).to_dict()
    second = service.build(match).to_dict()

    assert first == second
    assert first["features"] == {}
    assert first["resources"] == {}
    assert first["dependency_edges"] == []
    assert [skill for group in first["groups"] for skill in group["skills"]] == [
        "Unknown A",
        "Unknown B",
        "Unknown C",
    ]
