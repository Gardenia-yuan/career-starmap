import pytest

from src.agent_governance.schemas import EvidenceRecord, EvidenceType


def test_evidence_record_requires_exactly_one_subject() -> None:
    with pytest.raises(ValueError, match="必须且只能设置"):
        EvidenceRecord(
            evidence_id="ev_a",
            candidate_id="candidate_a",
            change_id="change_a",
            jd_id="jd_a",
            evidence_type=EvidenceType.SKILL,
            evidence_text="Python",
            duplicate_cluster_id="cluster_a",
        )
