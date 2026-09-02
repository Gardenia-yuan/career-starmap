"""Rule-grounded scheduler for prerequisite-aware learning paths.

The dependency graph and resource catalog are the source of truth.  An optional
LLM agent may add prose, but it cannot change skills, ordering, resources, or
estimated hours produced by this module.
"""

from __future__ import annotations

import json
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from collections.abc import Iterable
from pathlib import Path
from typing import Any
from urllib.parse import quote_plus
from langchain_openai import OpenAIEmbeddings
from preprocess.build_skill_embedding import build_embedding_text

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
from app.services.skill_dependency import SkillDependencyResolver


_STAGE_META = {
    "foundation": ("基础准备", "先补齐后续技能需要的通用基础。"),
    "development": ("核心技能", "围绕目标岗位的核心技术开展练习。"),
    "advanced": ("综合进阶", "在已有基础上完成进阶能力建设。"),
    "supplementary": ("补充能力", "补充图谱外技能，并结合岗位要求验证。"),
}
_LEVEL_VALUE = {"unlearned": 0, "beginner": 1, "intermediate": 2, "advanced": 3}
logger = logging.getLogger(__name__)


class LearningPathScheduler:
    """Load JSON catalogs and construct a reproducible learning-path skeleton."""

    def __init__(
        self,
        *,
        dependency_path: Path | None = None,
        resources_path: Path | None = None,
        skill_descriptions_path: Path | None = None,
        embedding_path: Path | None = None,
        agent: Any | None = None,
    ) -> None:
        self._dependency_path = dependency_path or settings.skill_dependency_path
        self._resources_path = resources_path or settings.learning_resources_path
        self._skill_descriptions_path = skill_descriptions_path or settings.skill_descriptions_path
        self._embedding_path = embedding_path or settings.skill_embedding_path
        self._agent = agent
        self._dependency_resolver = SkillDependencyResolver(
            self._dependency_path,
            strict=True,
        )
        self._prerequisites = self._dependency_resolver.prerequisites
        self._resources = self._load_resources(self._resources_path)
        self._skill_features = self._load_skill_features(self._skill_descriptions_path)
        self._skill_embedding_texts = self._load_skill_embedding_texts(self._skill_descriptions_path)
        self._canonical_names = self._build_canonical_names()
        # Embeddings are generated for the current route at runtime. The path
        # is retained only for backwards-compatible constructor injection.
        self._skill_clusterer = ConstrainedSkillClusterer(None, self._prerequisites)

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
        """Compatibility wrapper for callers that used the old loader."""
        return SkillDependencyResolver(path, strict=True).prerequisites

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

    @classmethod
    def _load_skill_embedding_texts(cls, path: Path) -> dict[str, str]:
        data = cls._load_json(path)
        rows = data.get("descriptions", [])
        result: dict[str, str] = {}
        for item in rows:
            if not isinstance(item, dict) or not isinstance(item.get("skill"), str):
                continue
            if isinstance(item.get("description"), dict):
                result[item["skill"]] = build_embedding_text(item)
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
        canonical = {name.casefold(): name for name in names}
        if "linux" in canonical:
            canonical.setdefault("linux基础", canonical["linux"])
        return canonical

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
        existing_strengths = self._unique(strengths)
        # The API's current_skills represents all known capabilities: skills
        # grounded directly in the resume plus strengths confirmed by gap
        # analysis. Keep the original resume order and append new strengths.
        current_skills = self._unique([*current_skills, *existing_strengths])
        current_set = set(current_skills)
        route = self._topological_route(missing, current_set)
        prerequisites = [skill for skill in route if skill not in set(missing)]
        return LearnerProfile(
            target_role=target_role.strip(),
            current_skills=current_skills,
            missing_skills=missing,
            skill_levels=levels,
            existing_strengths=existing_strengths,
            prerequisite_skills_to_learn=prerequisites,
            resume_summary=resume.summary.strip(),
        )

    def build_path(self, profile: LearnerProfile) -> LearningPath:
        """Build a deterministic path: expand prerequisites, cluster, bind resources."""
        ordered_skills = self._topological_route(profile.missing_skills, set(profile.current_skills))
        runtime_embeddings = self._embed_route_skills(ordered_skills)
        skill_groups = self._skill_clusterer.cluster(ordered_skills, runtime_embeddings)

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
        return self._dependency_resolver.topological_route(
            targets,
            current_skills,
            canonicalize=self.canonicalize,
        )

    def _embedding_text_for(self, skill: str) -> str:
        if skill in self._skill_embedding_texts:
            return self._skill_embedding_texts[skill]
        features = self._features_for(skill)
        if features is None:
            return f"技能名称：{skill}\n简介：{skill} 技能及其相关工程实践。\n核心知识点：{skill}"
        return "\n".join(
            (
                f"技能名称：{skill}",
                f"简介：{features.brief}",
                f"价值定位：{features.value_proposition}",
                f"典型应用：{'、'.join(features.use_cases)}",
                f"核心知识点：{'、'.join(features.core_topics)}",
            )
        )

    def _embed_route_skills(self, skills: Iterable[str]) -> dict[str, list[float]]:
        """Embed all route skills in batches of 50, concurrently up to five batches."""
        names = list(dict.fromkeys(str(skill).strip() for skill in skills if str(skill).strip()))
        if not names:
            return {}
        if not settings.openai_api_key or not settings.openai_base_url:
            logger.warning("Embedding credentials are unavailable; clustering will use dependency order.")
            return {}
        try:
            def embed_batch(batch: list[str]) -> list[list[float]]:
                client = OpenAIEmbeddings(
                    model=settings.embedding_model,
                    api_key=settings.openai_embedding_api_key,
                    base_url=settings.openai_embedding_base_url,
                    chunk_size=50,
                    max_retries=3,
                )
                return client.embed_documents([self._embedding_text_for(name) for name in batch])

            batches = [names[i : i + 50] for i in range(0, len(names), 50)]
            vectors: list[list[float] | None] = [None] * len(names)
            offsets = {id(batch): sum(len(x) for x in batches[:index]) for index, batch in enumerate(batches)}
            with ThreadPoolExecutor(max_workers=min(5, len(batches))) as pool:
                futures = {pool.submit(embed_batch, batch): batch for batch in batches}
                for future in as_completed(futures):
                    batch = futures[future]
                    start = offsets[id(batch)]
                    result = future.result()
                    vectors[start : start + len(result)] = result
            return {name: vector for name, vector in zip(names, vectors) if vector}
        except Exception as exc:
            logger.warning("Runtime skill embedding failed; clustering will use dependency order: %s", exc)
            return {}

    def _expand_known_skills(self, current_skills: Iterable[str]) -> set[str]:
        """Treat prerequisites of mastered skills as mastered transitively."""
        return self._dependency_resolver.expand_known_skills(
            current_skills,
            canonicalize=self.canonicalize,
        )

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
        return self._dependency_resolver.dependency_depth(
            skill,
            canonicalize=self.canonicalize,
            stack=stack,
        )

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
                    url=f"https://www.baidu.com/s?wd={quote_plus(skill + ' 教程')}",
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
