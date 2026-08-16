from __future__ import annotations

import copy

import pytest

from src.agent_governance.evidence.bundle_builder import canonical_hash
from src.agent_governance.evidence.claim_evidence_validator import validate_claim
from src.agent_governance.schemas import (
    ClaimInput,
    CopyRisk,
    EvidenceRecord,
    EvidenceType,
    GovernanceBundle,
    SourceSupportVector,
    SupportLevel,
    TaskType,
    TimeWindow,
)


def _evidence(*, evidence_id: str = "E1", subject_id: str = "CAND_A", kind: EvidenceType = EvidenceType.RESPONSIBILITY) -> EvidenceRecord:
    return EvidenceRecord(
        evidence_id=evidence_id,
        candidate_id=subject_id,
        jd_id="JD1",
        source_names=["source-a"],
        company_id="COMP_A",
        year=2023,
        evidence_type=kind,
        evidence_text="负责开发算法模型",
        duplicate_cluster_id="DUP1",
    )


def _bundle(*, subject_id: str = "CAND_A", evidence: list[EvidenceRecord] | None = None) -> GovernanceBundle:
    return GovernanceBundle(
        bundle_id=f"GOV_{subject_id}",
        schema_version="v1",
        workflow_version="v1",
        task_type=TaskType.NEW_JOB,
        subject_id=subject_id,
        source_candidate={"candidate_id": subject_id, "score": 0.8123, "rank": 2},
        current_rule_classification="candidate",
        source_support=SourceSupportVector(
            raw_jd_count=1,
            deduplicated_cluster_count=1,
            independent_company_count=1,
            independent_source_count=1,
            earliest_year=2023,
            latest_year=2023,
            time_span_years=0,
            source_concentration=1.0,
            copy_risk=CopyRisk.LOW,
            effective_support_level=SupportLevel.MEDIUM,
        ),
        allowed_evidence=evidence if evidence is not None else [_evidence(subject_id=subject_id)],
        time_window=TimeWindow(start_year=2023, end_year=2023),
        locked_fields=["score", "rank"],
        input_hash="a" * 64,
        config_hash="b" * 64,
        bundle_hash="c" * 64,
        formal_publication_allowed=False,
    )


def test_candidate_bundle_rejects_foreign_evidence() -> None:
    with pytest.raises(ValueError, match="证据不属于当前subject"):
        _bundle(evidence=[_evidence(subject_id="CAND_B")])


def test_responsibility_claim_requires_evidence() -> None:
    link = validate_claim(
        ClaimInput(
            claim_id="CLAIM_1",
            subject_id="CAND_A",
            field="core_responsibility",
            claim_text="负责开发算法模型",
            evidence_ids=[],
        ),
        _bundle(),
    )
    assert link.deterministic_status.value == "INVALID"
    assert "EVIDENCE_REQUIRED" in link.validation_errors


def test_skill_evidence_cannot_support_responsibility_claim() -> None:
    link = validate_claim(
        ClaimInput(
            claim_id="CLAIM_1",
            subject_id="CAND_A",
            field="core_responsibility",
            claim_text="负责开发算法模型",
            evidence_ids=["E_SKILL"],
        ),
        _bundle(evidence=[_evidence(evidence_id="E_SKILL", kind=EvidenceType.SKILL)]),
    )
    assert link.deterministic_status.value == "INVALID"
    assert "EVIDENCE_TYPE_MISMATCH:E_SKILL:SKILL" in link.validation_errors


def test_governance_bundle_forbids_formal_publication() -> None:
    payload = _bundle().model_dump()
    payload["formal_publication_allowed"] = True
    with pytest.raises(ValueError):
        GovernanceBundle.model_validate(payload)


def test_bundle_assembly_preserves_locked_candidate_fields() -> None:
    candidate = {"candidate_id": "CAND_A", "score": 0.8123, "rank": 2}
    before = copy.deepcopy(candidate)
    bundle = _bundle()
    assert candidate == before
    assert bundle.source_candidate["score"] == 0.8123
    assert bundle.source_candidate["rank"] == 2


def test_canonical_hash_is_stable_across_mapping_order() -> None:
    assert canonical_hash({"candidate": "CAND_A", "score": 0.8}) == canonical_hash(
        {"score": 0.8, "candidate": "CAND_A"}
    )
