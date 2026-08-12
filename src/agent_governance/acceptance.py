"""Development-only acceptance metrics over actual governance outputs."""

from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
from typing import Any, Mapping, Sequence


def load_review_rows(path: Path) -> list[dict[str, Any]]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, list) or not value or not isinstance(value[0], list):
        raise ValueError("REVIEW_ROWS_MUST_BE_HEADER_AND_ROWS")
    header = [str(item) for item in value[0]]
    rows = [dict(zip(header, row)) for row in value[1:]]
    if len({str(row.get("candidate_id")) for row in rows}) != len(rows):
        raise ValueError("DUPLICATE_REVIEW_CANDIDATE_ID")
    return rows


def _has_evidence_violation(result: Mapping[str, Any]) -> bool:
    audit = result.get("audit_report") or {}
    if audit.get("branch_status") != "COMPLETED":
        return True
    return any(
        link.get("deterministic_status") != "VALID"
        or link.get("entailment_status") != "SUPPORTED"
        for link in audit.get("links") or []
    )


def evaluate_actual_shadow(
    review_rows: Sequence[Mapping[str, Any]],
    manifests: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    human = {str(row["candidate_id"]): str(row["human_decision*"]) for row in review_rows}
    actual: dict[str, Mapping[str, Any]] = {}
    total_cost = 0.0
    total_calls = 0
    all_run_ids: set[str] = set()
    for manifest in manifests:
        if manifest.get("dataset_role") != "development":
            raise ValueError("ACCEPTANCE_REQUIRES_DEVELOPMENT_ONLY")
        if manifest.get("gold_used") is not False or manifest.get("evaluation_input_used") is not False:
            raise ValueError("EVALUATION_ISOLATION_VIOLATION")
        total_cost += float(manifest.get("actual_cost_cny") or 0.0)
        total_calls += int(manifest.get("model_calls") or 0)
        for result in manifest.get("results") or []:
            subject_id = str(result.get("subject_id"))
            all_run_ids.add(subject_id)
            if subject_id in human:
                actual[subject_id] = result
    missing = sorted(set(human) - set(actual))
    if missing:
        raise ValueError("MISSING_ACTUAL_RESULTS:" + ",".join(missing))
    per_case = []
    for row in review_rows:
        subject_id = str(row["candidate_id"])
        result = actual[subject_id]
        decision = str((result.get("final_decision") or {}).get("decision"))
        expected = human[subject_id]
        per_case.append({
            "candidate_id": subject_id,
            "actual_decision": decision,
            "human_decision": expected,
            "correct": decision == expected,
            "deferred": decision == "DEFER",
            "evidence_violation": _has_evidence_violation(result),
            "approved_for_memory": str(row.get("approved_for_memory*")).upper() == "TRUE",
        })
    count = len(per_case)
    correct = sum(row["correct"] for row in per_case)
    evidence_violations = sum(row["evidence_violation"] for row in per_case)
    return {
        "cohort": "human_second_reviewed_development",
        "case_count": count,
        "actual_result_count": len(actual),
        "missing_result_count": 0,
        "extra_executed_candidate_ids": sorted(all_run_ids - set(human)),
        "human_decision_distribution": dict(Counter(human.values())),
        "actual_decision_distribution": dict(Counter(row["actual_decision"] for row in per_case)),
        "accuracy": correct / count if count else 0.0,
        "defer_rate": sum(row["deferred"] for row in per_case) / count if count else 0.0,
        "evidence_violation_rate": evidence_violations / count if count else 0.0,
        "memory_approved_count": sum(row["approved_for_memory"] for row in per_case),
        "total_execution_model_calls": total_calls,
        "total_execution_cost_cny": round(total_cost, 6),
        "api_called": True,
        "gold_used": False,
        "evaluation_input_used": False,
        "formal_evaluation_claim_allowed": False,
        "per_case": per_case,
    }


def write_actual_shadow_evaluation(
    review_rows_path: Path,
    manifest_paths: Sequence[Path],
    output_path: Path,
) -> dict[str, Any]:
    report = evaluate_actual_shadow(
        load_review_rows(review_rows_path),
        [json.loads(path.read_text(encoding="utf-8")) for path in manifest_paths],
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report


def evaluate_actual_variant(
    review_rows: Sequence[Mapping[str, Any]],
    manifests: Sequence[Mapping[str, Any]],
    variant: str,
) -> dict[str, Any]:
    human = {str(row["candidate_id"]): str(row["human_decision*"]) for row in review_rows}
    actual: dict[str, Mapping[str, Any]] = {}
    all_run_ids: set[str] = set()
    total_calls = 0
    total_cost = 0.0
    for manifest in manifests:
        if manifest.get("dataset_role") != "development":
            raise ValueError("ACTUAL_ABLATION_REQUIRES_DEVELOPMENT")
        if manifest.get("gold_used") is not False or manifest.get("evaluation_input_used") is not False:
            raise ValueError("EVALUATION_ISOLATION_VIOLATION")
        total_calls += int(manifest.get("model_calls") or 0)
        total_cost += float(manifest.get("actual_cost_cny") or 0.0)
        for result in manifest.get("results") or []:
            subject_id = str(result.get("subject_id"))
            all_run_ids.add(subject_id)
            if subject_id in human:
                actual[subject_id] = result
    missing = sorted(set(human) - set(actual))
    if missing:
        raise ValueError("MISSING_ACTUAL_RESULTS:" + ",".join(missing))
    rows = []
    for subject_id, expected in human.items():
        result = actual[subject_id]
        decision = str((result.get("final_decision") or {}).get("decision"))
        if variant == "A":
            evidence_violation = None
        elif variant == "B":
            evidence_violation = not bool(result.get("evidence_constraint_passed"))
        else:
            evidence_violation = _has_evidence_violation(result)
        trajectories = result.get("trajectories") or {}
        tool_calls = sum(int(row.get("tool_call_count") or 0) for row in trajectories.values())
        audit_links = (result.get("audit_report") or {}).get("links") or []
        supported = sum(link.get("entailment_status") == "SUPPORTED" for link in audit_links)
        rows.append({
            "candidate_id": subject_id,
            "decision": decision,
            "human_decision": expected,
            "correct": decision == expected,
            "deferred": decision == "DEFER",
            "over_created": decision == "NEW_POSITION_CANDIDATE" and expected != "NEW_POSITION_CANDIDATE",
            "missed_new_position": decision != "NEW_POSITION_CANDIDATE" and expected == "NEW_POSITION_CANDIDATE",
            "evidence_violation": evidence_violation,
            "tool_calls": tool_calls,
            "supported_claims": supported,
            "claim_count": len(audit_links),
        })
    count = len(rows)
    assessed = [row for row in rows if row["evidence_violation"] is not None]
    claim_count = sum(row["claim_count"] for row in rows)
    return {
        "variant": variant,
        "case_count": count,
        "accuracy": sum(row["correct"] for row in rows) / count,
        "human_edit_rate": 1 - (sum(row["correct"] for row in rows) / count),
        "defer_rate": sum(row["deferred"] for row in rows) / count,
        "over_created_position_rate": sum(row["over_created"] for row in rows) / count,
        "missed_new_position_rate": sum(row["missed_new_position"] for row in rows) / count,
        "evidence_violation_rate": (
            sum(bool(row["evidence_violation"]) for row in assessed) / len(assessed)
            if assessed else None
        ),
        "supported_claim_rate": (
            sum(row["supported_claims"] for row in rows) / claim_count if claim_count else 0.0
        ),
        "average_tool_calls": sum(row["tool_calls"] for row in rows) / count,
        "model_calls": total_calls,
        "actual_cost_cny": round(total_cost, 6),
        "decision_distribution": dict(Counter(row["decision"] for row in rows)),
        "extra_executed_candidate_ids": sorted(all_run_ids - set(human)),
        "api_called": True,
        "gold_used": False,
        "evaluation_input_used": False,
        "per_case": rows,
    }


def write_actual_ablation_report(
    review_rows_path: Path,
    variants: Mapping[str, Sequence[Path]],
    output_path: Path,
) -> dict[str, Any]:
    reviews = load_review_rows(review_rows_path)
    metrics = {
        variant: evaluate_actual_variant(
            reviews,
            [json.loads(path.read_text(encoding="utf-8")) for path in paths],
            variant.split("_")[0],
        )
        for variant, paths in variants.items()
    }
    c1 = metrics["C1_FIXED_EXTENDED"]
    c2 = metrics["C2"]
    evolved = metrics["D"]
    report = {
        "protocol_id": "V13_ACTUAL_DEVELOPMENT_ABLATION_50_20260809",
        "dataset_role": "development",
        "case_count": len(reviews),
        "cells": metrics,
        "c1_c2": {
            "accuracy_delta": c2["accuracy"] - c1["accuracy"],
            "defer_rate_delta": c2["defer_rate"] - c1["defer_rate"],
            "over_created_position_rate_delta": c2["over_created_position_rate"] - c1["over_created_position_rate"],
            "missed_new_position_rate_delta": c2["missed_new_position_rate"] - c1["missed_new_position_rate"],
            "average_tool_call_delta": c2["average_tool_calls"] - c1["average_tool_calls"],
            "causal_effect_claim_allowed": False,
        },
        "c2_d": {
            "accuracy_delta": evolved["accuracy"] - c2["accuracy"],
            "defer_rate_delta": evolved["defer_rate"] - c2["defer_rate"],
            "evidence_violation_rate_delta": (
                evolved["evidence_violation_rate"] - c2["evidence_violation_rate"]
            ),
            "average_tool_call_delta": evolved["average_tool_calls"] - c2["average_tool_calls"],
            "promotion_recommendation": "KEEP_CHAMPION",
            "reasons": [
                "INDEPENDENT_OR_TIME_SPLIT_REQUIRED",
                "EVIDENCE_OR_PARTIAL_YEAR_VIOLATION",
                "NO_ACCURACY_IMPROVEMENT",
            ],
            "automatic_promotion_allowed": False,
            "requires_human_approval": True,
        },
        "total_actual_model_calls": sum(row["model_calls"] for row in metrics.values()),
        "total_actual_cost_cny": round(sum(row["actual_cost_cny"] for row in metrics.values()), 6),
        "gold_used": False,
        "evaluation_input_used": False,
        "independent_holdout": False,
        "formal_evaluation_claim_allowed": False,
        "limitations": [
            "DEVELOPMENT_COHORT_ONLY",
            "NO_INDEPENDENT_HOLDOUT",
            "C1_FIXED_EXTENDED_INCLUDES_TWO_EXTRA_EXECUTED_NON_COHORT_CASES_IN_COST_ONLY",
            "NO_CAUSAL_EFFECT_CLAIM",
        ],
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return report
