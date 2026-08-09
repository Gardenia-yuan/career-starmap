"""LLM agent for mapping a target JD to structured skill requirements."""

from __future__ import annotations

import json
import re
from typing import Any, Optional, List, Dict

from app.agents.base_agent import BaseAgent
from app.models import SkillRequirement, SkillRequirements
from app.prompts.skill_gap import (
    SKILL_REQUIREMENT_MAPPER_SYSTEM_PROMPT,
    SKILL_REQUIREMENT_MAPPER_TASK_PROMPT,
)
from rag.config import SKILL_PATTERNS
from rag.skill_extraction import contains_term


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
        """Select and level skills from a vocabulary-derived JD candidate set."""
        candidates = self.scan_candidate_skills(job_description)  # list[dict]
        skill_names = [item["skill"] for item in candidates]      # 提取规范名称列表

        context = (
            f"目标岗位：{target_role.strip()}\n"
            f"岗位证据：\n{job_description.strip()}"
        )
        raw = self._agent.invoke(
            {
                "job_description": context,
                "candidate_skills": json.dumps(candidates, ensure_ascii=False),  # 完整信息（含匹配术语）
            },
            task_prompt=SKILL_REQUIREMENT_MAPPER_TASK_PROMPT,
        )
        parsed = _as_json_object(raw, "SkillRequirementMapper")
        validated = SkillRequirements.model_validate(parsed)

        candidate_by_key = {name.casefold(): name for name in skill_names}  # 用技能名称构建索引
        requirements: list[SkillRequirement] = []
        seen: set[str] = set()
        for item in validated.skill_requirements:
            name = self._match_candidate(item.name, skill_names, candidate_by_key)  # 传入 skill_names
            if name is None:
                continue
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

    @staticmethod
    def scan_candidate_skills(job_description: str) -> List[Dict[str, object]]:
        """
        从 JD 文本中提取规范技能，并返回每个技能匹配到的术语列表。
        
        返回格式:
            [
                {"skill": "Python", "matched_terms": ["python3", "Python"]},
                ...
            ]
        技能和术语均已去重。
        """
        text = job_description or ""
        result = []

        for canonical, aliases in SKILL_PATTERNS.items():
            matched = set()  # 使用集合自动去重

            # 检查规范词本身
            if canonical and canonical.strip():
                term = canonical
                if not re.search(r"[\u4e00-\u9fff]", term):
                    if contains_term(text, term):
                        matched.add(term)
                else:
                    if term.lower() in text.lower():
                        matched.add(term)

            # 检查所有别名
            for alias in aliases:
                if alias and alias.strip():
                    term = alias
                    if not re.search(r"[\u4e00-\u9fff]", term):
                        if contains_term(text, term):
                            matched.add(term)
                    else:
                        if term.lower() in text.lower():
                            matched.add(term)

            if matched:
                result.append({
                    "skill": canonical,
                    "matched_terms": list(matched)  # 转换为列表
                })

        return result

    @staticmethod
    def _match_candidate(
        value: str,
        candidates: list[str],
        candidate_by_key: dict[str, str],
    ) -> str | None:
        """Normalize an LLM item and reject names outside the candidate set."""
        name = str(value or "").strip()
        if not name:
            return None
        direct = candidate_by_key.get(name.casefold())
        if direct:
            return direct
        for canonical in candidates:
            aliases = SKILL_PATTERNS.get(canonical, ())
            if any(
                name.casefold() == term.casefold()
                for term in (canonical, *aliases)
                if term
            ):
                return canonical
        return None


__all__ = ["SkillRequirementMapper"]
