"""Deterministic C1 audit application, conflict detection, and opinion merge."""

from __future__ import annotations

from collections import Counter
from typing import Sequence

from .schemas import (
    ArbitrationOpinion,
    BranchStatus,
    ClaimEvidenceLink,
    ClaimSemanticAudit,
    ConflictReport,
    ConflictType,
    DeterministicStatus,
    EntailmentStatus,
    EvidenceAuditReport,
    GovernanceCandidateDecision,
    GovernanceDecision,
    StanceOpinion,
)


def apply_semantic_audit(
    subject_id: str,
    validated_links: Sequence[ClaimEvidenceLink],
    semantic_rows: Sequence[ClaimSemanticAudit],
) -> EvidenceAuditReport:
    counts = Counter(row.claim_id for row in semantic_rows)
    duplicate = sorted(claim_id for claim_id, count in counts.items() if count > 1)
    if duplicate:
        raise ValueError(f"DUPLICATE_SEMANTIC_AUDIT:{','.join(duplicate)}")
    link_ids = {link.claim_id for link in validated_links}
    unknown = sorted(row.claim_id for row in semantic_rows if row.claim_id not in link_ids)
    if unknown:
        raise ValueError(f"UNKNOWN_AUDIT_CLAIM:{','.join(unknown)}")
    semantic_by_id = {row.claim_id: row for row in semantic_rows}
    output: list[ClaimEvidenceLink] = []
    limitations: list[str] = []
    for link in validated_links:
        row = semantic_by_id.get(link.claim_id)
        if link.deterministic_status is DeterministicStatus.INVALID:
            output.append(link.model_copy(update={
                "entailment_status": EntailmentStatus.UNSUPPORTED,
                "limitations": list(dict.fromkeys([
                    *link.limitations,
                    "DETERMINISTIC_VALIDATION_FAILED",
                ])),
            }))
            continue
        if row is None:
            output.append(link.model_copy(update={
                "limitations": list(dict.fromkeys([
                    *link.limitations,
                    "SEMANTIC_AUDIT_MISSING",
                ])),
            }))
            limitations.append(f"SEMANTIC_AUDIT_MISSING:{link.claim_id}")
            continue
        output.append(link.model_copy(update={
            "entailment_status": row.entailment_status,
            "limitations": list(dict.fromkeys([
                *[value for value in link.limitations if value != "SEMANTIC_AUDIT_PENDING"],
                *row.limitations,
            ])),
        }))
    return EvidenceAuditReport(
        subject_id=subject_id,
        branch_status=BranchStatus.COMPLETED,
        links=output,
        limitations=limitations,
    )


def detect_conflicts(
    novelty: StanceOpinion,
    falsifier: StanceOpinion,
    audit: EvidenceAuditReport,
    coordination_errors: Sequence[str] = (),
) -> ConflictReport:
    conflict_types: list[ConflictType] = []
    reasons = list(coordination_errors)
    if (
        novelty.branch_status is BranchStatus.FAILED
        or falsifier.branch_status is BranchStatus.FAILED
    ):
        conflict_types.append(ConflictType.BRANCH_FAILURE)
        reasons.append("STANCE_BRANCH_FAILED")
    if audit.branch_status is BranchStatus.FAILED:
        conflict_types.append(ConflictType.AUDIT_INCOMPLETE)
        reasons.append("EVIDENCE_AUDITOR_FAILED")
    if not audit.links:
        conflict_types.append(ConflictType.AUDIT_INCOMPLETE)
        reasons.append("NO_AUDITED_CLAIMS")
    invalid_or_unsupported = [
        link.claim_id
        for link in audit.links
        if link.deterministic_status is DeterministicStatus.INVALID
        or link.entailment_status is EntailmentStatus.UNSUPPORTED
    ]
    if invalid_or_unsupported:
        conflict_types.append(ConflictType.EVIDENCE_VIOLATION)
        reasons.append("UNSUPPORTED_OR_INVALID_CLAIMS:" + ",".join(invalid_or_unsupported))
    incomplete = [
        link.claim_id
        for link in audit.links
        if link.entailment_status in {EntailmentStatus.NOT_AUDITED, EntailmentStatus.PARTIAL}
    ]
    if incomplete:
        conflict_types.append(ConflictType.AUDIT_INCOMPLETE)
        reasons.append("INCOMPLETE_CLAIMS:" + ",".join(incomplete))
    stance_disagreement = (
        novelty.decision is GovernanceDecision.NEW_POSITION_CANDIDATE
        and falsifier.decision
        in {
            GovernanceDecision.EXISTING_POSITION,
            GovernanceDecision.DIRECTION_OR_VARIANT,
            GovernanceDecision.TITLE_INFLATION,
        }
    )
    if stance_disagreement:
        conflict_types.append(ConflictType.STANCE_DISAGREEMENT)
        reasons.append("NOVELTY_AND_FALSIFIER_DISAGREE")
    conflict_types = list(dict.fromkeys(conflict_types))
    safety_conflict = any(
        item in conflict_types
        for item in {
            ConflictType.BRANCH_FAILURE,
            ConflictType.EVIDENCE_VIOLATION,
            ConflictType.AUDIT_INCOMPLETE,
        }
    )
    return ConflictReport(
        subject_id=novelty.subject_id,
        conflict_types=conflict_types,
        requires_arbitrator=(ConflictType.STANCE_DISAGREEMENT in conflict_types and not safety_conflict),
        requires_human_review=True,
        reasons=list(dict.fromkeys(reasons)),
    )


