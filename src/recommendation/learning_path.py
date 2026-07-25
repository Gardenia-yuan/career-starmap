"""Build a deterministic prerequisite-aware path from an audited match gap."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Iterable, Mapping

from src.matching.service import MatchResult, normalize_skill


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
    def build(
        self,
        match: MatchResult | Mapping[str, Any],
        *,
        known_skills: Iterable[str] = (),
        max_steps: int = 12,
    ) -> LearningPath:
        value = match.to_dict() if isinstance(match, MatchResult) else dict(match)
        missing = [str(skill) for skill in value.get("missing_required_skills") or []]
        for gap in value.get("level_gaps") or []:
            skill = str(gap.get("skill") or "")
            if skill and skill not in missing:
                missing.append(skill)
        known = {normalize_skill(skill) for skill in known_skills}
        ordered: list[str] = []
        visiting: set[str] = set()

        def visit(skill: str) -> None:
            key = normalize_skill(skill)
            if key in known or key in {normalize_skill(item) for item in ordered} or key in visiting:
                return
            visiting.add(key)
            for prerequisite in PREREQUISITES.get(key, ()):
                visit(prerequisite)
            visiting.remove(key)
            ordered.append(skill)

        for skill in missing:
            visit(skill)
        ordered = ordered[:max_steps]
        missing_keys = {normalize_skill(skill) for skill in missing}
        steps: list[LearningStep] = []
        for index, skill in enumerate(ordered, start=1):
            prerequisites = list(PREREQUISITES.get(normalize_skill(skill), ()))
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
        )
