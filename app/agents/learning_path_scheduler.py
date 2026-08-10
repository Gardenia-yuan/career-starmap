"""Rule-grounded scheduler for prerequisite-aware learning paths.

The dependency graph and resource catalog are the source of truth.  An optional
LLM agent may add prose, but it cannot change skills, ordering, resources, or
estimated hours produced by this module.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus

from app.config import settings
from app.agents.skill_clusterer import ConstrainedSkillClusterer
from app.models import (
    LearnerProfile,
    LearningPath,
    LearningPathNarrative,
    LearningResource,
    LearningSession,
    ResumeData,
    SkillFeatures,
    SkillGap,
    TopicItem,
)
from app.prompts.learning_path import LEARNING_PATH_SCHEDULER_TASK_PROMPT


_STAGE_META = {
    "foundation": ("基础准备", "先补齐后续技能需要的通用基础。"),
    "development": ("核心技能", "围绕目标岗位的核心技术开展练习。"),
    "advanced": ("综合进阶", "在已有基础上完成进阶能力建设。"),
    "supplementary": ("补充能力", "补充图谱外技能，并结合岗位要求验证。"),
}
_LEVEL_VALUE = {"unlearned": 0, "beginner": 1, "intermediate": 2, "advanced": 3}


class LearningPathScheduler:
    """Load JSON catalogs and construct a reproducible learning-path skeleton."""

    def __init__(
        self,
        *,
        dependency_path: Path | None = None,
        resources_path: Path | None = None,
        skill_groups_path: Path | None = None,
        skill_descriptions_path: Path | None = None,
        embedding_path: Path | None = None,
        agent: Any | None = None,
    ) -> None:
        self._dependency_path = dependency_path or settings.skill_dependency_path
        self._resources_path = resources_path or settings.learning_resources_path
        self._skill_groups_path = skill_groups_path or settings.skill_groups_path
        self._skill_descriptions_path = skill_descriptions_path or settings.skill_descriptions_path
        self._embedding_path = embedding_path or settings.skill_embedding_path
        self._agent = agent
        self._prerequisites = self._load_dependencies(self._dependency_path)
        self._clusters = self._load_skill_groups(self._skill_groups_path)
        self._resources = self._load_resources(self._resources_path)
        self._skill_features = self._load_skill_features(self._skill_descriptions_path)
        self._canonical_names = self._build_canonical_names()
        self._skill_clusterer = ConstrainedSkillClusterer(
            self._embedding_path,
            self._prerequisites,
        )

    @staticmethod
    def _load_json(path: Path) -> dict[str, Any]:
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError as exc:
            raise FileNotFoundError(f"JSON data file not found: {path}") from exc
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid JSON data file: {path}") from exc
        if not isinstance(payload, dict):
            raise ValueError(f"JSON root must be an object: {path}")
        return payload

    @classmethod
    def _load_dependencies(cls, path: Path) -> dict[str, list[str]]:
        data = cls._load_json(path)
        relations = data.get("relations")
        if not isinstance(relations, list):
            raise ValueError(f"Invalid dependency relations in: {path}")
        prerequisites: dict[str, list[str]] = {}
        for relation in relations:
            if not isinstance(relation, dict):
                continue
            prerequisite = relation.get("prerequisite")
            dependent = relation.get("dependent")
            if not isinstance(prerequisite, str) or not isinstance(dependent, str):
                continue
            prerequisite = prerequisite.strip()
            dependent = dependent.strip()
            if not prerequisite or not dependent:
                continue
            prerequisites.setdefault(dependent, [])
            if prerequisite not in prerequisites[dependent]:
                prerequisites[dependent].append(prerequisite)
        return prerequisites

    @classmethod
    def _load_skill_groups(cls, path: Path) -> dict[str, list[str]]:
        data = cls._load_json(path)
        groups = data.get("groups")
        if not isinstance(groups, list):
            raise ValueError(f"Invalid skill groups in: {path}")
        result: dict[str, list[str]] = {}
        for group in groups:
            if not isinstance(group, dict):
                continue
            name = group.get("name")
            skills = group.get("skills")
            if isinstance(name, str) and isinstance(skills, list):
                result[name] = [str(skill) for skill in skills if str(skill).strip()]
        return result

    @classmethod
    def _load_resources(cls, path: Path) -> dict[str, dict[str, Any]]:
        data = cls._load_json(path)
        skills = data.get("skills")
        if isinstance(skills, dict):
            return {str(name): dict(value) for name, value in skills.items() if isinstance(value, dict)}
        raise ValueError(f"Invalid skill resources in: {path}")

    @classmethod
    def _load_skill_features(cls, path: Path) -> dict[str, SkillFeatures]:
        data = cls._load_json(path)
        descriptions = data.get("descriptions")
        if not isinstance(descriptions, list):
            raise ValueError(f"Invalid skill descriptions in: {path}")

        result: dict[str, SkillFeatures] = {}
        for item in descriptions:
            if not isinstance(item, dict) or not isinstance(item.get("skill"), str):
                continue
            raw = item.get("description")
            if not isinstance(raw, dict):
                continue

            result[item["skill"]] = SkillFeatures(
                brief=str(raw.get("brief", "")),
                value_proposition=str(raw.get("value_proposition", "")),
                use_cases=[str(value) for value in raw.get("use_cases", []) if str(value).strip()],
                core_topics=[str(value) for value in raw.get("core_topics", []) if str(value).strip()],
            )
        return result

    def _features_for(self, skill: str) -> SkillFeatures | None:
        features = self._skill_features.get(skill)
        if features is not None:
            return features
        matches = [
            value
            for name, value in self._skill_features.items()
            if name.casefold() == skill.casefold()
        ]
        return matches[0] if len(matches) == 1 else None

    def _build_canonical_names(self) -> dict[str, str]:
        names = set(self._prerequisites) | set(self._resources)
        return {name.casefold(): name for name in names}

    def canonicalize(self, skill_name: str) -> str:
        """Return a catalog skill name when case-only normalization is sufficient."""
        normalized = skill_name.strip()
        return self._canonical_names.get(normalized.casefold(), normalized)

    def build_profile(
        self,
        resume: ResumeData,
        target_role: str,
        skill_gaps: Iterable[SkillGap],
    ) -> LearnerProfile:
        """Build fact-only user profile from structured resume and gap analysis."""
        gaps = list(skill_gaps)
        if resume.raw_text.strip():
            # Reuse the vocabulary scanner so current skills are grounded in
            # the original resume text rather than LLM-produced field values.
            from app.agents.skill_requirement_mapper import SkillRequirementMapper

            matches = SkillRequirementMapper.scan_candidate_skills(resume.raw_text)
            current_skills = self._unique(
                str(item["skill"])
                for item in matches
                if isinstance(item, dict) and str(item.get("skill", "")).strip()
            )
        else:
            # Keep programmatic ResumeData callers compatible when no source
            # text is available; parsed uploads always populate raw_text.
            current_skills = self._unique(
                self.canonicalize(name) for name in resume.technical_skills if name.strip()
            )
        current_set = set(current_skills)

        missing_skills: list[str] = []
        levels: dict[str, str] = {}
        strengths: list[str] = []
        for gap in gaps:
            name = self.canonicalize(gap.name)
            levels[name] = gap.current_level.value
            if gap.is_gap:
                missing_skills.append(name)
            elif _LEVEL_VALUE[gap.current_level.value] > 0:
                strengths.append(name)

        missing = self._unique(missing_skills)
        route = self._topological_route(missing, current_set)
        prerequisites = [skill for skill in route if skill not in set(missing)]
        return LearnerProfile(
            target_role=target_role.strip(),
            current_skills=current_skills,
            missing_skills=missing,
            skill_levels=levels,
            existing_strengths=self._unique(strengths),
            prerequisite_skills_to_learn=prerequisites,
            resume_summary=resume.summary.strip(),
        )

    def build_path(self, profile: LearnerProfile) -> LearningPath:
        """Build a deterministic path: expand prerequisites, cluster, bind resources."""
        ordered_skills = self._topological_route(profile.missing_skills, set(profile.current_skills))
        skill_groups = self._skill_clusterer.cluster(ordered_skills)

        sessions: list[LearningSession] = []
        for skills in skill_groups:
            topics = [self._topic_for(skill) for skill in skills]
            sessions.append(
                LearningSession(
                    session_id=len(sessions) + 1,
                    title="",
                    objectives=[],
                    topics=topics,
                    estimated_hours=sum(max(1, topic.estimated_minutes // 60) for topic in topics),
                    skills=skills,
                )
            )

        return LearningPath(
            goal_role=profile.target_role,
            total_sessions=len(sessions),
            total_estimated_hours=sum(session.estimated_hours for session in sessions),
            sessions=sessions,
        )

    def enrich(self, profile: LearnerProfile, path: LearningPath) -> tuple[LearnerProfile, LearningPath]:
        """Let an injected LLM agent add text only; reject any structural deviation by merge rules."""
        if self._agent is None or not path.sessions:
            return profile, path
        raw = self._agent.invoke(
            {
                "learner_profile_json": profile.model_dump_json(indent=2),
                "learning_path_json": path.model_dump_json(indent=2),
            },
            task_prompt=LEARNING_PATH_SCHEDULER_TASK_PROMPT,
        )
        narrative = LearningPathNarrative.model_validate(raw)
        profile.profile_summary = narrative.profile_summary.strip()[:80]
        profile.learning_strategy = narrative.learning_strategy.strip()[:80]
        path.overview = narrative.path_overview.strip()[:80]

        by_id = {item.session_id: item for item in narrative.sessions}
        for session in path.sessions:
            item = by_id.get(session.session_id)
            if item is None:
                continue
            if item.title.strip():
                session.title = item.title.strip()[:12]
            if item.objectives:
                session.objectives = [text.strip()[:40] for text in item.objectives if text.strip()][:3]
            for topic in session.topics:
                description = item.topic_descriptions.get(topic.name, "").strip()
                if description:
                    topic.description = description[:40]
        return profile, path

    def _topological_route(self, targets: Iterable[str], current_skills: set[str]) -> list[str]:
        targets = self._unique(self.canonicalize(skill) for skill in targets if skill.strip())
        current_skills = self._expand_known_skills(current_skills)
        target_set = set(targets)
        visited: set[str] = set()
        visiting: set[str] = set()
        ordered: list[str] = []

        def visit(skill: str) -> None:
            if skill in visited:
                return
            if skill in visiting:
                raise ValueError(f"Cyclic dependency detected at skill: {skill}")
            visiting.add(skill)
            for prerequisite in self._prerequisites.get(skill, []):
                prerequisite = self.canonicalize(prerequisite)
                if prerequisite not in current_skills or prerequisite in target_set:
                    visit(prerequisite)
            visiting.remove(skill)
            visited.add(skill)
            if skill not in current_skills or skill in target_set:
                ordered.append(skill)

        for target in targets:
            visit(target)
        return ordered

    def _expand_known_skills(self, current_skills: Iterable[str]) -> set[str]:
        """Treat prerequisites of mastered skills as mastered transitively."""
        known = {self.canonicalize(skill) for skill in current_skills if skill.strip()}
        visited: set[str] = set()
        visiting: set[str] = set()

        def visit(skill: str) -> None:
            skill = self.canonicalize(skill)
            if skill in visited:
                return
            if skill in visiting:
                raise ValueError(f"Cyclic dependency detected at skill: {skill}")
            visiting.add(skill)
            for prerequisite in self._prerequisites.get(skill, []):
                prerequisite = self.canonicalize(prerequisite)
                visit(prerequisite)
                known.add(prerequisite)
            visiting.remove(skill)
            visited.add(skill)

        for skill in list(known):
            visit(skill)
        return known

    def _stage_for(self, skill: str) -> str:
        if skill not in self._prerequisites and skill not in self._resources:
            return "supplementary"
        depth = self._dependency_depth(skill, set())
        if depth == 0:
            return "foundation"
        if depth == 1:
            return "development"
        return "advanced"

    def _dependency_depth(self, skill: str, stack: set[str]) -> int:
        if skill in stack:
            raise ValueError(f"Cyclic dependency detected at skill: {skill}")
        prerequisites = self._prerequisites.get(skill, [])
        if not prerequisites:
            return 0
        return 1 + max(self._dependency_depth(item, stack | {skill}) for item in prerequisites)

    def _cluster_title(self, skills: list[str], fallback: str) -> str:
        skill_set = set(skills)
        candidates = [
            (len(skill_set.intersection(cluster_skills)), cluster_name)
            for cluster_name, cluster_skills in self._clusters.items()
        ]
        score, title = max(candidates, default=(0, fallback))
        return title if score else fallback

    def _topic_for(self, skill: str) -> TopicItem:
        entry = self._resources.get(skill, {})
        recommended_hours = int(entry.get("recommended_hours", 6))
        raw_resources = entry.get("resources", [])
        resources = [
            LearningResource(
                title=str(item.get("title", f"{skill} 学习资料")),
                url=str(item.get("url", "")),
                resource_type=str(item.get("type", "资料")),
                provider=str(item.get("provider", "")),
                difficulty=str(item.get("difficulty", "")),
                estimated_hours=int(item.get("estimated_hours", 0)),
            )
            for item in raw_resources
            if isinstance(item, dict)
        ]
        if not resources:
            resources = [
                LearningResource(
                    title=f"检索 {skill} 学习资源",
                    url=f"https://www.google.com/search?q={quote_plus(skill + ' 教程')}",
                    resource_type="检索建议",
                    description="该技能暂未收录到资源目录。",
                )
            ]
        return TopicItem(
            name=skill,
            description=str(entry.get("summary", "根据岗位要求完成基础学习与实践。")),
            estimated_minutes=recommended_hours * 60,
            resources=resources,
            features=self._features_for(skill),
        )

    @staticmethod
    def _unique(items: Iterable[str]) -> list[str]:
        result: list[str] = []
        seen: set[str] = set()
        for item in items:
            normalized = item.strip()
            key = normalized.casefold()
            if normalized and key not in seen:
                seen.add(key)
                result.append(normalized)
        return result


__all__ = ["LearningPathScheduler"]
