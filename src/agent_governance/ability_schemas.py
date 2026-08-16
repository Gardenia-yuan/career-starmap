"""Strict contracts for the offline ability-evolution governance graph."""

from __future__ import annotations

from enum import Enum
from typing import Literal

from pydantic import Field, model_validator

from .schemas import BranchStatus, ClaimEvidenceLink, ClaimInput, StrictModel


class AbilityInterpretationType(str, Enum):
    EMERGING = "EMERGING"
    STRENGTHENING = "STRENGTHENING"
    STABLE_CORE = "STABLE_CORE"
    DELETION_CANDIDATE = "DELETION_CANDIDATE"
    REPLACEMENT_CANDIDATE = "REPLACEMENT_CANDIDATE"
    DEFER = "DEFER"


class AbilityGovernanceAction(str, Enum):
    OBSERVE_ONLY = "OBSERVE_ONLY"
    HUMAN_REVIEW_UPDATE = "HUMAN_REVIEW_UPDATE"
    DEFER = "DEFER"


class AbilityInterpretation(StrictModel):
    interpretation_id: str = Field(min_length=1)
    subject_id: str = Field(min_length=1)
    branch_status: BranchStatus
    interpretation: AbilityInterpretationType
    claims: list[ClaimInput] = Field(default_factory=list, max_length=20)
    rationale: str = Field(min_length=1)
    limitations: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_interpretation(self) -> "AbilityInterpretation":
        if self.branch_status is BranchStatus.FAILED:
            if self.interpretation is not AbilityInterpretationType.DEFER or self.claims:
                raise ValueError("失败的能力解释分支必须DEFER且不得产生主张")
        if any(claim.subject_id != self.subject_id for claim in self.claims):
            raise ValueError("能力解释主张必须属于同一subject")
        ids = [claim.claim_id for claim in self.claims]
        if len(set(ids)) != len(ids):
            raise ValueError("能力解释中的claim_id不得重复")
        return self


class TemporalEvidenceAudit(StrictModel):
    subject_id: str = Field(min_length=1)
    branch_status: BranchStatus
    links: list[ClaimEvidenceLink] = Field(default_factory=list, max_length=20)
    partial_year: bool
    deletion_allowed: bool
    limitations: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_temporal_guardrail(self) -> "TemporalEvidenceAudit":
        if self.partial_year and self.deletion_allowed:
            raise ValueError("部分年度不得允许删除")
        if any(link.subject_id != self.subject_id for link in self.links):
            raise ValueError("时间证据审计链接必须属于同一subject")
        return self


class AbilityGovernanceCandidate(StrictModel):
    subject_id: str = Field(min_length=1)
    interpretation: AbilityInterpretationType
    action: AbilityGovernanceAction
    requires_human_review: Literal[True] = True
    reasons: list[str] = Field(default_factory=list)
    formal_publication_allowed: Literal[False] = False

