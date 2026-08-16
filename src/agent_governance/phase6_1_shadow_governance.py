from __future__ import annotations

from collections.abc import Mapping
from typing import Any


DIMENSIONS = (
    "existing_role_coverage",
    "duty_closure_difference",
    "output_difference",
    "cross_company_boundary_repeat",
)

DECISIONS = (
    "PROPOSE_NEW_POSITION",
    "UPDATE_EXISTING_POSITION",
    "DIRECTION_OR_VARIANT",
    "DEFER",
    "REJECT",
)


def _condition(
    field: str,
    operator: str,
    expected: Any,
    actual: Any,
    passed: bool,
) -> dict[str, Any]:
    return {
        "field": field,
        "operator": operator,
        "expected": expected,
        "actual": actual,
        "passed": bool(passed),
    }


def evaluate_rule(
    rule_name: str,
    rule: Mapping[str, Any],
    dimensions: Mapping[str, str],
    context: Mapping[str, Any],
) -> dict[str, Any]:
    """Evaluate one generic rule without using candidate identity or priority metadata."""
    conditions: list[dict[str, Any]] = []
    for dimension in DIMENSIONS:
        if dimension not in rule:
            continue
        expected = list(rule[dimension])
        actual = dimensions.get(dimension, "UNKNOWN")
        conditions.append(_condition(dimension, "IN", expected, actual, actual in expected))

    if rule.get("single_company_forbidden"):
        single_company = bool(context.get("single_company_support", False))
        conditions.append(
            _condition(
                "single_company_forbidden",
                "IS_FALSE",
                False,
                single_company,
                not single_company,
            )
        )
    if rule.get("unresolved_unsupported_forbidden"):
        unresolved = int(context.get("unresolved_unsupported_count", 0) or 0)
        conditions.append(
            _condition(
                "unresolved_unsupported_forbidden",
                "EQUALS",
                0,
                unresolved,
                unresolved == 0,
            )
        )
    if rule.get("stable_bundle_required"):
        stable_bundle = bool(context.get("stable_bundle", False))
        conditions.append(
            _condition("stable_bundle_required", "IS_TRUE", True, stable_bundle, stable_bundle)
        )
    if rule.get("stable_bundle_forbidden"):
        stable_bundle = bool(context.get("stable_bundle", False))
        conditions.append(
            _condition("stable_bundle_forbidden", "IS_FALSE", False, stable_bundle, not stable_bundle)
        )

    return {
        "rule": rule_name,
        "conditions": conditions,
        "matched": bool(conditions) and all(row["passed"] for row in conditions),
    }


def apply_shadow_governance_rule(
    dimensions: Mapping[str, str],
    context: Mapping[str, Any],
    rules: Mapping[str, Any],
) -> dict[str, Any]:
    """Apply V2 policy with explicit precedence and an auditable rule trace."""
    normalized_dimensions = {
        dimension: str(dimensions.get(dimension, "UNKNOWN")).upper()
        for dimension in DIMENSIONS
    }
    arbitration_triggered = bool(context.get("arbitration_triggered", False))
    hard_gate_trace = [
        _condition(
            "arbitration_must_be_clear",
            "IS_FALSE",
            False,
            arbitration_triggered,
            not arbitration_triggered,
        )
    ]
    hard_gates_passed = all(row["passed"] for row in hard_gate_trace)

    precedence = list(rules["decision_precedence"])
    rule_evaluations = [
        evaluate_rule(
            rule_name,
            rules["decision_rules"][rule_name],
            normalized_dimensions,
            context,
        )
        for rule_name in precedence
    ]
    matched_rules = [
        row["rule"] for row in rule_evaluations if row["matched"] and hard_gates_passed
    ]
    fallback = str(rules["decision_rules"].get("fallback", "DEFER"))
    selected_rule = matched_rules[0] if matched_rules else fallback
    if matched_rules:
        precedence_reason = (
            f"Selected the first matched rule in configured precedence: {' > '.join(precedence)}."
        )
    elif not hard_gates_passed:
        precedence_reason = "A hard safety/evidence gate failed; selected fallback DEFER."
    else:
        precedence_reason = "No configured decision rule matched; selected fallback DEFER."

    target_required = selected_rule in {"UPDATE_EXISTING_POSITION", "DIRECTION_OR_VARIANT"}
    target = context.get("target_existing_role") or {}
    return {
        "schema_version": "phase6_1_shadow_governance_result_v2",
        "runtime_mode": rules["runtime_mode"],
        "input_dimensions": normalized_dimensions,
        "hard_gate_trace": hard_gate_trace,
        "rule_evaluations": rule_evaluations,
        "matched_rules": matched_rules,
        "selected_rule": selected_rule,
        "precedence_reason": precedence_reason,
        "decision": selected_rule,
        "target_existing_role_id": target.get("standard_job_id", "") if target_required else "",
        "target_existing_role_name": target.get("standard_job_name", "") if target_required else "",
        "quality_flags": list(context.get("quality_flags") or []),
        "review_status": "PENDING_HUMAN_REVIEW",
        "formal_dictionary_write": False,
        "registry_write": False,
        "phase7_executed": False,
        "rule_version": rules["schema_version"],
        "discovery_priority_used": False,
        "candidate_identity_used": False,
    }


def selected_rule_trace(result: Mapping[str, Any]) -> dict[str, Any]:
    selected = result["selected_rule"]
    evaluation = next(
        (row for row in result["rule_evaluations"] if row["rule"] == selected),
        {"rule": selected, "conditions": [], "matched": selected == "DEFER"},
    )
    return {
        "input_dimensions": dict(result["input_dimensions"]),
        "hard_gate_trace": list(result["hard_gate_trace"]),
        "selected_rule_evaluation": evaluation,
        "matched_rules": list(result["matched_rules"]),
        "matched_rule": result["selected_rule"],
        "precedence_reason": result["precedence_reason"],
        "review_status": result["review_status"],
        "candidate_identity_used_as_condition": False,
        "discovery_priority_used": False,
    }
