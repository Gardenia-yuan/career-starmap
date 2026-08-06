"""LLM agent for mapping a target JD to structured skill requirements."""

from __future__ import annotations

import json
from typing import Any, Optional

from app.agents.base_agent import BaseAgent
from app.models import SkillRequirement, SkillRequirements
from app.prompts.skill_gap import (
    SKILL_REQUIREMENT_MAPPER_SYSTEM_PROMPT,
    SKILL_REQUIREMENT_MAPPER_TASK_PROMPT,
)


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


class SkillRequirementMapper:
    """Map a target role and its JD evidence to up to ten skill requirements."""

    def __init__(self, model: Any = None, agent: Optional[Any] = None) -> None:
        if agent is None and model is None:
            raise ValueError("Either model or agent must be provided.")
        self._agent = agent or BaseAgent(
            model=model,
            system_prompt=SKILL_REQUIREMENT_MAPPER_SYSTEM_PROMPT,
            json_output=True,
            exclude_think=True,
        )

    def map_job_requirements(
        self,
        target_role: str,
        job_description: str,
    ) -> SkillRequirements:
        """Extract validated, unique requirements from retrieved JD evidence."""
        context = (
            f"目标岗位：{target_role.strip()}\n"
            f"岗位证据：\n{job_description.strip()}"
        )
        raw = self._agent.invoke(
            {"job_description": context},
            task_prompt=SKILL_REQUIREMENT_MAPPER_TASK_PROMPT,
        )
        parsed = _as_json_object(raw, "SkillRequirementMapper")
        validated = SkillRequirements.model_validate(parsed)

        requirements: list[SkillRequirement] = []
        seen: set[str] = set()
        for item in validated.skill_requirements:
            name = item.name.strip()
            key = name.casefold()
            if name and key not in seen:
                seen.add(key)
                requirements.append(
                    SkillRequirement(name=name, required_level=item.required_level)
                )
            if len(requirements) == 10:
                break
        if not requirements:
            raise ValueError("SkillRequirementMapper returned no usable skill requirements.")
        return SkillRequirements(skill_requirements=requirements)


__all__ = ["SkillRequirementMapper"]
