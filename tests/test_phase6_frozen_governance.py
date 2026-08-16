from __future__ import annotations

import copy
import json
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
from src.agent_governance.phase6_frozen_governance import (
    DECISIONS,
    FrozenEvidenceToolLayer,
    apply_governance_rule,
    detect_real_conflict,
    file_sha256,
    validate_agent_output,
    validate_governance_result,
)


def evidence(evidence_id: str, kind: str, jd_id: str, company: str, cluster: str):
    return {
        "evidence_id": evidence_id,
        "evidence_type": kind,
        "jd_id": jd_id,
        "company": company,
        "raw_job_title": "算法工程师",
        "evidence_text": "负责开发算法模型",
        "evidence_span": {"start": 0, "end": 8},
        "duplicate_cluster_id": cluster,
    }


def bundle(stable_id: str, prefix: str):
    rows = [
        evidence(f"{prefix}_R1", "RESPONSIBILITY", f"{prefix}_J1", "企业甲", f"{prefix}_D1"),
        evidence(f"{prefix}_R2", "RESPONSIBILITY", f"{prefix}_J2", "企业乙", f"{prefix}_D2"),
        evidence(f"{prefix}_O1", "BUSINESS_OUTPUT", f"{prefix}_J1", "企业甲", f"{prefix}_D1"),
        evidence(f"{prefix}_S1", "SKILL_CONTEXT", f"{prefix}_J1", "企业甲", f"{prefix}_D1"),
    ]
    return {
        "stable_candidate_id": stable_id,
        "target_year": 2023,
        "tentative_name": "测试能力簇",
        "discovery_snapshot": {"discovery_score": 0.8, "quality_flags": ["SOURCE_CONCENTRATED"], "effective_company_support": 2},
        "candidate_skills": [{"skill_id": "S1", "skill_name": "Python"}],
        "selected_supporting_jds": [
            {"jd_id": f"{prefix}_J1", "company": "企业甲", "raw_job_title": "算法工程师", "duplicate_cluster_id": f"{prefix}_D1", "raw_evidence_view": {"jd_text": "负责开发算法模型"}},
            {"jd_id": f"{prefix}_J2", "company": "企业乙", "raw_job_title": "算法工程师", "duplicate_cluster_id": f"{prefix}_D2", "raw_evidence_view": {"jd_text": "负责开发算法模型"}},
        ],
        "responsibilities": [
            {"jd_id": f"{prefix}_J1", "normalized_name": "算法研发", "evidence_ids": [f"{prefix}_R1"]},
            {"jd_id": f"{prefix}_J2", "normalized_name": "算法研发", "evidence_ids": [f"{prefix}_R2"]},
        ],
        "business_outputs": [{"jd_id": f"{prefix}_J1", "output_name": "算法模型", "evidence_ids": [f"{prefix}_O1"]}],
        "scenarios": [],
        "skill_contexts": [{"jd_id": f"{prefix}_J1", "skill_name": "Python", "evidence_ids": [f"{prefix}_S1"]}],
        "cross_jd_patterns": {
            "repeated_responsibilities": [{"pattern_name": "算法研发", "evidence_ids": [f"{prefix}_R1", f"{prefix}_R2"]}],
            "repeated_outputs": [],
            "repeated_scenarios": [],
        },
        "evidence_quality": {"independent_jd_count": 2, "company_count": 2, "source_distribution": {"来源一": 2}, "duplicate_risk": []},
        "evidence": rows,
    }


@pytest.fixture
def tools():
    bundles = {"CAND_A": bundle("CAND_A", "A"), "CAND_B": bundle("CAND_B", "B")}
    candidates = {
        key: {"stable_candidate_id": key, "baseline_candidates": [{"job_id": "POS_1", "job_name": "算法工程师"}], "aliases": ["算法工程师"]}
        for key in bundles
    }
    roles = [{
        "year": 2022, "standard_job_id": "POS_1", "standard_job_name": "算法工程师",
        "support_jd_count": 50, "skill_ids": ["S1"], "skill_names": ["Python"],
        "responsibility_ids": [], "responsibility_names": [],
    }]
    return FrozenEvidenceToolLayer(bundles, candidates, roles)


def test_agent_cannot_access_non_candidate_evidence(tools):
    with pytest.raises(PermissionError, match="CROSS_CANDIDATE"):
        tools.get_evidence("CAND_A", ["B_R1"])


