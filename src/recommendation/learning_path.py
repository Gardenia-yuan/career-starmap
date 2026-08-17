"""Build a deterministic prerequisite-aware path from an audited match gap."""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping

from src.matching.service import MatchResult, normalize_skill
from src.recommendation.skill_clusterer import ConstrainedSkillClusterer
from src.recommendation.skill_dependency import SkillDependencyResolver


PREREQUISITES: dict[str, tuple[str, ...]] = {
    "fastapi": ("Python",),
    "django": ("Python",),
    "flask": ("Python",),
    "pytorch": ("Python", "机器学习"),
    "tensorflow": ("Python", "机器学习"),
    "机器学习": ("Python", "数据分析"),
    "深度学习": ("机器学习", "Python"),
    "rag": ("Python", "向量数据库", "LLM"),
    "langchain": ("Python", "RAG"),
    "langgraph": ("Python", "LangChain"),
    "agent": ("Python", "LLM", "工具调用"),
    "kubernetes": ("Docker", "Linux"),
    "spark": ("SQL", "Python"),
    "flink": ("SQL", "Java"),
    "neo4j": ("知识图谱", "Cypher"),
}

FOUNDATIONS = {"python", "java", "sql", "linux", "git", "数据分析", "机器学习"}
ENGINEERING = {"docker", "kubernetes", "fastapi", "django", "flask", "spark", "flink", "neo4j"}


@dataclass(frozen=True)
class LearningStep:
    order: int
    phase: str
    skill: str
    prerequisites: list[str]
    objective: str
    acceptance_criteria: str
    reason: str


@dataclass(frozen=True)
class LearningPath:
    schema_version: str
    role_name: str
    generated_from_match_score: float
    steps: list[LearningStep]
    evidence_ids: list[str]
    note: str
    groups: list[dict[str, Any]] = field(default_factory=list)
    dependency_edges: list[dict[str, str]] = field(default_factory=list)
    features: dict[str, dict[str, Any]] = field(default_factory=dict)
    resources: dict[str, list[dict[str, Any]]] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        value = asdict(self)
        value["steps"] = [asdict(step) for step in self.steps]
        return value


def _phase(skill: str) -> str:
    normalized = normalize_skill(skill)
    if normalized in FOUNDATIONS:
        return "基础能力"
    if normalized in ENGINEERING:
        return "工程实践"
    if normalized in {"rag", "langchain", "langgraph", "agent", "llm", "工具调用"}:
        return "岗位场景"
    return "核心技能"


