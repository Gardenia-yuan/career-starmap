"""Whole-batch budget and lineage checks that run before any model gateway."""

from __future__ import annotations

from enum import Enum
from typing import Any, Mapping, Sequence

from pydantic import Field

from .evidence.scope_builder import build_evidence_scope, evidence_scope_hash
from .schemas import DatasetRole, EvidenceScope, GovernanceBundle, StrictModel


class GovernanceRunMode(str, Enum):
    PLAN = "plan"
    MOCK = "mock"
    SHADOW = "shadow"
    REPLAY = "replay"


class BudgetPolicy(StrictModel):
    max_candidates: int = Field(default=3, ge=1, le=100)
    max_model_calls_per_candidate: int = Field(default=6, ge=1, le=20)
    max_total_model_calls: int = Field(default=18, ge=1, le=1000)
    hard_budget_cny: float = Field(default=1.0, ge=0)


class BudgetPreflight(StrictModel):
    mode: GovernanceRunMode
    candidate_count: int = Field(ge=0)
    expected_calls_per_candidate: int = Field(ge=0)
    estimated_total_calls: int = Field(ge=0)
    estimated_cost_cny: float = Field(ge=0)
    hard_budget_cny: float = Field(ge=0)
    explicit_execute: bool
    api_execution_allowed: bool
    passed: bool
    reasons: list[str]


class LineageCheck(StrictModel):
    subject_id: str
    dataset_role: DatasetRole
    evidence_scope_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    passed: bool
    errors: list[str]


class BatchPreflight(StrictModel):
    budget: BudgetPreflight
    lineage: list[LineageCheck]
    passed: bool


def preflight_model_budget(
    mode: GovernanceRunMode,
    candidate_count: int,
    estimated_cost_cny: float,
    explicit_execute: bool,
    policy: BudgetPolicy | None = None,
) -> BudgetPreflight:
    policy = policy or BudgetPolicy()
    calls_per_candidate = policy.max_model_calls_per_candidate if mode is GovernanceRunMode.SHADOW else 0
    total_calls = candidate_count * calls_per_candidate
    reasons: list[str] = []
    if candidate_count > policy.max_candidates:
        reasons.append("CANDIDATE_LIMIT_EXCEEDED")
    if total_calls > policy.max_total_model_calls:
        reasons.append("MODEL_CALL_LIMIT_EXCEEDED")
    if estimated_cost_cny > policy.hard_budget_cny:
        reasons.append("COST_BUDGET_EXCEEDED")
    if mode is not GovernanceRunMode.SHADOW and explicit_execute:
        reasons.append("API_EXECUTION_FORBIDDEN_IN_MODE")
    if mode is GovernanceRunMode.SHADOW and not explicit_execute:
        reasons.append("EXPLICIT_EXECUTE_REQUIRED")
    api_allowed = (
        mode is GovernanceRunMode.SHADOW
        and explicit_execute
        and not reasons
        and candidate_count > 0
    )
    return BudgetPreflight(
        mode=mode,
        candidate_count=candidate_count,
        expected_calls_per_candidate=calls_per_candidate,
        estimated_total_calls=total_calls,
        estimated_cost_cny=estimated_cost_cny,
        hard_budget_cny=policy.hard_budget_cny,
        explicit_execute=explicit_execute,
        api_execution_allowed=api_allowed,
        passed=not reasons,
        reasons=reasons,
    )


def verify_lineage(
    bundle: GovernanceBundle,
    scope: EvidenceScope,
    structured_records: Sequence[Mapping[str, Any]],
    clusters: Sequence[Mapping[str, Any]] = (),
) -> LineageCheck:
    errors: list[str] = []
    if bundle.subject_id != scope.subject_id:
        errors.append("SUBJECT_MISMATCH")
    if bundle.task_type is not scope.task_type:
        errors.append("TASK_TYPE_MISMATCH")
    if bundle.input_hash != scope.upstream_manifest_hash:
        errors.append("UPSTREAM_MANIFEST_HASH_MISMATCH")
    if bundle.formal_publication_allowed:
        errors.append("FORMAL_PUBLICATION_MUST_BE_FALSE")
    rebuilt = build_evidence_scope(
        bundle,
        structured_records,
        clusters=clusters,
        dataset_role=scope.dataset_role,
        max_records_per_call=scope.max_records_per_call,
        max_total_records=scope.max_total_records,
    )
    if rebuilt.authorized_jd_ids != scope.authorized_jd_ids:
        errors.append("AUTHORIZED_JD_SET_MISMATCH")
    if rebuilt.evidence_catalog_hash != scope.evidence_catalog_hash:
        errors.append("EVIDENCE_CATALOG_HASH_MISMATCH")
    return LineageCheck(
        subject_id=bundle.subject_id,
        dataset_role=scope.dataset_role,
        evidence_scope_hash=evidence_scope_hash(scope),
        passed=not errors,
        errors=errors,
    )


def preflight_batch(
    bundles: Sequence[GovernanceBundle],
    scopes: Sequence[EvidenceScope],
    structured_records: Sequence[Mapping[str, Any]],
    clusters: Sequence[Mapping[str, Any]],
    mode: GovernanceRunMode,
    estimated_cost_cny: float = 0.0,
    explicit_execute: bool = False,
    policy: BudgetPolicy | None = None,
) -> BatchPreflight:
    by_subject = {scope.subject_id: scope for scope in scopes}
    lineage = [
        verify_lineage(bundle, by_subject[bundle.subject_id], structured_records, clusters)
        if bundle.subject_id in by_subject
        else LineageCheck(
            subject_id=bundle.subject_id,
            dataset_role=DatasetRole.SYNTHETIC,
            evidence_scope_hash="0" * 64,
            passed=False,
            errors=["MISSING_EVIDENCE_SCOPE"],
        )
        for bundle in bundles
    ]
    budget = preflight_model_budget(
        mode,
        candidate_count=len(bundles),
        estimated_cost_cny=estimated_cost_cny,
        explicit_execute=explicit_execute,
        policy=policy,
    )
    return BatchPreflight(
        budget=budget,
        lineage=lineage,
        passed=budget.passed and all(item.passed for item in lineage),
    )
