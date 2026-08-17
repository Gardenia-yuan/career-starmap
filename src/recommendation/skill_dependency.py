"""Dependency graph loading and deterministic prerequisite expansion."""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from pathlib import Path


def _normalize_skill(name: str) -> str:
    return " ".join(str(name or "").split()).casefold()


class SkillDependencyResolver:
    """Load skill dependencies and expose cycle-safe graph queries."""

    def __init__(
        self,
        dependency_path: Path | str | None = None,
        relations: Iterable[Mapping[str, object]] | None = None,
        *,
        strict: bool = False,
    ) -> None:
        self.path = Path(dependency_path) if dependency_path else self._default_path()
        self.strict = strict
        raw_relations = (
            list(relations)
            if relations is not None
            else self._load_relations(self.path, strict=strict)
        )
        self._prerequisites = self._build_graph(raw_relations)
        self._display_names = self._build_display_names(raw_relations)

    @classmethod
    def from_relations(
        cls, relations: Iterable[Mapping[str, object]]
    ) -> SkillDependencyResolver:
        """Build a resolver without reading the on-disk evidence catalog."""
        return cls(relations=relations)

    @staticmethod
    def _default_path() -> Path:
        return (
            Path(__file__).resolve().parents[2]
            / "data"
            / "learn_path_analysis"
            / "skill_dependencies_evidence.json"
        )

    @staticmethod
    def _load_relations(path: Path, *, strict: bool = False) -> list[Mapping[str, object]]:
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
    def _build_display_names(
        relations: Iterable[Mapping[str, object]],
    ) -> dict[str, str]:
        names: dict[str, str] = {}
        for relation in relations:
            for field in ("prerequisite", "dependent"):
                value = relation.get(field)
                if isinstance(value, str) and value.strip():
                    names.setdefault(_normalize_skill(value), value.strip())
        return names

    @staticmethod
    def _build_graph(
        relations: Iterable[Mapping[str, object]],
    ) -> dict[str, tuple[str, ...]]:
        graph: defaultdict[str, list[str]] = defaultdict(list)
        for relation in relations:
            prerequisite = relation.get("prerequisite")
            dependent = relation.get("dependent")
            if not isinstance(prerequisite, str) or not isinstance(dependent, str):
                continue
            prerequisite = prerequisite.strip()
            dependent = dependent.strip()
            prerequisite_key = _normalize_skill(prerequisite)
            dependent_key = _normalize_skill(dependent)
            if not prerequisite_key or not dependent_key:
                continue
            if prerequisite_key not in {
                _normalize_skill(item) for item in graph[dependent_key]
            }:
                graph[dependent_key].append(prerequisite)
            graph.setdefault(prerequisite_key, [])
        return {skill: tuple(items) for skill, items in graph.items()}

    def direct_prerequisites(self, skill: str) -> list[str]:
        return list(self._prerequisites.get(_normalize_skill(skill), ()))

    @property
    def prerequisites(self) -> dict[str, list[str]]:
        return {
            self._display_names.get(dependent, dependent): list(prerequisites)
            for dependent, prerequisites in self._prerequisites.items()
            if prerequisites
        }

    def canonicalize(
        self, skill_name: str, aliases: Mapping[str, str] | None = None
    ) -> str:
        normalized = str(skill_name or "").strip()
        if aliases:
            return aliases.get(normalized.casefold(), normalized)
        return self._display_names.get(_normalize_skill(normalized), normalized)

    def topological_route(
        self,
        targets: Iterable[str],
        current_skills: Iterable[str],
        canonicalize: Callable[[str], str] | None = None,
    ) -> list[str]:
        """Expand targets into a dependency-first route without mastered skills."""
        normalize = canonicalize or self.canonicalize
        target_list: list[str] = []
        seen_targets: set[str] = set()
        for skill in targets:
            value = normalize(skill) if str(skill).strip() else ""
            key = _normalize_skill(value)
            if value and key not in seen_targets:
                seen_targets.add(key)
                target_list.append(value)

        current = self.expand_known_skills(current_skills, normalize)
        current_keys = {_normalize_skill(skill) for skill in current}
        target_keys = {_normalize_skill(skill) for skill in target_list}
        visited: set[str] = set()
        visiting: set[str] = set()
        ordered: list[str] = []

        def visit(skill: str) -> None:
            skill = normalize(skill)
            key = _normalize_skill(skill)
            if key in visited:
                return
            if key in visiting:
                raise ValueError(f"Cyclic dependency detected at skill: {skill}")
            visiting.add(key)
            for prerequisite in self.direct_prerequisites(skill):
                prerequisite = normalize(prerequisite)
                prerequisite_key = _normalize_skill(prerequisite)
                if prerequisite_key not in current_keys or prerequisite_key in target_keys:
                    visit(prerequisite)
            visiting.remove(key)
            visited.add(key)
            if key not in current_keys or key in target_keys:
                ordered.append(skill)

        for target in target_list:
            visit(target)
        return ordered

    def expand_known_skills(
        self,
        current_skills: Iterable[str],
        canonicalize: Callable[[str], str] | None = None,
    ) -> set[str]:
        """Treat recursive prerequisites of mastered skills as mastered."""
        normalize = canonicalize or self.canonicalize
        known = {normalize(skill) for skill in current_skills if str(skill).strip()}
        known_by_key = {_normalize_skill(skill): skill for skill in known}
        visited: set[str] = set()
        visiting: set[str] = set()

        def visit(skill: str) -> None:
            skill = normalize(skill)
            key = _normalize_skill(skill)
            if key in visited:
                return
            if key in visiting:
                raise ValueError(f"Cyclic dependency detected at skill: {skill}")
            visiting.add(key)
            for prerequisite in self.direct_prerequisites(skill):
                prerequisite = normalize(prerequisite)
                prerequisite_key = _normalize_skill(prerequisite)
                visit(prerequisite)
                known_by_key.setdefault(prerequisite_key, prerequisite)
            visiting.remove(key)
            visited.add(key)

        for skill in list(known):
            visit(skill)
        return set(known_by_key.values())

    def dependency_depth(
        self,
        skill: str,
        canonicalize: Callable[[str], str] | None = None,
        stack: set[str] | None = None,
    ) -> int:
        normalize = canonicalize or self.canonicalize
        skill = normalize(skill)
        key = _normalize_skill(skill)
        active = set(stack or ())
        if key in active:
            raise ValueError(f"Cyclic dependency detected at skill: {skill}")
        prerequisites = self.direct_prerequisites(skill)
        if not prerequisites:
            return 0
        return 1 + max(
            self.dependency_depth(item, normalize, active | {key})
            for item in prerequisites
        )


__all__ = ["SkillDependencyResolver"]