def merge_stance_opinions(
    novelty: StanceOpinion,
    falsifier: StanceOpinion,
    conflict: ConflictReport,
    audit: EvidenceAuditReport | None = None,
    arbitration: ArbitrationOpinion | None = None,
) -> GovernanceCandidateDecision:
    safety_conflicts = {
        ConflictType.BRANCH_FAILURE,
        ConflictType.EVIDENCE_VIOLATION,
        ConflictType.AUDIT_INCOMPLETE,
    }
    if any(item in safety_conflicts for item in conflict.conflict_types):
        decision = GovernanceDecision.DEFER
        target_id = target_name = None
    elif ConflictType.STANCE_DISAGREEMENT in conflict.conflict_types:
        audited_by_id = {row.claim_id: row for row in (audit.links if audit else [])}
        relied_claims_valid = bool(arbitration and arbitration.relied_claim_ids) and all(
            claim_id in audited_by_id
            and audited_by_id[claim_id].deterministic_status is DeterministicStatus.VALID
            and audited_by_id[claim_id].entailment_status is EntailmentStatus.SUPPORTED
            for claim_id in arbitration.relied_claim_ids
        )
        if (
            arbitration is not None
            and arbitration.subject_id == novelty.subject_id
            and arbitration.branch_status is BranchStatus.COMPLETED
            and arbitration.decision is not GovernanceDecision.DEFER
            and relied_claims_valid
        ):
            decision = arbitration.decision
            target_id = arbitration.target_position_id
            target_name = arbitration.target_position_name
        else:
            decision = GovernanceDecision.DEFER
            target_id = target_name = None
    elif (
        novelty.decision is GovernanceDecision.NEW_POSITION_CANDIDATE
        and falsifier.decision is GovernanceDecision.DEFER
    ):
        decision = GovernanceDecision.NEW_POSITION_CANDIDATE
        target_id = target_name = None
    elif (
        novelty.decision is GovernanceDecision.DEFER
        and falsifier.decision
        in {
            GovernanceDecision.EXISTING_POSITION,
            GovernanceDecision.DIRECTION_OR_VARIANT,
            GovernanceDecision.TITLE_INFLATION,
        }
    ):
        decision = falsifier.decision
        target_id = falsifier.target_position_id
        target_name = falsifier.target_position_name
    else:
        decision = GovernanceDecision.DEFER
        target_id = target_name = None
    return GovernanceCandidateDecision(
        subject_id=novelty.subject_id,
        decision=decision,
        target_position_id=target_id,
        target_position_name=target_name,
        requires_arbitrator=(
            conflict.requires_arbitrator
            and not (
                arbitration is not None
                and arbitration.branch_status is BranchStatus.COMPLETED
                and decision is not GovernanceDecision.DEFER
            )
        ),
        requires_human_review=True,
        reasons=list(dict.fromkeys([
            *conflict.reasons,
            f"NOVELTY_DECISION:{novelty.decision.value}",
            f"FALSIFIER_DECISION:{falsifier.decision.value}",
            *(
                [f"ARBITRATOR_DECISION:{arbitration.decision.value}"]
                if arbitration is not None
                else ["ARBITRATOR_NOT_RUN"] if conflict.requires_arbitrator else []
            ),
        ])),
        formal_publication_allowed=False,
    )
