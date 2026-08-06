"""Learning-path service: profile construction, rule scheduling, optional LLM narration."""

from __future__ import annotations

import logging
from typing import Any

from app.agents.base_agent import BaseAgent
from app.agents.learning_path_scheduler import LearningPathScheduler
from app.agents.llm_factory import LLMFactory
from app.models import GapAnalysisResponse, LearningPlanResult, ResumeData, SkillGap
from app.prompts.learning_path import LEARNING_PATH_SCHEDULER_SYSTEM_PROMPT

logger = logging.getLogger(__name__)


class LearningPlanner:
    """Build a grounded learner profile and a prerequisite-aware learning path.

    The deterministic scheduler always runs first.  LLM output is optional and
    limited to explanatory text, so an unavailable model cannot break a path or
    alter its skills, dependency ordering, resources, or estimated hours.
    """

    def __init__(
        self,
        *,
        scheduler: LearningPathScheduler | None = None,
        agent: Any | None = None,
        model: Any | None = None,
        use_llm: bool = True,
    ) -> None:
        if scheduler is not None:
            self.scheduler = scheduler
            self.use_llm = use_llm
            return

        if use_llm and agent is None:
            try:
                agent = BaseAgent(
                    model=model or LLMFactory.create(),
                    system_prompt=LEARNING_PATH_SCHEDULER_SYSTEM_PROMPT,
                    json_output=True,
                    exclude_think=True,
                )
            except Exception as exc:
                logger.warning("Learning-path LLM initialization failed; rule-only mode enabled: %s", exc)
                agent = None

        self.scheduler = LearningPathScheduler(agent=agent)
        self.use_llm = use_llm and agent is not None

    def build_learner_profile(
        self,
        resume: ResumeData,
        target_role: str,
        skill_gaps: list[SkillGap],
    ):
        """Build a fact-grounded profile from resume skills and gap-analysis output."""
        if not target_role or not target_role.strip():
            raise ValueError("target_role must not be empty.")
        return self.scheduler.build_profile(resume, target_role, skill_gaps)

    def plan(
        self,
        resume: ResumeData,
        target_role: str,
        skill_gaps: list[SkillGap],
    ) -> LearningPlanResult:
        """Generate a structured path; LLM prose failures fall back to the rule path."""
        profile = self.build_learner_profile(resume, target_role, skill_gaps)
        path = self.scheduler.build_path(profile)
        if self.use_llm:
            try:
                profile, path = self.scheduler.enrich(profile, path)
            except Exception as exc:
                logger.warning("Learning-path narrative generation failed; using rule path: %s", exc)
        return LearningPlanResult(learner_profile=profile, learning_path=path)

    def plan_from_gap_analysis(self, analysis: GapAnalysisResponse) -> LearningPlanResult:
        """Convenience entry point for the Phase 4 to Phase 5 hand-off."""
        return self.plan(
            resume=analysis.resume,
            target_role=analysis.target_role,
            skill_gaps=analysis.skill_gaps.skill_gaps,
        )


__all__ = ["LearningPlanner"]