class LearningPathService:
    def __init__(
        self,
        *,
        dependency_path: Path | str | None = None,
        descriptions_path: Path | str | None = None,
        resources_path: Path | str | None = None,
        embedding_path: Path | str | None = None,
        max_groups: int = 8,
    ) -> None:
        root = Path(__file__).resolve().parents[2]
        catalog_root = root / "data" / "learn_path_analysis"
        uses_default_dependencies = dependency_path is None
        dependency_file = Path(dependency_path) if dependency_path else (
            catalog_root / "skill_dependencies_evidence.json"
        )
        relations = self._load_list(dependency_file, "relations")
        if uses_default_dependencies:
            relations = [*relations, *self._legacy_relations(relations)]
        self._dependencies = SkillDependencyResolver.from_relations(relations)
        self._features = self._load_features(
            Path(descriptions_path) if descriptions_path else (
                catalog_root / "skill_description_evidence.json"
            )
        )
        self._resources = self._load_resources(
            Path(resources_path) if resources_path else (
                catalog_root / "learning_resources_evidence.json"
            )
        )
        self._clusterer = ConstrainedSkillClusterer(
            Path(embedding_path) if embedding_path else (
                catalog_root / "skill_embeddings.json"
            ),
            self._dependencies.prerequisites,
            max_groups=max_groups,
        )

    @staticmethod
    def _load_json(path: Path) -> dict[str, Any]:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except (FileNotFoundError, OSError, json.JSONDecodeError):
            return {}
        return payload if isinstance(payload, dict) else {}

    @classmethod
    def _load_list(cls, path: Path, field_name: str) -> list[dict[str, Any]]:
        values = cls._load_json(path).get(field_name)
        if not isinstance(values, list):
            return []
        return [dict(item) for item in values if isinstance(item, Mapping)]

    @staticmethod
    def _legacy_relations(
        catalog_relations: Iterable[Mapping[str, Any]],
    ) -> list[dict[str, str]]:
        existing = {
            (
                normalize_skill(str(item.get("prerequisite") or "")),
                normalize_skill(str(item.get("dependent") or "")),
            )
            for item in catalog_relations
        }
        relations: list[dict[str, str]] = []
        for dependent, prerequisites in PREREQUISITES.items():
            for prerequisite in prerequisites:
                key = (normalize_skill(prerequisite), normalize_skill(dependent))
                if key not in existing:
                    relations.append(
                        {"prerequisite": prerequisite, "dependent": dependent}
                    )
        return relations

    @classmethod
    def _load_features(cls, path: Path) -> dict[str, dict[str, Any]]:
        result: dict[str, dict[str, Any]] = {}
        for item in cls._load_list(path, "descriptions"):
            skill = item.get("skill")
            raw = item.get("description")
            if not isinstance(skill, str) or not isinstance(raw, Mapping):
                continue
            result[skill] = {
                "brief": str(raw.get("brief") or ""),
                "value_proposition": str(raw.get("value_proposition") or ""),
                "use_cases": [
                    str(value)
                    for value in raw.get("use_cases", [])
                    if str(value).strip()
                ],
                "core_topics": [
                    str(value)
                    for value in raw.get("core_topics", [])
                    if str(value).strip()
                ],
            }
        return result

    @classmethod
    def _load_resources(cls, path: Path) -> dict[str, list[dict[str, Any]]]:
        skills = cls._load_json(path).get("skills")
        if not isinstance(skills, Mapping):
            return {}
        result: dict[str, list[dict[str, Any]]] = {}
        for skill, entry in skills.items():
            if not isinstance(entry, Mapping):
                continue
            resources = entry.get("resources")
            if isinstance(resources, list):
                values = [dict(item) for item in resources if isinstance(item, Mapping)]
                if values:
                    result[str(skill)] = values
        return result

    @staticmethod
    def _catalog_value(
        catalog: Mapping[str, Any], skill: str
    ) -> Any | None:
        if skill in catalog:
            return catalog[skill]
        matches = [value for name, value in catalog.items() if name.casefold() == skill.casefold()]
        return matches[0] if len(matches) == 1 else None

    def _group_skills(self, ordered: list[str]) -> list[list[str]]:
        if self._clusterer.has_embeddings_for(ordered):
            return self._clusterer.cluster(ordered)
        groups: list[list[str]] = []
        for skill in ordered:
            if not groups or _phase(groups[-1][0]) != _phase(skill):
                groups.append([skill])
            else:
                groups[-1].append(skill)
        return groups

    @staticmethod
    def _group_phase(skills: list[str]) -> str:
        phases = {_phase(skill) for skill in skills}
        return phases.pop() if len(phases) == 1 else "混合阶段"

    def build(
        self,
        match: MatchResult | Mapping[str, Any],
        *,
        known_skills: Iterable[str] = (),
        max_steps: int = 12,
    ) -> LearningPath:
        """Build a path whose complete dependency closure is never truncated.

        ``max_steps`` remains a compatibility soft budget. Required targets and
        their prerequisites are an atomic route and may exceed that budget.
        """
        value = match.to_dict() if isinstance(match, MatchResult) else dict(match)
        missing = [str(skill) for skill in value.get("missing_required_skills") or []]
        for gap in value.get("level_gaps") or []:
            skill = str(gap.get("skill") or "")
            if skill and skill not in missing:
                missing.append(skill)
        ordered = self._dependencies.topological_route(missing, known_skills)
        missing_keys = {normalize_skill(skill) for skill in missing}
        steps: list[LearningStep] = []
        for index, skill in enumerate(ordered, start=1):
            prerequisites = self._dependencies.direct_prerequisites(skill)
            is_direct_gap = normalize_skill(skill) in missing_keys
            reason = "岗位必备能力缺口" if is_direct_gap else "必备能力的前置基础"
            steps.append(
                LearningStep(
                    order=index,
                    phase=_phase(skill),
                    skill=skill,
                    prerequisites=prerequisites,
                    objective=f"掌握{skill}的核心概念，并能在目标岗位场景中独立应用。",
                    acceptance_criteria=(
                        f"完成一个包含{skill}的可运行项目，保留代码、测试和结果说明，"
                        "并由人工或自动测试验收。"
                    ),
                    reason=reason,
                )
            )
        groups = [
            {
                "order": index,
                "phase": self._group_phase(skills),
                "skills": skills,
            }
            for index, skills in enumerate(self._group_skills(ordered), start=1)
        ]
        ordered_keys = {normalize_skill(skill) for skill in ordered}
        dependency_edges = [
            {"prerequisite": prerequisite, "dependent": dependent}
            for dependent in ordered
            for prerequisite in self._dependencies.direct_prerequisites(dependent)
            if normalize_skill(prerequisite) in ordered_keys
        ]
        features = {
            skill: feature
            for skill in ordered
            if (feature := self._catalog_value(self._features, skill)) is not None
        }
        resources = {
            skill: entries
            for skill in ordered
            if (entries := self._catalog_value(self._resources, skill)) is not None
        }
        return LearningPath(
            schema_version="1.0",
            role_name=str(value.get("role_name") or "目标岗位"),
            generated_from_match_score=float(value.get("score") or 0.0),
            steps=steps,
            evidence_ids=[str(item) for item in value.get("target_evidence_ids") or []],
            note=(
                "路径由已验证岗位能力缺口和显式先修关系生成；待审核能力不进入必修路径，"
                "学习资源需由用户或导师结合实际情况选择。"
            ),
            groups=groups,
            dependency_edges=dependency_edges,
            features=features,
            resources=resources,
        )
