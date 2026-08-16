from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path

import pytest

from src.agent_governance.phase6_1_shadow_governance import apply_shadow_governance_rule


ROOT = Path(__file__).resolve().parents[1]
RULES_V2 = ROOT / "config" / "phase6_governance_rules_v2.json"


@pytest.fixture(scope="module")
def rules() -> dict:
    return json.loads(RULES_V2.read_text(encoding="utf-8"))


def dimensions(
    existing: str = "MEDIUM",
    duty: str = "HIGH",
    output: str = "MEDIUM",
    cross: str = "HIGH",
) -> dict:
    return {
        "existing_role_coverage": existing,
        "duty_closure_difference": duty,
        "output_difference": output,
        "cross_company_boundary_repeat": cross,
    }


def context(**overrides) -> dict:
    value = {
        "single_company_support": False,
        "unresolved_unsupported_count": 0,
        "stable_bundle": True,
        "arbitration_triggered": False,
        "target_existing_role": {
            "standard_job_id": "POS_GENERIC",
            "standard_job_name": "通用岗位",
        },
        "quality_flags": [],
    }
    value.update(overrides)
    return value


def decision(rules: dict, dims: dict | None = None, ctx: dict | None = None) -> str:
    return apply_shadow_governance_rule(dims or dimensions(), ctx or context(), rules)["decision"]


def test_v2_existing_role_requires_medium(rules: dict) -> None:
    assert rules["decision_rules"]["PROPOSE_NEW_POSITION"]["existing_role_coverage"] == ["MEDIUM"]


@pytest.mark.parametrize(
    ("changed", "expected"),
    [
        ({"existing": "LOW"}, "DEFER"),
        ({"duty": "MEDIUM"}, "DEFER"),
        ({"output": "LOW"}, "DEFER"),
        ({"cross": "MEDIUM"}, "DEFER"),
        ({"output": "HIGH"}, "PROPOSE_NEW_POSITION"),
    ],
)
def test_generic_threshold_boundaries(rules: dict, changed: dict, expected: str) -> None:
    assert decision(rules, dimensions(**changed)) == expected


def test_single_company_still_forbidden(rules: dict) -> None:
    assert decision(rules, ctx=context(single_company_support=True)) != "PROPOSE_NEW_POSITION"


def test_unresolved_unsupported_still_forbidden(rules: dict) -> None:
    assert decision(rules, ctx=context(unresolved_unsupported_count=1)) != "PROPOSE_NEW_POSITION"


def test_source_concentrated_is_not_single_company_gate(rules: dict) -> None:
    assert decision(rules, ctx=context(quality_flags=["SOURCE_CONCENTRATED"])) == "PROPOSE_NEW_POSITION"


def test_rules_contain_no_candidate_identity_override() -> None:
    text = RULES_V2.read_text(encoding="utf-8").casefold()
    assert "cand_" not in text
    assert "aidd" not in text


def test_candidate_name_does_not_change_generic_decision(rules: dict) -> None:
    first = apply_shadow_governance_rule(dimensions(), context(candidate_name="任意候选甲"), rules)
    second = apply_shadow_governance_rule(dimensions(), context(candidate_name="任意候选乙"), rules)
    assert first["decision"] == second["decision"] == "PROPOSE_NEW_POSITION"
    assert first["candidate_identity_used"] is False


def test_generic_medium_high_medium_high_matches_propose(rules: dict) -> None:
    result = apply_shadow_governance_rule(dimensions(), context(), rules)
    assert result["decision"] == "PROPOSE_NEW_POSITION"
    assert result["matched_rules"] == ["PROPOSE_NEW_POSITION"]


def test_discovery_priority_is_not_a_governance_input(rules: dict) -> None:
    low = apply_shadow_governance_rule(
        dimensions(), context(discovery_score=0.01, discovery_rank=999), rules
    )
    high = apply_shadow_governance_rule(
        dimensions(), context(discovery_score=0.99, discovery_rank=1), rules
    )
    assert low["decision"] == high["decision"]
    assert low["discovery_priority_used"] is False


def test_shadow_governance_disables_formal_writes_and_phase7(rules: dict) -> None:
    result = apply_shadow_governance_rule(dimensions(), context(), rules)
    assert result["formal_dictionary_write"] is False
    assert result["registry_write"] is False
    assert result["phase7_executed"] is False
    assert result["review_status"] == "PENDING_HUMAN_REVIEW"


def test_shadow_evaluation_does_not_modify_frozen_fixture(tmp_path: Path, rules: dict) -> None:
    dimensions_path = tmp_path / "phase5_5_dimensions.json"
    context_path = tmp_path / "frozen_context.json"
    rules_path = tmp_path / "rules.json"
    dimensions_path.write_text(json.dumps(dimensions(), ensure_ascii=False), encoding="utf-8")
    context_path.write_text(json.dumps(context(), ensure_ascii=False), encoding="utf-8")
    rules_path.write_text(json.dumps(rules, ensure_ascii=False), encoding="utf-8")
    paths = (dimensions_path, context_path, rules_path)
    before = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}
    loaded_dimensions = json.loads(dimensions_path.read_text(encoding="utf-8"))
    loaded_context = json.loads(context_path.read_text(encoding="utf-8"))
    loaded_rules = json.loads(rules_path.read_text(encoding="utf-8"))
    in_memory_before = copy.deepcopy((loaded_dimensions, loaded_context, loaded_rules))
    result = apply_shadow_governance_rule(
        loaded_dimensions,
        loaded_context,
        loaded_rules,
    )
    after = {path.name: hashlib.sha256(path.read_bytes()).hexdigest() for path in paths}
    assert result["decision"] == "PROPOSE_NEW_POSITION"
    assert (loaded_dimensions, loaded_context, loaded_rules) == in_memory_before
    assert after == before
