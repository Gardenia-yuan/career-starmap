"""Dependency graph loading and recursive prerequisite lookup."""

from __future__ import annotations

import json
from collections import defaultdict
from pathlib import Path
from collections.abc import Callable, Iterable
from typing import Optional


def _normalise_skill(name: str) -> str:
    return " ".join(str(name or "").split()).casefold()


def _is_actionable_relation(relation: dict) -> bool:
    """Exclude explicitly low-confidence evidence from required learning paths."""
    confidence = relation.get("confidence")
    return not isinstance(confidence, (int, float)) or confidence >= 0.7


class SkillDependencyResolver:
    """Load the skill dependency catalog and expose cycle-safe graph queries."""

    def __init__(
        self,
        dependency_path: Path | str | None = None,
        relations: Iterable[dict] | None = None,
        *,
        strict: bool = False,
    ) -> None:
        self.path = Path(dependency_path) if dependency_path else self._default_path()
        self.strict = strict
        raw_relations = list(relations) if relations is not None else self._load_relations(self.path, strict=strict)
        self._prerequisites: dict[str, tuple[str, ...]] = self._build_graph(
            raw_relations
        )
        self._display_names = self._build_display_names(raw_relations)

    @staticmethod
    def _default_path() -> Path:
        return (
            Path(__file__).resolve().parents[2]
            / "data"
            / "learn_path_analysis"
            / "skill_dependencies_evidence.json"
        )

    @staticmethod
    def _load_relations(path: Path, *, strict: bool = False) -> list[dict]:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            if strict:
                raise FileNotFoundError(f"JSON data file not found: {path}") from exc
            return []
        except json.JSONDecodeError as exc:
            if strict:
                raise ValueError(f"Invalid JSON data file: {path}") from exc
            return []
        except OSError:
            return []
        if not isinstance(payload, dict):
            if strict:
                raise ValueError(f"JSON root must be an object: {path}")
            return []
        relations = payload.get("relations")
        if not isinstance(relations, list):
            if strict:
                raise ValueError(f"Invalid dependency relations in: {path}")
            return []
        return [item for item in relations if isinstance(item, dict)]

    @staticmethod
    def _build_display_names(relations: Iterable[dict]) -> dict[str, str]:
        names: dict[str, str] = {}
        for relation in relations:
            if not _is_actionable_relation(relation):
                continue
            for field in ("prerequisite", "dependent"):
                value = relation.get(field)
                if isinstance(value, str) and value.strip():
                    names.setdefault(_normalise_skill(value), value.strip())
        return names

    @staticmethod
    def _build_graph(relations: Iterable[dict]) -> dict[str, tuple[str, ...]]:
        graph: defaultdict[str, list[str]] = defaultdict(list)
        for relation in relations:
            if not _is_actionable_relation(relation):
                continue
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

    @property
    def prerequisites(self) -> dict[str, list[str]]:
        """Return the dependency map with the catalog's original skill names."""
        return {
            self._display_names.get(dependent, dependent): list(prerequisites)
            for dependent, prerequisites in self._prerequisites.items()
            if prerequisites
        }

    def canonicalize(self, skill_name: str, aliases: Optional[dict[str, str]] = None) -> str:
        """Normalize a skill through optional caller-provided catalog aliases."""
        normalized = str(skill_name or "").strip()
        if aliases:
            return aliases.get(normalized.casefold(), normalized)
        return self._display_names.get(_normalise_skill(normalized), normalized)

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

    def topological_route(
        self,
        targets: Iterable[str],
        current_skills: Iterable[str],
        canonicalize: Optional[Callable[[str], str]] = None,
    ) -> list[str]:
        """Expand targets into a dependency-safe route without mastered skills."""
        normalize = canonicalize or (lambda value: self.canonicalize(value))
        target_list = []
        seen_targets: set[str] = set()
        for skill in targets:
            value = normalize(skill) if str(skill).strip() else ""
            key = value.casefold()
            if value and key not in seen_targets:
                seen_targets.add(key)
                target_list.append(value)

        current = self.expand_known_skills(current_skills, normalize)
        target_set = set(target_list)
        visited: set[str] = set()
        visiting: set[str] = set()
        ordered: list[str] = []

        def visit(skill: str) -> None:
            skill = normalize(skill)
            if skill in visited:
                return
            if skill in visiting:
                raise ValueError(f"Cyclic dependency detected at skill: {skill}")
            visiting.add(skill)
            for prerequisite in self.direct_prerequisites(skill):
                prerequisite = normalize(prerequisite)
                if prerequisite not in current or prerequisite in target_set:
                    visit(prerequisite)
            visiting.remove(skill)
            visited.add(skill)
            if skill not in current or skill in target_set:
                ordered.append(skill)

        for target in target_list:
            visit(target)
        return ordered

    def expand_known_skills(
        self,
        current_skills: Iterable[str],
        canonicalize: Optional[Callable[[str], str]] = None,
    ) -> set[str]:
        """Treat all recursive prerequisites of mastered skills as mastered."""
        normalize = canonicalize or (lambda value: self.canonicalize(value))
        known = {normalize(skill) for skill in current_skills if str(skill).strip()}
        visited: set[str] = set()
        visiting: set[str] = set()

        def visit(skill: str) -> None:
            skill = normalize(skill)
            if skill in visited:
                return
            if skill in visiting:
                raise ValueError(f"Cyclic dependency detected at skill: {skill}")
            visiting.add(skill)
            for prerequisite in self.direct_prerequisites(skill):
                prerequisite = normalize(prerequisite)
                visit(prerequisite)
                known.add(prerequisite)
            visiting.remove(skill)
            visited.add(skill)

        for skill in list(known):
            visit(skill)
        return known

    def dependency_depth(
        self,
        skill: str,
        canonicalize: Optional[Callable[[str], str]] = None,
        stack: Optional[set[str]] = None,
    ) -> int:
        """Return the longest prerequisite depth, rejecting cycles."""
        normalize = canonicalize or (lambda value: self.canonicalize(value))
        skill = normalize(skill)
        active = set(stack or ())
        if skill in active:
            raise ValueError(f"Cyclic dependency detected at skill: {skill}")
        prerequisites = self.direct_prerequisites(skill)
        if not prerequisites:
            return 0
        return 1 + max(
            self.dependency_depth(item, normalize, active | {skill})
            for item in prerequisites
        )


__all__ = ["SkillDependencyResolver"]