def test_same_evidence_id_is_allowed_when_frozen_in_both_candidates(tools):
    shared = evidence("SHARED_R", "RESPONSIBILITY", "SHARED_J", "企业丙", "SHARED_D")
    for stable_id in ("CAND_A", "CAND_B"):
        tools._bundles[stable_id]["evidence"].append(copy.deepcopy(shared))
        tools._evidence_owner["SHARED_R"].add(stable_id)
    assert tools.get_evidence("CAND_A", ["SHARED_R"])[0]["evidence_id"] == "SHARED_R"
    assert tools.get_evidence("CAND_B", ["SHARED_R"])[0]["evidence_id"] == "SHARED_R"


def test_agent_cannot_search_full_jd_corpus(tools):
    with pytest.raises(PermissionError, match="TOOL_NOT_ALLOWED|FORBIDDEN"):
        tools.call("NoveltyAdvocate", "search_full_jd_corpus", "CAND_A", {})


def test_agent_cannot_modify_candidate(tools):
    first = tools.get_candidate_bundle("CAND_A")
    first["candidate_skills"].clear()
    assert tools.get_candidate_bundle("CAND_A")["candidate_skills"]


def test_agent_cannot_modify_discovery_score(tools):
    first = tools.get_candidate_bundle("CAND_A")
    first["discovery_snapshot"]["discovery_score"] = 1.0
    assert tools.get_candidate_bundle("CAND_A")["discovery_snapshot"]["discovery_score"] == 0.8


def stance(agent: str):
    return {
        "agent": agent,
        "stable_candidate_id": "CAND_A",
        **{
            dimension: {"level": "MEDIUM", "claim": "有证据", "evidence_ids": ["A_R1"], "reason": "证据"}
            for dimension in (
                "existing_role_coverage", "duty_closure_difference",
                "output_difference", "cross_company_boundary_repeat",
            )
        },
        "claims": [{"evidence_ids": ["A_R1"]}],
        "governance_decision": None,
    }


def test_advocate_requires_evidence_ids():
    output = stance("NoveltyAdvocate")
    output["duty_closure_difference"]["evidence_ids"] = []
    with pytest.raises(ValueError, match="INVALID_AGENT_DIMENSION"):
        validate_agent_output(output, "NoveltyAdvocate", "CAND_A")


def test_falsifier_requires_existing_role_evidence():
    output = stance("ExistingPositionFalsifier")
    output["strongest_existing_role_alternative"] = {"standard_job_id": "POS_1", "evidence_ids": ["A_R1"]}
    with pytest.raises(ValueError, match="FALSIFIER_REQUIRES"):
        validate_agent_output(output, "ExistingPositionFalsifier", "CAND_A")


def test_skill_evidence_not_accepted_as_duty_claim(tools):
    result = tools.check_claim_support("CAND_A", "负责算法开发", ["A_S1"], "RESPONSIBILITY")
    assert result["audit_status"] == "UNSUPPORTED"


def test_output_claim_requires_output_evidence(tools):
    result = tools.check_claim_support("CAND_A", "交付模型", ["A_R1"], "OUTPUT")
    assert result["audit_status"] == "UNSUPPORTED"


def test_cross_company_claim_counts_independent_companies(tools):
    result = tools.check_claim_support("CAND_A", "两家企业重复", ["A_R1", "A_R2"], "CROSS_COMPANY")
    assert result["audit_status"] == "SUPPORTED"
    assert result["company_count"] == result["independent_jd_count"] == 2


def test_source_concentrated_not_equal_single_company(tools):
    result = tools.check_claim_support("CAND_A", "两家企业重复", ["A_R1", "A_R2"], "CROSS_COMPANY")
    assert result["source_concentrated"] is True
    assert result["single_company_support"] is False


def test_auditor_rejects_invalid_evidence_id(tools):
    result = tools.check_claim_support("CAND_A", "职责", ["NOT_PRESENT"], "RESPONSIBILITY")
    assert result["audit_status"] == "UNSUPPORTED"


def test_auditor_detects_duplicate_evidence(tools):
    result = tools.check_claim_support("CAND_A", "跨企业", ["A_R1", "A_R1"], "CROSS_COMPANY")
    assert result["copy_risk"] is True
    assert result["audit_status"] in {"CONFLICT", "UNSUPPORTED"}


