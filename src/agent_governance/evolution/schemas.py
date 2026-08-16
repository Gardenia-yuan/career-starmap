"""Strict contracts for the Stage-E offline evolution loop."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import Field, model_validator

from ..schemas import (
    AgentRole,
    DatasetRole,
    GovernanceDecision,
    ReviewErrorType,
    StrictModel,
    SupportLevel,
)


class ReviewedCase(StrictModel):
    case_id: str = Field(min_length=1)
    review_id: str = Field(min_length=1)
    subject_id: str = Field(min_length=1)
    dataset_role: Literal[DatasetRole.DEVELOPMENT]
    agent_decision: GovernanceDecision
    human_decision: GovernanceDecision
    target_position_id: str | None = None
    target_position_name: str | None = None
    candidate_snapshot: dict[str, Any] = Field(default_factory=dict)
    error_type: ReviewErrorType
    major_error: bool
    bundle_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    evidence_scope_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    reviewed_at: datetime
    approved_for_memory: Literal[True]
    source_is_synthetic: Literal[False] = False

    @model_validator(mode="after")
    def reviewed_time_has_timezone(self) -> "ReviewedCase":
        if self.reviewed_at.tzinfo is None:
            raise ValueError("reviewed_at必须包含时区")
        return self


class EvolutionDiagnosis(StrictModel):
    diagnosis_id: str = Field(min_length=1)
    pattern: ReviewErrorType
    case_count: int = Field(ge=1)
    frequency: int = Field(ge=1)
    rate: float = Field(ge=0, le=1)
    affected_agent: AgentRole
    suggested_strategy_dimensions: list[str]
    supporting_case_ids: list[str]
    deterministic_statistics: Literal[True] = True


class FalsifierGenome(StrictModel):
    search_top_k: int = Field(default=3, ge=1, le=5)
    max_tool_calls: int = Field(default=5, ge=1, le=5)
    mandatory_boundary_check: bool = False
    reviewed_case_top_k: int = Field(default=0, ge=0, le=3)


class AuditorGenome(StrictModel):
    max_extra_evidence: int = Field(default=2, ge=0, le=5)
    source_risk_trigger: SupportLevel = SupportLevel.MEDIUM


class RouterGenome(StrictModel):
    pro_similarity_lower: float = Field(default=0.72, ge=0.5, le=0.95)
    major_error_family_threshold: float = Field(default=0.20, ge=0.05, le=0.50)


class MemoryGenome(StrictModel):
    top_k: int = Field(default=0, ge=0, le=3)


class GovernanceGenome(StrictModel):
    genome_version: str = Field(min_length=1)
    falsifier: FalsifierGenome = Field(default_factory=FalsifierGenome)
    auditor: AuditorGenome = Field(default_factory=AuditorGenome)
    router: RouterGenome = Field(default_factory=RouterGenome)
    memory: MemoryGenome = Field(default_factory=MemoryGenome)
    immutable_safety_rules_hash: str = Field(pattern=r"^[0-9a-f]{64}$")


class GenomeDiff(StrictModel):
    path: str = Field(min_length=1)
    before: bool | int | float | str
    after: bool | int | float | str


class ChallengerConfig(StrictModel):
    challenger_id: str = Field(min_length=1)
    parent_genome_version: str
    diagnosis_id: str
    genome: GovernanceGenome
    diff: list[GenomeDiff] = Field(min_length=1, max_length=2)
    automatic_promotion_allowed: Literal[False] = False


class ReplayCaseResult(StrictModel):
    case_id: str = Field(min_length=1)
    human_decision: GovernanceDecision
    champion_decision: GovernanceDecision
    challenger_decision: GovernanceDecision
    champion_major_error: bool = False
    challenger_major_error: bool = False
    champion_evidence_violation: bool = False
    challenger_evidence_violation: bool = False
    champion_partial_year_violation: bool = False
    challenger_partial_year_violation: bool = False
    champion_tool_calls: int = Field(default=0, ge=0)
    challenger_tool_calls: int = Field(default=0, ge=0)
    champion_cost_cny: float = Field(default=0, ge=0)
    challenger_cost_cny: float = Field(default=0, ge=0)


class ReplayMetrics(StrictModel):
    sample_count: int = Field(ge=0)
    accuracy: float = Field(ge=0, le=1)
    major_error_rate: float = Field(ge=0, le=1)
    over_created_position_rate: float = Field(ge=0, le=1)
    missed_new_position_rate: float = Field(ge=0, le=1)
    evidence_violation_rate: float = Field(ge=0, le=1)
    partial_year_violation_rate: float = Field(ge=0, le=1)
    average_tool_calls: float = Field(ge=0)
    average_cost_cny: float = Field(ge=0)


class ChampionChallengerDiff(StrictModel):
    sample_count: int = Field(ge=0)
    champion: ReplayMetrics
    challenger: ReplayMetrics
    accuracy_delta: float
    major_error_rate_delta: float
    evidence_safety_passed: bool
    independent_holdout: bool
    synthetic_case_count: Literal[0] = 0


class PromotionRecommendation(str, Enum):
    FLOW_ONLY = "FLOW_ONLY"
    BEHAVIOR_OBSERVATION = "BEHAVIOR_OBSERVATION"
    SMALL_SAMPLE_OBSERVATION = "SMALL_SAMPLE_OBSERVATION"
    KEEP_CHAMPION = "KEEP_CHAMPION"
    PROMOTION_RECOMMENDED = "PROMOTION_RECOMMENDED"


class PromotionProposal(StrictModel):
    proposal_id: str = Field(min_length=1)
    challenger_id: str = Field(min_length=1)
    recommendation: PromotionRecommendation
    sample_count: int = Field(ge=0)
    reasons: list[str]
    promotion_recommended: bool
    automatic_promotion_allowed: Literal[False] = False
    requires_human_approval: Literal[True] = True


class AgentCaseAssessment(StrictModel):
    case_id: str
    agent_role: AgentRole
    correct: bool
    deferred: bool
    evidence_violation: bool


class AgentReliability(StrictModel):
    agent_role: AgentRole
    case_count: int = Field(ge=0)
    accuracy: float = Field(ge=0, le=1)
    defer_rate: float = Field(ge=0, le=1)
    evidence_violation_rate: float = Field(ge=0, le=1)
