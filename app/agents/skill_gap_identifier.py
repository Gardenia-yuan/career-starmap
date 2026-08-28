"""LLM agent for comparing a structured resume against skill requirements."""

from __future__ import annotations

import json
from typing import Any, Optional

from app.agents.base_agent import BaseAgent
from app.models import (
    Confidence,
    LevelCurrent,
    LevelRequired,
    ResumeData,
    SkillGap,
    SkillGaps,
    SkillRequirements,
)
from app.prompts.skill_gap import (
    SKILL_GAP_IDENTIFIER_SYSTEM_PROMPT,
    SKILL_GAP_IDENTIFIER_TASK_PROMPT,
)
from app.services.skill_dependency import SkillDependencyResolver

_LEVEL_ORDER = {
    LevelCurrent.unlearned.value: 0,
    LevelCurrent.beginner.value: 1,
    LevelCurrent.intermediate.value: 2,
    LevelCurrent.advanced.value: 3,
}


def _as_json_object(value: Any, context: str) -> dict[str, Any]:
    if isinstance(value, dict):
        return value
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except json.JSONDecodeError as exc:
            raise ValueError(f"{context} did not return valid JSON.") from exc
        if isinstance(parsed, dict):
            return parsed
    raise ValueError(f"{context} did not return a JSON object.")


class SkillGapIdentifier:
    """Infer current levels and return one consistent gap item per requirement."""

    def __init__(
        self,
        model: Any = None,
        agent: Optional[Any] = None,
        dependency_resolver: Optional[SkillDependencyResolver] = None,
    ) -> None:
        if agent is None and model is None:
            raise ValueError("Either model or agent must be provided.")
        self._agent = agent or BaseAgent(
            model=model,
            system_prompt=SKILL_GAP_IDENTIFIER_SYSTEM_PROMPT,
            json_output=True,
            exclude_think=True,
        )
        self._dependency_resolver = dependency_resolver or SkillDependencyResolver()

    def identify_skill_gaps(
        self,
        resume: ResumeData,
        skill_requirements: SkillRequirements,
    ) -> SkillGaps:
        """Compare a resume with requirements and reconcile LLM output safely."""
        raw = self._agent.invoke(
            {
                "technical_skills_json": json.dumps(resume.technical_skills, ensure_ascii=False),
                "technical_skill_levels_json": json.dumps(
                    {name: level.value for name, level in resume.technical_skill_levels.items()},
                    ensure_ascii=False,
                ),
                "resume_raw_text": resume.raw_text,
                "resume_summary": resume.summary,
                "resume_certifications_json": json.dumps(resume.certifications, ensure_ascii=False),
                "resume_experience_json": json.dumps(
                    [item.model_dump(mode="json") for item in resume.work_experience],
                    ensure_ascii=False,
                ),
                "resume_education_json": json.dumps(
                    [item.model_dump(mode="json") for item in resume.education],
                    ensure_ascii=False,
                ),
                "resume_projects_json": json.dumps(
                    [item.model_dump(mode="json") for item in resume.projects],
                    ensure_ascii=False,
                ),
                "skill_requirements_json": skill_requirements.model_dump_json(),
            },
            task_prompt=SKILL_GAP_IDENTIFIER_TASK_PROMPT,
        )
        parsed = _as_json_object(raw, "SkillGapIdentifier")
        raw_gaps = parsed.get("skill_gaps", [])
        if not isinstance(raw_gaps, list):
            raise ValueError("SkillGapIdentifier.skill_gaps must be a list.")

        by_name = {
            str(item.get("name", "")).strip().casefold(): item
            for item in raw_gaps
            if isinstance(item, dict) and str(item.get("name", "")).strip()
        }
        reconciled: list[SkillGap] = []
        for requirement in skill_requirements.skill_requirements:
            raw_gap = by_name.get(requirement.name.casefold(), {})
            try:
                current_level = LevelCurrent(raw_gap.get("current_level", "unlearned"))
            except ValueError:
                current_level = LevelCurrent.unlearned
            try:
                confidence = Confidence(raw_gap.get("level_confidence", "low"))
            except ValueError:
                confidence = Confidence.low

            is_gap = (
                _LEVEL_ORDER[current_level.value]
                < _LEVEL_ORDER[requirement.required_level.value]
            )
            reason = str(raw_gap.get("reason", "")).strip()
            if not reason:
                reason = "简历未提供足够的技能证据"
                confidence = Confidence.low
            reconciled.append(
                SkillGap(
                    name=requirement.name,
                    is_gap=is_gap,
                    required_level=requirement.required_level,
                    current_level=current_level,
                    reason=reason[:80],
                    level_confidence=confidence,
                )
            )
        return self._validate_dependency_consistency(SkillGaps(skill_gaps=reconciled))

    def _validate_dependency_consistency(self, gaps: SkillGaps) -> SkillGaps:
        """Ensure learned skills do not have unlearned prerequisites.

        The LLM can infer a level for a dependent skill without explicitly
        mentioning the learner's prerequisite knowledge.  The dependency
        catalog supplies a conservative consistency rule: every prerequisite
        of a non-unlearned skill is at least beginner/了解.  Only existing gap
        items are changed; this layer never invents a new job requirement.
        """
        by_name = {gap.name.casefold(): gap for gap in gaps.skill_gaps}
        learned = [
            gap
            for gap in gaps.skill_gaps
            if gap.current_level != LevelCurrent.unlearned
        ]

        updates: dict[str, SkillGap] = {}
        for dependent in learned:
            for prerequisite_name in self._dependency_resolver.all_prerequisites(dependent.name):
                prerequisite = by_name.get(prerequisite_name.casefold())
                if prerequisite is None or prerequisite.current_level != LevelCurrent.unlearned:
                    continue
                required = prerequisite.required_level
                inferred_level = LevelCurrent.beginner
                inferred_is_gap = _LEVEL_ORDER[inferred_level.value] < _LEVEL_ORDER[required.value]
                reason = (
                    f"根据依赖关系推断：已具备“{dependent.name}”的非零掌握程度，"
                    f"其前置技能“{prerequisite.name}”至少应达到了解程度。"
                )
                updates[prerequisite.name.casefold()] = prerequisite.model_copy(
                    update={
                        "current_level": inferred_level,
                        "is_gap": inferred_is_gap,
                        "reason": reason[:80],
                        "level_confidence": Confidence.medium,
                    }
                )

        if not updates:
            return gaps
        return SkillGaps(
            skill_gaps=[updates.get(gap.name.casefold(), gap) for gap in gaps.skill_gaps]
        )


__all__ = ["SkillGapIdentifier"]
