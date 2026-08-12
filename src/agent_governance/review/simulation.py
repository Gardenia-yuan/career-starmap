"""Convert a simulated final-review workbook into validation-only review materials."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

from ..evolution.schemas import ReviewedCase
from ..schemas import (
    BranchStatus,
    ConflictReport,
    DatasetRole,
    EvidenceAuditReport,
    GovernanceCandidateDecision,
    GovernanceDecision,
    HumanCorrection,
    HumanReviewItem,
    ReviewAction,
    ReviewErrorType,
    ReviewStatus,
)
from .store import MemoryReviewMaterial


DECISIONS = {value.value: value for value in GovernanceDecision}
ERRORS = {value.value: value for value in ReviewErrorType}


def _text(value: Any) -> str:
    return str(value or "").strip()


def _excel_datetime(value: Any) -> datetime:
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        return datetime(1899, 12, 30, tzinfo=timezone.utc) + timedelta(days=float(value))
    except (TypeError, ValueError):
        return datetime.now(timezone.utc)


def build_simulated_review_materials(
    rows: Sequence[Mapping[str, Any]],
    workflow_version: str = "agent_governance_stage_f_v1",
) -> tuple[MemoryReviewMaterial, ...]:
    materials: list[MemoryReviewMaterial] = []
    for row in rows:
        candidate_id = _text(row.get("candidate_id"))
        if not candidate_id:
            raise ValueError("SIMULATED_REVIEW_MISSING_CANDIDATE_ID")
        agent_value = _text(row.get("Agent当前判断"))
        agent_decision = (
            GovernanceDecision.DEFER
            if agent_value in {"", "PENDING_AGENT_RUN"}
            else DECISIONS.get(agent_value, GovernanceDecision.DEFER)
        )
        human_value = DECISIONS.get(_text(row.get("human_decision*")))
        if human_value is None:
            raise ValueError(f"SIMULATED_REVIEW_INVALID_HUMAN_DECISION:{candidate_id}")
        bundle_hash = (candidate_id.encode("utf-8").hex() * 4)[:64]
        scope_hash = ("scope-" + candidate_id).encode("utf-8").hex()[:64].ljust(64, "0")
        target_id = _text(row.get("target_position_id")) or None
        target_name = _text(row.get("target_position_name")) or None
        if agent_decision in {
            GovernanceDecision.EXISTING_POSITION,
            GovernanceDecision.DIRECTION_OR_VARIANT,
        }:
            decision_target_id, decision_target_name = target_id, target_name
        else:
            decision_target_id, decision_target_name = None, None
        decision = GovernanceCandidateDecision(
            subject_id=candidate_id,
            decision=agent_decision,
            target_position_id=decision_target_id,
            target_position_name=decision_target_name,
            requires_arbitrator=False,
            requires_human_review=True,
            reasons=["SIMULATED_REVIEW_VALIDATION_ONLY"],
            formal_publication_allowed=False,
        )
        item = HumanReviewItem(
            review_id=f"SIM_REVIEW_{int(row.get('case_no') or 0):03d}",
            thread_id=f"SIM_THREAD_{candidate_id}",
            subject_id=candidate_id,
            dataset_role=DatasetRole.DEVELOPMENT,
            bundle_hash=bundle_hash,
            evidence_scope_hash=scope_hash,
            workflow_version=workflow_version,
            candidate_snapshot={
                "candidate_id": candidate_id,
                "tentative_name": _text(row.get("候选名称")),
                "required_skills": [v for v in _text(row.get("required_skills")).split("、") if v],
                "core_responsibilities": [],
            },
            decision=decision,
            conflict=ConflictReport(
                subject_id=candidate_id,
                conflict_types=[],
                requires_arbitrator=False,
                requires_human_review=True,
            ),
            audit_report=EvidenceAuditReport(
                subject_id=candidate_id,
                branch_status=BranchStatus.COMPLETED,
                links=[],
            ),
            agent_trajectories=[],
            status=ReviewStatus.PENDING,
            created_at=_excel_datetime(row.get("reviewed_at*")),
            formal_publication_allowed=False,
        )
        action = ReviewAction.EDIT if (
            human_value is not agent_decision
            or _text(row.get("target_position_id"))
            or _text(row.get("target_position_name"))
        ) else ReviewAction.APPROVE
        error_type = ERRORS.get(_text(row.get("error_type*")), ReviewErrorType.NO_ERROR)
        correction = HumanCorrection(
            correction_id=f"SIM_CORR_{int(row.get('case_no') or 0):03d}",
            review_id=item.review_id,
            action=action,
            corrected_decision=human_value if action is ReviewAction.EDIT else None,
            target_position_id=_text(row.get("target_position_id")) or None if action is ReviewAction.EDIT else None,
            target_position_name=_text(row.get("target_position_name")) or None if action is ReviewAction.EDIT else None,
            field_edits={},
            rationale=_text(row.get("rationale*")) or "模拟终审流程验证",
            reviewer_id=_text(row.get("reviewer_id*")) or "SIMULATED_REVIEWER",
            reviewed_at=_excel_datetime(row.get("reviewed_at*")),
            error_type=error_type,
            major_error=_text(row.get("major_error*")).upper() == "TRUE",
            approved_for_memory=_text(row.get("approved_for_memory*")).upper() == "TRUE",
        )
        materials.append(MemoryReviewMaterial(item=item, correction=correction))
    return tuple(materials)