def test_multiple_spans_from_same_jd_are_not_duplicate_reposts(tools):
    candidate = tools._bundles["CAND_A"]
    candidate["evidence"].append(evidence("A_R3", "RESPONSIBILITY", "A_J1", "企业甲", "A_D1"))
    tools._evidence_owner["A_R3"].add("CAND_A")
    result = tools.check_claim_support("CAND_A", "两家企业重复", ["A_R1", "A_R3", "A_R2"], "CROSS_COMPANY")
    assert result["copy_risk"] is False
    assert result["audit_status"] == "SUPPORTED"


def valid_result():
    return {
        "governance": {
            "decision": "DEFER", "majority_vote_used": False,
            "review_status": "PENDING_HUMAN_REVIEW", "formal_dictionary_write": False,
            "registry_write": False, "evidence_ids": ["A_R1"],
        }
    }


def test_governance_not_majority_vote():
    result = valid_result()
    result["governance"]["majority_vote_used"] = True
    with pytest.raises(ValueError, match="MAJORITY"):
        validate_governance_result(result)


def test_single_company_cannot_propose_new_position():
    dims = {
        "existing_role_coverage": {"level": "LOW"},
        "duty_closure_difference": {"level": "HIGH"},
        "output_difference": {"level": "HIGH"},
        "cross_company_boundary_repeat": {"level": "HIGH"},
    }
    rules = {"schema_version": "v", "thresholds": {"stable_bundle_min_responsibility_patterns": 2}}
    governance = apply_governance_rule(
        "CAND_A", dims, {"claims": [{"audit_status": "SUPPORTED", "verified_evidence_ids": ["A_R1"]}]},
        {"company_count": 1, "responsibility_patterns": [{}, {}], "quality_flags": []},
        {}, rules, False,
    )
    assert governance["decision"] != "PROPOSE_NEW_POSITION"


def test_arbitrator_only_on_real_conflict():
    advocate = {"claims": [{"claim_id": "A", "dimension": "duty_closure_difference", "level": "HIGH"}]}
    falsifier = {"claims": [{"claim_id": "F", "dimension": "existing_role_coverage", "level": "HIGH"}]}
    config = {"arbitration": {"conflict_pairs": [["duty_closure_difference:HIGH", "existing_role_coverage:HIGH"]]}}
    audit = {"claims": [{"claim_id": "A", "audit_status": "SUPPORTED"}, {"claim_id": "F", "audit_status": "SUPPORTED"}]}
    assert detect_real_conflict(advocate, falsifier, audit, config)[0] is True
    audit["claims"][1]["audit_status"] = "PARTIAL"
    assert detect_real_conflict(advocate, falsifier, audit, config)[0] is False


def test_governance_decision_enum():
    for decision in DECISIONS:
        result = valid_result()
        result["governance"]["decision"] = decision
        validate_governance_result(result)
    result = valid_result()
    result["governance"]["decision"] = "UNKNOWN_DECISION"
    with pytest.raises(ValueError, match="INVALID_GOVERNANCE"):
        validate_governance_result(result)


def test_phase6_no_formal_dictionary_write():
    result = valid_result()
    result["governance"]["formal_dictionary_write"] = True
    with pytest.raises(ValueError, match="FORMAL_WRITE"):
        validate_governance_result(result)


def test_phase6_no_registry_write():
    result = valid_result()
    result["governance"]["registry_write"] = True
    with pytest.raises(ValueError, match="FORMAL_WRITE"):
        validate_governance_result(result)


def test_phase6_preserves_phase0_to5_hashes(tmp_path: Path):
    frozen = tmp_path / "frozen.json"
    frozen.write_text(json.dumps(bundle("CAND_A", "A"), ensure_ascii=False), encoding="utf-8")
    before = file_sha256(frozen)
    frozen_bundle = json.loads(frozen.read_text(encoding="utf-8"))
    layer = FrozenEvidenceToolLayer(
        {"CAND_A": frozen_bundle},
        {
            "CAND_A": {
                "stable_candidate_id": "CAND_A",
                "baseline_candidates": [
                    {"job_id": "POS_1", "job_name": "算法工程师"}
                ],
                "aliases": ["算法工程师"],
            }
        },
        [],
    )
    candidate_view = layer.get_candidate_bundle("CAND_A")
    candidate_view["discovery_snapshot"]["discovery_score"] = 1.0
    assert layer.get_candidate_bundle("CAND_A")["discovery_snapshot"]["discovery_score"] == 0.8
    assert file_sha256(frozen) == before


def test_no_aidd_specific_governance_rule():
    text = (ROOT / "config" / "phase6_governance_rules_v2.json").read_text(encoding="utf-8").lower()
    assert "cand_2023_d7080b349414" not in text
    assert "aidd" not in text
