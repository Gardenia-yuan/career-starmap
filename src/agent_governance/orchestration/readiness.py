"""Read-only shadow readiness audit; never constructs or calls a model client."""

from __future__ import annotations

from pathlib import Path
from typing import Sequence

from src.common.deepseek_client import DeepSeekConfig

from ..schemas import DatasetRole, SupportLevel
from .schemas import ShadowReadinessReport, ShadowReadinessStatus


def audit_shadow_readiness(
    *,
    dataset_role: DatasetRole,
    candidate_count: int,
    support_levels: Sequence[SupportLevel],
    lineage_passed: bool,
    upstream_manifest_validated: bool,
    output_isolated: bool,
    model_config_paths: Sequence[Path],
    api_key_available: bool,
    estimated_cost_cny: float,
    hard_budget_cny: float,
    explicit_approval: bool = False,
) -> ShadowReadinessReport:
    blockers: list[str] = []
    if dataset_role is DatasetRole.SYNTHETIC:
        blockers.append("SYNTHETIC_CANNOT_RUN_SHADOW")
    if candidate_count < 1 or candidate_count > 3:
        blockers.append("SHADOW_CANDIDATE_COUNT_MUST_BE_1_TO_3")
    if len(support_levels) != candidate_count:
        blockers.append("SUPPORT_LEVEL_COUNT_MISMATCH")
    if any(level is SupportLevel.LOW for level in support_levels):
        blockers.append("LOW_SUPPORT_CANDIDATE_NOT_ELIGIBLE")
    if not lineage_passed:
        blockers.append("LINEAGE_PREFLIGHT_FAILED")
    if not upstream_manifest_validated:
        blockers.append("UPSTREAM_MANIFEST_NOT_VALIDATED")
    if not output_isolated:
        blockers.append("OUTPUT_DIRECTORY_NOT_ISOLATED")
    configs_loadable = len(model_config_paths) >= 2
    for path in model_config_paths:
        try:
            DeepSeekConfig.load(path)
        except Exception:
            configs_loadable = False
    if not configs_loadable:
        blockers.append("TWO_MODEL_CONFIGS_NOT_LOADABLE")
    if not api_key_available:
        blockers.append("API_KEY_NOT_AVAILABLE")
    if hard_budget_cny <= 0:
        blockers.append("POSITIVE_HARD_BUDGET_REQUIRED")
    if estimated_cost_cny > hard_budget_cny:
        blockers.append("ESTIMATED_COST_EXCEEDS_HARD_BUDGET")
    technical_ready = not blockers
    execution_authorized = technical_ready and explicit_approval
    status = (
        ShadowReadinessStatus.AUTHORIZED_READY
        if execution_authorized
        else ShadowReadinessStatus.AWAITING_EXPLICIT_APPROVAL
        if technical_ready
        else ShadowReadinessStatus.BLOCKED
    )
    return ShadowReadinessReport(
        status=status,
        dataset_role=dataset_role,
        candidate_count=candidate_count,
        support_levels=list(support_levels),
        estimated_cost_cny=estimated_cost_cny,
        hard_budget_cny=hard_budget_cny,
        model_configs_loadable=configs_loadable,
        api_key_available=api_key_available,
        technical_ready=technical_ready,
        explicit_approval=explicit_approval,
        execution_authorized=execution_authorized,
        blockers=blockers,
        api_called=False,
    )

