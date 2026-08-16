"""Strict contracts for fair, non-evaluation ablation replay."""

from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import Field, model_validator

from ..schemas import DatasetRole, EntailmentStatus, GovernanceDecision, StrictModel


class AblationVariant(str, Enum):
    A = "A"
    B = "B"
    C1 = "C1"
    C2 = "C2"
    D = "D"


class EvidenceSlice(str, Enum):
    INITIAL = "INITIAL"
    FIXED_EXTENDED = "FIXED_EXTENDED"
    AUTONOMOUS_TOOLS = "AUTONOMOUS_TOOLS"
    EVOLVED_POLICY = "EVOLVED_POLICY"


class ResourceCaps(StrictModel):
    max_input_tokens: int = Field(ge=1)
    max_output_tokens: int = Field(ge=1)
    max_cost_cny: float = Field(ge=0)
    max_latency_ms: int = Field(ge=1)


class AblationCaseSpec(StrictModel):
    case_id: str = Field(min_length=1)
    subject_id: str = Field(min_length=1)
    bundle_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    evidence_scope_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    baseline_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    random_seed: int = Field(ge=0)
    human_decision: GovernanceDecision
    initial_evidence_ids: list[str]
    fixed_extended_evidence_ids: list[str]

    @model_validator(mode="after")
    def initial_is_subset_of_extended(self) -> "AblationCaseSpec":
        if not set(self.initial_evidence_ids).issubset(self.fixed_extended_evidence_ids):
            raise ValueError("初始证据必须是固定扩展证据的子集")
        return self


class AblationProtocol(StrictModel):
    protocol_id: str = Field(min_length=1)
    dataset_role: Literal[DatasetRole.DEVELOPMENT, DatasetRole.SYNTHETIC]
    model_id: str = Field(min_length=1)
    prompt_family_version: str = Field(min_length=1)
    workflow_version: str = Field(min_length=1)
    schema_version: str = Field(min_length=1)
    shared_resource_caps: ResourceCaps
    cases: list[AblationCaseSpec] = Field(min_length=1)
    variants: list[AblationVariant] = Field(
        default_factory=lambda: list(AblationVariant)
    )
    offline_replay_only: Literal[True] = True
    api_execution_allowed: Literal[False] = False

    @model_validator(mode="after")
    def validate_protocol_cells(self) -> "AblationProtocol":
        case_ids = [case.case_id for case in self.cases]
        if len(set(case_ids)) != len(case_ids):
            raise ValueError("case_id不得重复")
        if len(set(self.variants)) != len(self.variants):
            raise ValueError("variant不得重复")
        required = set(AblationVariant)
        if set(self.variants) != required:
            raise ValueError("A/B/C1/C2/D五组必须完整")
        return self


class AblationObservation(StrictModel):
    case_id: str = Field(min_length=1)
    variant: AblationVariant
    evidence_slice: EvidenceSlice
    decision: GovernanceDecision
    observed_evidence_ids: list[str]
    claim_statuses: list[EntailmentStatus] = Field(default_factory=list)
    tool_call_count: int = Field(default=0, ge=0)
    input_tokens: int = Field(default=0, ge=0)
    output_tokens: int = Field(default=0, ge=0)
    cost_cny: float = Field(default=0, ge=0)
    latency_ms: int = Field(default=0, ge=0)
    cache_replay: Literal[True] = True
    api_called: Literal[False] = False

    @model_validator(mode="after")
    def slice_matches_variant(self) -> "AblationObservation":
        allowed = {
            AblationVariant.A: {EvidenceSlice.INITIAL},
            AblationVariant.B: {EvidenceSlice.INITIAL},
            AblationVariant.C1: {EvidenceSlice.INITIAL, EvidenceSlice.FIXED_EXTENDED},
            AblationVariant.C2: {EvidenceSlice.AUTONOMOUS_TOOLS},
            AblationVariant.D: {EvidenceSlice.EVOLVED_POLICY},
        }
        if self.evidence_slice not in allowed[self.variant]:
            raise ValueError("variant与evidence_slice不匹配")
        return self


class VariantMetrics(StrictModel):
    variant: AblationVariant
    evidence_slice: EvidenceSlice
    sample_count: int = Field(ge=0)
    accuracy: float = Field(ge=0, le=1)
    over_created_position_rate: float = Field(ge=0, le=1)
    missed_new_position_rate: float = Field(ge=0, le=1)
    supported_claim_rate: float = Field(ge=0, le=1)
    average_tool_calls: float = Field(ge=0)
    average_input_tokens: float = Field(ge=0)
    average_output_tokens: float = Field(ge=0)
    average_cost_cny: float = Field(ge=0)
    average_latency_ms: float = Field(ge=0)
    average_observed_evidence: float = Field(ge=0)


class C1C2Comparison(StrictModel):
    sample_count: int = Field(ge=0)
    accuracy_delta: float
    over_created_position_rate_delta: float
    supported_claim_rate_delta: float
    average_tool_call_delta: float
    average_new_evidence_from_tools: float = Field(ge=0)
    causal_effect_claim_allowed: Literal[False] = False


class AblationReport(StrictModel):
    protocol_id: str
    dataset_role: DatasetRole
    metrics: list[VariantMetrics]
    c1_c2: C1C2Comparison
    complete_cell_count: int = Field(ge=0)
    api_called: Literal[False] = False
    formal_evaluation_claim_allowed: Literal[False] = False
    limitations: list[str]
