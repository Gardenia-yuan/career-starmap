"""Dependency graph loading and recursive prerequisite lookup."""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from typing import Iterable


def _normalise_skill(name: str) -> str:
    return " ".join(str(name or "").split()).casefold()


class SkillDependencyResolver:
    """Load the skill dependency catalog and expose cycle-safe graph queries."""

    def __init__(
        self,
        dependency_path: Path | str | None = None,
        relations: Iterable[dict] | None = None,
    ) -> None:
        self.path = Path(dependency_path) if dependency_path else self._default_path()
        self._prerequisites: dict[str, tuple[str, ...]] = self._build_graph(
            relations if relations is not None else self._load_relations(self.path)
        )

    @staticmethod
    def _default_path() -> Path:
        return (
            Path(__file__).resolve().parents[2]
            / "data"
            / "learn_path_analysis"
            / "skill_dependencies_evidence.json"
        )

    @staticmethod
    def _load_relations(path: Path) -> list[dict]:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return []
        relations = payload.get("relations", []) if isinstance(payload, dict) else []
        return [item for item in relations if isinstance(item, dict)]

    @staticmethod
    def _build_graph(relations: Iterable[dict]) -> dict[str, tuple[str, ...]]:
        graph: defaultdict[str, list[str]] = defaultdict(list)
        for relation in relations:
            prerequisite = relation.get("prerequisite")
            dependent = relation.get("dependent")
            if not isinstance(prerequisite, str) or not isinstance(dependent, str):
                continue
            prerequisite = prerequisite.strip()
            dependent = dependent.strip()
            prerequisite_key = _normalise_skill(prerequisite)
            dependent_key = _normalise_skill(dependent)
            if not prerequisite_key or not dependent_key:
                continue
            if prerequisite not in graph[dependent_key]:
                graph[dependent_key].append(prerequisite)
            # Keep prerequisite-only nodes in the graph so they can be
            # traversed when they later appear as a dependent in another edge.
            graph.setdefault(prerequisite_key, graph.get(prerequisite_key, []))
        return {skill: tuple(items) for skill, items in graph.items()}

    def direct_prerequisites(self, skill: str) -> list[str]:
        """Return direct prerequisites using the catalog's display names."""
        return list(self._prerequisites.get(_normalise_skill(skill), ()))

    def all_prerequisites(self, skill: str) -> list[str]:
        """Return the transitive prerequisite closure in dependency-first order."""
        result: list[str] = []
        emitted: set[str] = set()
        root_key = _normalise_skill(skill)
        visiting: set[str] = {root_key}

        def visit(current: str) -> None:
            current_key = _normalise_skill(current)
            for prerequisite in self._prerequisites.get(current_key, ()):
                prerequisite_key = _normalise_skill(prerequisite)
                if prerequisite_key in emitted or prerequisite_key in visiting:
                    continue
                visiting.add(prerequisite_key)
                visit(prerequisite)
                visiting.remove(prerequisite_key)
                emitted.add(prerequisite_key)
                result.append(prerequisite)

        visit(skill)
        return result

    def prerequisites_for_skills(self, skills: Iterable[str]) -> dict[str, list[str]]:
        """Return transitive prerequisites for each supplied skill."""
        return {skill: self.all_prerequisites(skill) for skill in skills if str(skill).strip()}


__all__ = ["SkillDependencyResolver"]
