from __future__ import annotations

import json

from src.recommendation.skill_clusterer import ConstrainedSkillClusterer


def write_embeddings(path, records):
    path.write_text(json.dumps({"embeddings": records}), encoding="utf-8")


def test_clusters_similar_skills(tmp_path) -> None:
    write_embeddings(
        tmp_path / "embeddings.json",
        [
            {"skill": "Python", "embedding": [1.0, 0.0]},
            {"skill": "Pandas", "embedding": [0.99, 0.01]},
            {"skill": "Java", "embedding": [0.0, 1.0]},
        ],
    )
    clusterer = ConstrainedSkillClusterer(
        tmp_path / "embeddings.json",
        {"Pandas": ["Python"]},
        max_groups=2,
    )

    assert clusterer.cluster(["Python", "Pandas", "Java"]) == [
        ["Python", "Pandas"],
        ["Java"],
    ]


def test_merge_that_creates_cluster_cycle_is_rejected(tmp_path) -> None:
    write_embeddings(
        tmp_path / "embeddings.json",
        [
            {"skill": "A", "embedding": [1.0, 0.0]},
            {"skill": "B", "embedding": [0.99, 0.01]},
            {"skill": "C", "embedding": [1.0, 0.0]},
        ],
    )
    # A -> B -> C; merging A and C would produce both cluster -> B and B -> cluster.
    clusterer = ConstrainedSkillClusterer(
        tmp_path / "embeddings.json",
        {"B": ["A"], "C": ["B"]},
        max_groups=2,
    )

    assert clusterer.cluster(["A", "B", "C"]) == [["A", "B"], ["C"]]


def test_missing_embeddings_use_stable_ordered_fallback(tmp_path) -> None:
    clusterer = ConstrainedSkillClusterer(
        tmp_path / "missing.json",
        {"FastAPI": ["Python"]},
        max_groups=2,
    )

    assert clusterer.cluster(["Python", "FastAPI", "Docker"]) == [
        ["Python", "FastAPI"],
        ["Docker"],
    ]
