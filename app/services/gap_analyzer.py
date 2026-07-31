"""Orchestration service for resume-to-target-role skill gap analysis."""

from __future__ import annotations

from typing import Any, Optional

from app.agents import LLMFactory
from app.agents.skill_gap_identifier import SkillGapIdentifier
from app.agents.skill_requirement_mapper import SkillRequirementMapper
from app.models import GapAnalysisResponse, ResumeData, SkillGaps, SkillRequirements
from rag.evidence_store import EvidenceStore

_LEVEL_VALUE = {
    "unlearned": 0,
    "beginner": 1,
    "intermediate": 2,
    "advanced": 3,
}


class GapAnalyzer:
    """Retrieve target JD evidence, map requirements, then identify resume gaps."""

    def __init__(
        self,
        evidence_store: Optional[EvidenceStore] = None,
        model: Any = None,
        requirement_mapper: Optional[SkillRequirementMapper] = None,
        gap_identifier: Optional[SkillGapIdentifier] = None,
    ) -> None:
        self.evidence_store = evidence_store
        if requirement_mapper is None or gap_identifier is None:
            model = model or LLMFactory.create()
        self.requirement_mapper = requirement_mapper or SkillRequirementMapper(model=model)
        self.gap_identifier = gap_identifier or SkillGapIdentifier(model=model)

    def _build_jd_context(
        self,
        target_role: str,
        target_job_description: Optional[str],
    ) -> str:
        if target_job_description and target_job_description.strip():
            return target_job_description.strip()
        if self.evidence_store is None:
            return f"目标岗位：{target_role}"

        records = self.evidence_store.retrieve(target_role, k=5)
        if not records:
            return f"目标岗位：{target_role}"
        return "\n\n".join(
            f"岗位：{record.title}\n公司：{record.company}\n职位描述：{record.description[:4000]}"
            for record in records
        )

    @staticmethod
    def _overall_match_rate(skill_gaps: SkillGaps) -> float:
        if not skill_gaps.skill_gaps:
            return 0.0
        ratios = [
            min(
                1.0,
                _LEVEL_VALUE[gap.current_level.value]
                / _LEVEL_VALUE[gap.required_level.value],
            )
            for gap in skill_gaps.skill_gaps
        ]
        return round(100.0 * sum(ratios) / len(ratios), 1)

    def analyze(
        self,
        resume: ResumeData,
        target_role: str,
        target_job_description: Optional[str] = None,
    ) -> GapAnalysisResponse:
        """Return structured requirements, gaps, and a level-aware match rate."""
        normalized_role = target_role.strip()
        if not normalized_role:
            raise ValueError("target_role must not be empty.")
        jd_context = self._build_jd_context(normalized_role, target_job_description)
        requirements = self.requirement_mapper.map_job_requirements(
            normalized_role,
            jd_context,
        )
        gaps = self.gap_identifier.identify_skill_gaps(resume, requirements)
        return GapAnalysisResponse(
            resume=resume,
            target_role=normalized_role,
            skill_requirements=requirements,
            skill_gaps=gaps,
            overall_match_rate=self._overall_match_rate(gaps),
        )


__all__ = ["GapAnalyzer"]
