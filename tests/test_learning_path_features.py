from __future__ import annotations

import json

import pytest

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


def test_missing_embeddings_group_only_contiguous_skills_in_the_same_phase(
    tmp_path,
) -> None:
    dependency_path = tmp_path / "dependencies.json"
    _write_json(
        dependency_path,
        {
            "relations": [
                {"prerequisite": "Python", "dependent": "FastAPI"},
                {"prerequisite": "FastAPI", "dependent": "RAG"},
            ]
        },
    )
    missing = tmp_path / "missing.json"

    payload = LearningPathService(
        dependency_path=dependency_path,
        descriptions_path=missing,
        resources_path=missing,
        embedding_path=missing,
    ).build(
        {
            "role_name": "Platform engineer",
            "missing_required_skills": ["RAG", "Docker"],
        }
    ).to_dict()

    assert payload["groups"] == [
        {"order": 1, "phase": "基础能力", "skills": ["Python"]},
        {"order": 2, "phase": "工程实践", "skills": ["FastAPI"]},
        {"order": 3, "phase": "岗位场景", "skills": ["RAG"]},
        {"order": 4, "phase": "工程实践", "skills": ["Docker"]},
    ]


def test_incomplete_embeddings_use_phase_fallback_for_the_whole_route(tmp_path) -> None:
    dependency_path = tmp_path / "dependencies.json"
    embedding_path = tmp_path / "embeddings.json"
    _write_json(
        dependency_path,
        {
            "relations": [
                {"prerequisite": "Python", "dependent": "FastAPI"},
                {"prerequisite": "FastAPI", "dependent": "RAG"},
            ]
        },
    )
    _write_json(
        embedding_path,
        {"embeddings": [{"skill": "Python", "embedding": [1.0, 0.0]}]},
    )
    missing = tmp_path / "missing.json"

    payload = LearningPathService(
        dependency_path=dependency_path,
        descriptions_path=missing,
        resources_path=missing,
        embedding_path=embedding_path,
    ).build(
        {"role_name": "Platform engineer", "missing_required_skills": ["RAG"]}
    ).to_dict()

    assert payload["groups"] == [
        {"order": 1, "phase": "基础能力", "skills": ["Python"]},
        {"order": 2, "phase": "工程实践", "skills": ["FastAPI"]},
        {"order": 3, "phase": "岗位场景", "skills": ["RAG"]},
    ]


@pytest.mark.parametrize(
    ("target", "expected_route"),
    [
        (
            "LangChain",
            [
                "NGS",
                "SDK",
                "Python",
                "SAS",
                "Machine Learning",
                "MNN",
                "Deep Learning",
                "Transformer",
                "LLM",
                "Knowledge Graph",
                "向量数据库",
                "RAG",
                "LangChain",
            ],
        ),
        (
            "LangGraph",
            [
                "NGS",
                "SDK",
                "Python",
                "SAS",
                "Machine Learning",
                "MNN",
                "Deep Learning",
                "Transformer",
                "LLM",
                "Knowledge Graph",
                "向量数据库",
                "RAG",
                "LangChain",
                "工具调用",
                "Agent",
                "Workflow Orchestration",
                "LangGraph",
            ],
        ),
        (
            "Milvus",
            [
                "SAS",
                "Machine Learning",
                "MNN",
                "Deep Learning",
                "Transformer",
                "LLM",
                "Knowledge Graph",
                "NGS",
                "SDK",
                "Python",
                "向量数据库",
                "RAG",
                "Milvus",
            ],
        ),
        (
            "Apache Hudi",
            [
                "NGS",
                "SDK",
                "Python",
                "Scala",
                "UML",
                "Java",
                "Impala",
                "Hadoop",
                "Kafka",
                "SQL",
                "Spark",
                "Flink",
                "Apache Hudi",
            ],
        ),
    ],
)
def test_shipped_deep_targets_keep_complete_enriched_dependency_route(
    target,
    expected_route,
) -> None:
    payload = LearningPathService().build(
        {"role_name": "Target role", "missing_required_skills": [target]}
    ).to_dict()
    step_skills = [step["skill"] for step in payload["steps"]]

    assert step_skills == expected_route
    assert [skill for group in payload["groups"] for skill in group["skills"]] == step_skills
    for group in payload["groups"]:
        phases = {
            step["phase"]
            for step in payload["steps"]
            if step["skill"] in group["skills"]
        }
        assert phases == {group["phase"]}
    positions = {skill.casefold(): index for index, skill in enumerate(step_skills)}
    assert all(
        positions[edge["prerequisite"].casefold()]
        < positions[edge["dependent"].casefold()]
        for edge in payload["dependency_edges"]
    )
    assert payload["features"][target]["brief"]
    assert payload["resources"][target][0]["url"].startswith("https://")
