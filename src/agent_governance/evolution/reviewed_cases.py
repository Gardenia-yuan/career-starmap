"""Convert only human-approved development reviews into Stage-E memory cases."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from ..evidence.bundle_builder import canonical_hash
from ..review.store import MemoryReviewMaterial
from ..schemas import DatasetRole, ReviewAction
from .schemas import ReviewedCase


@dataclass(frozen=True)
class ReviewedCaseBuildResult:
    cases: tuple[ReviewedCase, ...]
    exclusions: tuple[str, ...]


def build_reviewed_cases(
    materials: Sequence[MemoryReviewMaterial],
    *,
    human_second_review_confirmed: bool = False,
) -> ReviewedCaseBuildResult:
    cases: list[ReviewedCase] = []
    exclusions: list[str] = []
    for material in materials:
        item = material.item
        correction = material.correction
        if (
            correction.reviewer_id.upper().startswith(("SIMULATED_", "MOCK_", "SYNTHETIC_"))
            and not human_second_review_confirmed
        ):
            exclusions.append(f"{item.review_id}:SIMULATED_REVIEWER_NOT_MEMORY_ELIGIBLE")
            continue
        if item.dataset_role is not DatasetRole.DEVELOPMENT:
            exclusions.append(f"{item.review_id}:DATASET_ROLE_NOT_DEVELOPMENT")
            continue
        if correction.action not in {ReviewAction.APPROVE, ReviewAction.EDIT}:
            exclusions.append(f"{item.review_id}:NON_FINAL_MEMORY_ACTION")
            continue
        if not correction.approved_for_memory or correction.error_type is None:
            exclusions.append(f"{item.review_id}:MEMORY_APPROVAL_OR_ERROR_TYPE_MISSING")
            continue
        human_decision = correction.corrected_decision or item.decision.decision
        target_id = (
            correction.target_position_id
            if correction.action is ReviewAction.EDIT
            else item.decision.target_position_id
        )
        target_name = (
            correction.target_position_name
            if correction.action is ReviewAction.EDIT
            else item.decision.target_position_name
        )
        case_payload = {
            "review_id": item.review_id,
            "subject_id": item.subject_id,
            "agent_decision": item.decision.decision.value,
            "human_decision": human_decision.value,
            "error_type": correction.error_type.value,
            "bundle_hash": item.bundle_hash,
            "evidence_scope_hash": item.evidence_scope_hash,
            "reviewed_at": correction.reviewed_at.isoformat(),
        }
        cases.append(ReviewedCase(
            case_id="CASE_" + canonical_hash(case_payload)[:24].upper(),
            review_id=item.review_id,
            subject_id=item.subject_id,
            dataset_role=DatasetRole.DEVELOPMENT,
            agent_decision=item.decision.decision,
            human_decision=human_decision,
            target_position_id=target_id,
            target_position_name=target_name,
            candidate_snapshot=item.candidate_snapshot,
            error_type=correction.error_type,
            major_error=correction.major_error,
            bundle_hash=item.bundle_hash,
            evidence_scope_hash=item.evidence_scope_hash,
            reviewed_at=correction.reviewed_at,
            approved_for_memory=True,
            source_is_synthetic=False,
        ))
    return ReviewedCaseBuildResult(tuple(cases), tuple(exclusions))
