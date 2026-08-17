from __future__ import annotations

import pytest

from src.recommendation.skill_dependency import SkillDependencyResolver


def test_route_places_prerequisite_before_target() -> None:
    resolver = SkillDependencyResolver.from_relations(
        [{"prerequisite": "Python", "dependent": "FastAPI"}]
    )

    assert resolver.topological_route(["FastAPI"], []) == ["Python", "FastAPI"]


def test_route_expands_transitive_prerequisites_and_skips_mastered_skills() -> None:
    resolver = SkillDependencyResolver.from_relations(
        [
            {"prerequisite": "Python", "dependent": "FastAPI"},
            {"prerequisite": "FastAPI", "dependent": "API deployment"},
        ]
    )

    assert resolver.topological_route(["API deployment"], ["Python"]) == [
        "FastAPI",
        "API deployment",
    ]


def test_route_rejects_cycle() -> None:
    resolver = SkillDependencyResolver.from_relations(
        [
            {"prerequisite": "A", "dependent": "B"},
            {"prerequisite": "B", "dependent": "A"},
        ]
    )

    with pytest.raises(ValueError, match="Cyclic dependency"):
        resolver.topological_route(["A"], [])


def test_route_is_deterministic_for_independent_targets() -> None:
    resolver = SkillDependencyResolver.from_relations(
        [
            {"prerequisite": "Python", "dependent": "FastAPI"},
            {"prerequisite": "SQL", "dependent": "PostgreSQL"},
        ]
    )

    assert resolver.topological_route(["PostgreSQL", "FastAPI"], []) == [
        "SQL",
        "PostgreSQL",
        "Python",
        "FastAPI",
    ]
