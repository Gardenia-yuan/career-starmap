"""Deterministic claim-to-evidence validation performed before semantic audit."""

from __future__ import annotations

from collections import OrderedDict

from ..schemas import (
    ClaimEvidenceLink,
    ClaimInput,
    DeterministicStatus,
    EntailmentStatus,
    EvidenceType,
    GovernanceBundle,
)


FIELD_EVIDENCE_TYPES: dict[str, set[EvidenceType]] = {
    "job_name": {EvidenceType.RAW_JD_TITLE, EvidenceType.RAW_JD_TEXT, EvidenceType.RESPONSIBILITY},
    "position_name": {EvidenceType.RAW_JD_TITLE, EvidenceType.RAW_JD_TEXT, EvidenceType.RESPONSIBILITY},
    "core_responsibility": {EvidenceType.RESPONSIBILITY, EvidenceType.RAW_JD_TEXT},
    "core_responsibilities": {EvidenceType.RESPONSIBILITY, EvidenceType.RAW_JD_TEXT},
    "required_skill": {EvidenceType.SKILL, EvidenceType.RAW_JD_TEXT},
    "required_skills": {EvidenceType.SKILL, EvidenceType.RAW_JD_TEXT},
    "bonus_skill": {EvidenceType.SKILL, EvidenceType.RAW_JD_TEXT},
    "bonus_skills": {EvidenceType.SKILL, EvidenceType.RAW_JD_TEXT},
    "scenario": {EvidenceType.SCENARIO, EvidenceType.RAW_JD_TEXT},
    "typical_scenarios": {EvidenceType.SCENARIO, EvidenceType.RAW_JD_TEXT},
    "ability_change": {EvidenceType.SKILL, EvidenceType.RESPONSIBILITY, EvidenceType.RAW_JD_TEXT},
    "update_reason": {EvidenceType.SKILL, EvidenceType.RESPONSIBILITY, EvidenceType.RAW_JD_TEXT},
}


def validate_claim(claim: ClaimInput, bundle: GovernanceBundle) -> ClaimEvidenceLink:
    errors: list[str] = []
    limitations: list[str] = ["SEMANTIC_AUDIT_PENDING"]
    if claim.subject_id != bundle.subject_id:
        errors.append("CLAIM_SUBJECT_MISMATCH")
    allowed_types = FIELD_EVIDENCE_TYPES.get(claim.field)
    if allowed_types is None:
        errors.append("UNKNOWN_CLAIM_FIELD")
        allowed_types = set()
    evidence_by_id = {row.evidence_id: row for row in bundle.allowed_evidence}
    evidence_ids = list(OrderedDict.fromkeys(claim.evidence_ids))
    if not evidence_ids:
        errors.append("EVIDENCE_REQUIRED")
    selected = []
    for evidence_id in evidence_ids:
        evidence = evidence_by_id.get(evidence_id)
        if evidence is None:
            errors.append(f"EVIDENCE_NOT_ALLOWED:{evidence_id}")
            continue
        if evidence.subject_id != claim.subject_id:
            errors.append(f"EVIDENCE_SUBJECT_MISMATCH:{evidence_id}")
        if evidence.evidence_type not in allowed_types:
            errors.append(f"EVIDENCE_TYPE_MISMATCH:{evidence_id}:{evidence.evidence_type.value}")
        if evidence.year is not None:
            if bundle.time_window.start_year is not None and evidence.year < bundle.time_window.start_year:
                errors.append(f"EVIDENCE_BEFORE_WINDOW:{evidence_id}")
            if bundle.time_window.end_year is not None and evidence.year > bundle.time_window.end_year:
                errors.append(f"EVIDENCE_AFTER_WINDOW:{evidence_id}")
        selected.append(evidence)
    companies = {row.company_id for row in selected if row.company_id}
    sources = {source for row in selected for source in row.source_names}
    if not companies:
        limitations.append("SUPPORTING_COMPANY_UNKNOWN")
    if not sources:
        limitations.append("SUPPORTING_SOURCE_UNKNOWN")
    if bundle.time_window.partial_year:
        limitations.append("PARTIAL_YEAR")
    status = DeterministicStatus.INVALID if errors else DeterministicStatus.VALID
    return ClaimEvidenceLink(
        claim_id=claim.claim_id,
        subject_id=claim.subject_id,
        field=claim.field,
        claim_text=claim.claim_text,
        evidence_ids=evidence_ids,
        deterministic_status=status,
        entailment_status=EntailmentStatus.NOT_AUDITED,
        supporting_company_count=len(companies),
        supporting_source_count=len(sources),
        limitations=list(dict.fromkeys(limitations)),
        validation_errors=errors,
    )

