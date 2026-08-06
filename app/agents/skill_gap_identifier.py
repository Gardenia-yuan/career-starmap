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
from app.services.ats_scorer import get_resume_text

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

    def __init__(self, model: Any = None, agent: Optional[Any] = None) -> None:
        if agent is None and model is None:
            raise ValueError("Either model or agent must be provided.")
        self._agent = agent or BaseAgent(
            model=model,
            system_prompt=SKILL_GAP_IDENTIFIER_SYSTEM_PROMPT,
            json_output=True,
            exclude_think=True,
        )

    def identify_skill_gaps(
        self,
        resume: ResumeData,
        skill_requirements: SkillRequirements,
    ) -> SkillGaps:
        """Compare a resume with requirements and reconcile LLM output safely."""
        raw = self._agent.invoke(
            {
                "resume_skills": get_resume_text(resume),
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
        return SkillGaps(skill_gaps=reconciled)


__all__ = ["SkillGapIdentifier"]
