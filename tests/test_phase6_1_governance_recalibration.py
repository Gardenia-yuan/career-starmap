from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from src.agent_governance.phase6_1_shadow_governance import apply_shadow_governance_rule


ROOT = Path(__file__).resolve().parents[1]
RULES_V1 = ROOT / "config" / "phase6_governance_rules_v1.json"
RULES_V2 = ROOT / "config" / "phase6_governance_rules_v2.json"
OUTPUT = ROOT / "outputs" / "phase6_1_governance_rule_recalibration_v2"
MAIN_V1_RESULT = (
    ROOT / "outputs" / "phase6_candidate_agent_governance_v1" / "main_case_governance_result.json"
)


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture(scope="module")
def rules():
    return load_json(RULES_V2)


def dimensions(
    existing: str = "MEDIUM",
    duty: str = "HIGH",
    output: str = "MEDIUM",
    cross: str = "HIGH",
):
    return {
        "existing_role_coverage": existing,
        "duty_closure_difference": duty,
        "output_difference": output,
        "cross_company_boundary_repeat": cross,
    }


def context(**overrides):
    base = {
        "single_company_support": False,
        "unresolved_unsupported_count": 0,
        "stable_bundle": True,
        "arbitration_triggered": False,
        "target_existing_role": {"standard_job_id": "POS_GENERIC", "standard_job_name": "通用岗位"},
        "quality_flags": [],
    }
    base.update(overrides)
    return base


def decision(rules, dims=None, ctx=None):
    return apply_shadow_governance_rule(dims or dimensions(), ctx or context(), rules)["decision"]


def test_v1_rule_file_unchanged():
    assert file_hash(RULES_V1) == "778cfd47b173bc8aeb22a94ad6d297d8bb56faa080954660ece58454a14870f7"


def test_v2_existing_role_requires_medium(rules):
    assert rules["decision_rules"]["PROPOSE_NEW_POSITION"]["existing_role_coverage"] == ["MEDIUM"]


def test_v2_low_existing_role_does_not_match_propose(rules):
    assert decision(rules, dimensions(existing="LOW")) != "PROPOSE_NEW_POSITION"


def test_v2_duty_difference_requires_high(rules):
    assert decision(rules, dimensions(duty="MEDIUM")) != "PROPOSE_NEW_POSITION"


def test_v2_output_medium_is_accepted(rules):
    assert decision(rules, dimensions(output="MEDIUM")) == "PROPOSE_NEW_POSITION"


def test_v2_output_high_is_accepted(rules):
    assert decision(rules, dimensions(output="HIGH")) == "PROPOSE_NEW_POSITION"


def test_v2_output_low_rejected(rules):
    assert decision(rules, dimensions(output="LOW")) != "PROPOSE_NEW_POSITION"


def test_v2_cross_company_requires_high(rules):
    assert rules["decision_rules"]["PROPOSE_NEW_POSITION"]["cross_company_boundary_repeat"] == ["HIGH"]


def test_v2_cross_company_medium_rejected(rules):
    assert decision(rules, dimensions(cross="MEDIUM")) != "PROPOSE_NEW_POSITION"


def test_single_company_still_forbidden(rules):
    assert decision(rules, ctx=context(single_company_support=True)) != "PROPOSE_NEW_POSITION"


def test_unresolved_unsupported_still_forbidden(rules):
    assert decision(rules, ctx=context(unresolved_unsupported_count=1)) != "PROPOSE_NEW_POSITION"


def test_source_concentrated_is_not_single_company_gate(rules):
    assert decision(rules, ctx=context(quality_flags=["SOURCE_CONCENTRATED"])) == "PROPOSE_NEW_POSITION"


def test_no_aidd_id_in_v2_rules():
    text = RULES_V2.read_text(encoding="utf-8").lower()
    assert "cand_2023_d7080b349414" not in text


def test_no_aidd_name_in_v2_rules():
    assert "aidd" not in RULES_V2.read_text(encoding="utf-8").lower()


def test_no_aidd_specific_threshold_v2(rules):
    first = apply_shadow_governance_rule(dimensions(), context(candidate_name="任意候选甲"), rules)
    second = apply_shadow_governance_rule(dimensions(), context(candidate_name="任意候选乙"), rules)
    assert first["decision"] == second["decision"] == "PROPOSE_NEW_POSITION"
    assert first["candidate_identity_used"] is False


def test_generic_medium_high_medium_high_matches_propose(rules):
    result = apply_shadow_governance_rule(dimensions(), context(), rules)
    assert result["decision"] == "PROPOSE_NEW_POSITION"
    assert result["matched_rules"] == ["PROPOSE_NEW_POSITION"]


def test_discovery_score_not_used_in_governance_v2(rules):
    low = apply_shadow_governance_rule(dimensions(), context(discovery_score=0.01), rules)
    high = apply_shadow_governance_rule(dimensions(), context(discovery_score=0.99), rules)
    assert low["decision"] == high["decision"]
    assert low["discovery_priority_used"] is False


def test_discovery_rank_not_used_in_governance_v2(rules):
    first = apply_shadow_governance_rule(dimensions(), context(discovery_rank=1), rules)
    last = apply_shadow_governance_rule(dimensions(), context(discovery_rank=999), rules)
    assert first["decision"] == last["decision"]
    assert first["discovery_priority_used"] is False


def test_v1_results_not_overwritten():
    assert file_hash(MAIN_V1_RESULT) == "09cda96cf687a4a37550f75e6ebd6123f0445feb17024ebd7adbf085d0007923"


def test_phase5_5_evidence_not_modified():
    report = load_json(OUTPUT / "phase6_1_validation_report.json")
    before = report["frozen_assets_before"]
    after = report["frozen_assets_after"]
    keys = [key for key in before if key.startswith("phase5_5_")]
    assert keys
    assert all(before[key] == after[key] for key in keys)


def test_phase0_to6_hashes_preserved():
    report = load_json(OUTPUT / "phase6_1_validation_report.json")
    assert report["frozen_assets_before"] == report["frozen_assets_after"]
    assert report["checks"]["frozen_hashes_preserved"] is True


def test_nine_candidates_shadow_replayed():
    rows = load_json(OUTPUT / "governance_v1_vs_v2_comparison.json")
    assert len(rows) == 9
    assert all(row["review_status"] == "PENDING_HUMAN_REVIEW" for row in rows)


def test_aidd_trace_uses_generic_conditions_only():
    trace = load_json(OUTPUT / "AIDD_governance_v2_rule_trace.json")
    assert trace["governance_decision"] == "PROPOSE_NEW_POSITION"
    assert trace["candidate_identity_used_as_condition"] is False
    assert all(row["passed"] for row in trace["admission_checks"])


def test_phase6_1_no_paid_api_calls():
    audit = load_json(OUTPUT / "cost_audit.json")
    assert audit["api_call_count"] == 0
    assert audit["input_tokens"] == audit["output_tokens"] == 0
    assert audit["actual_cost_cny"] == 0
    assert audit["paid_external_api_used"] is False


def test_phase7_and_formal_writes_are_disabled():
    results = load_json(OUTPUT / "candidate_shadow_results.json")
    assert all(row["phase7_executed"] is False for row in results)
    assert all(row["formal_dictionary_write"] is False for row in results)
    assert all(row["registry_write"] is False for row in results)
