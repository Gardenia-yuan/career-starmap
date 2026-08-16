"""Contracts for offline demo packages and non-executing shadow audits."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import Field, model_validator

from ..schemas import DatasetRole, StrictModel, SupportLevel


class DemoMode(str, Enum):
    MOCK = "mock"
    REPLAY = "replay"


class DemoArtifacts(StrictModel):
    evidence_bundles: list[dict[str, Any]] = Field(default_factory=list)
    evidence_scopes: list[dict[str, Any]] = Field(default_factory=list)
    claim_evidence_links: list[dict[str, Any]] = Field(default_factory=list)
    agent_outputs: list[dict[str, Any]] = Field(default_factory=list)
    conflicts: list[dict[str, Any]] = Field(default_factory=list)
    governance_decisions: list[dict[str, Any]] = Field(default_factory=list)
    human_review_queue: list[dict[str, Any]] = Field(default_factory=list)
    candidate_versions: list[dict[str, Any]] = Field(default_factory=list)
    agent_trajectories: list[dict[str, Any]] = Field(default_factory=list)
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    errors: list[dict[str, Any]] = Field(default_factory=list)
    evolution_diagnosis: dict[str, Any] = Field(default_factory=dict)
    governance_genome: dict[str, Any] = Field(default_factory=dict)
    challenger_config: dict[str, Any] = Field(default_factory=dict)
    champion_challenger_diff: dict[str, Any] = Field(default_factory=dict)
    promotion_proposal: dict[str, Any] = Field(default_factory=dict)
    ablation_report: dict[str, Any] = Field(default_factory=dict)


class DemoRunManifest(StrictModel):
    workflow_version: str = Field(min_length=1)
    schema_version: str = Field(min_length=1)
    mode: DemoMode
    dataset_role: Literal[DatasetRole.DEVELOPMENT, DatasetRole.SYNTHETIC]
    bundle_hashes: list[str]
    evidence_scope_hashes: list[str]
    artifact_sha256: dict[str, str]
    artifact_count: int = Field(ge=0)
    created_at: datetime
    api_called: Literal[False] = False
    shadow_executed: Literal[False] = False
    formal_publication_allowed: Literal[False] = False
    formal_evaluation_claim_allowed: Literal[False] = False

    @model_validator(mode="after")
    def created_time_has_timezone(self) -> "DemoRunManifest":
        if self.created_at.tzinfo is None:
            raise ValueError("created_at必须包含时区")
        return self


class ShadowReadinessStatus(str, Enum):
    BLOCKED = "BLOCKED"
    AWAITING_EXPLICIT_APPROVAL = "AWAITING_EXPLICIT_APPROVAL"
    AUTHORIZED_READY = "AUTHORIZED_READY"


class ShadowReadinessReport(StrictModel):
    status: ShadowReadinessStatus
    dataset_role: DatasetRole
    candidate_count: int = Field(ge=0)
    support_levels: list[SupportLevel]
    estimated_cost_cny: float = Field(ge=0)
    hard_budget_cny: float = Field(ge=0)
    model_configs_loadable: bool
    api_key_available: bool
    technical_ready: bool
    explicit_approval: bool
    execution_authorized: bool
    blockers: list[str]
    api_called: Literal[False] = False

