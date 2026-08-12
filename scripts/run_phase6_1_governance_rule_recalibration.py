from __future__ import annotations

import argparse
import csv
import hashlib
import json
import shutil
import sys
from collections import Counter
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.agent_governance.phase6_1_shadow_governance import (  # noqa: E402
    DECISIONS,
    DIMENSIONS,
    apply_shadow_governance_rule,
    selected_rule_trace,
)


DEFAULT_OUTPUT = ROOT / "outputs" / "phase6_1_governance_rule_recalibration_v2"
MAIN_CASE_SELECTOR = "main_case"


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def frozen_asset_paths(stable_ids: list[str]) -> dict[str, Path]:
    assets = {
        "phase4_candidate_table": ROOT / "outputs/discovery_phase0_to4_v3/validation_run_bge/p4_aidd_strict_replay_2023/候选新岗位发现结果表.json",
        "phase4_historical_baseline": ROOT / "outputs/discovery_phase0_to4_v3/validation_run_bge/p4_aidd_strict_replay_2023/已有岗位能力基线.csv",
        "phase4_validation": ROOT / "outputs/discovery_phase0_to4_v3/validation_run_bge/P0_P4_discovery_layer_validation.json",
        "phase5_summary": ROOT / "outputs/phase5_candidate_semantic_enrichment_v1/candidate_phase5_summary.json",
        "phase5_main_bundle": ROOT / "outputs/phase5_candidate_semantic_enrichment_v1/AIDD_semantic_evidence_bundle.json",
        "phase5_validation": ROOT / "outputs/phase5_candidate_semantic_enrichment_v1/phase5_validation_report.json",
        "phase5_5_existing_profile": ROOT / "outputs/phase5_5_existing_role_semantic_baseline_v1/existing_role_semantic_baseline_v1.json",
        "phase5_5_candidate_profile": ROOT / "outputs/phase5_5_existing_role_semantic_baseline_v1/AIDD_semantic_boundary_profile_v1.json",
        "phase5_5_comparison": ROOT / "outputs/phase5_5_existing_role_semantic_baseline_v1/aidd_vs_algorithm_engineer_semantic_comparison.json",
        "phase5_5_diagnostic": ROOT / "outputs/phase5_5_existing_role_semantic_baseline_v1/phase6_semantic_dimension_reassessment_diagnostic.json",
        "phase5_5_validation": ROOT / "outputs/phase5_5_existing_role_semantic_baseline_v1/phase5_5_validation_report.json",
        "phase6_v1_rules": ROOT / "config/phase6_governance_rules_v1.json",
        "phase6_v1_matrix": ROOT / "outputs/phase6_candidate_agent_governance_v1/governance_matrix.json",
        "phase6_v1_main_result": ROOT / "outputs/phase6_candidate_agent_governance_v1/main_case_governance_result.json",
        "phase6_v1_validation": ROOT / "outputs/phase6_candidate_agent_governance_v1/phase6_validation_report.json",
        "position_dictionary": ROOT / "data/dictionaries/versions/main_pipeline_candidate_v2/position/position_dictionary_v1_6_boundary_gold_aligned.json",
        "skill_dictionary_manifest": ROOT / "data/dictionaries/versions/main_pipeline_candidate_v2/skill/manifest.json",
        "skill_dictionary": ROOT / "data/dictionaries/versions/main_pipeline_candidate_v2/skill/skill_dict.reviewed.json",
    }
    for stable_id in stable_ids:
        assets[f"phase5_candidate_{stable_id}"] = (
            ROOT / "outputs/phase5_candidate_semantic_enrichment_v1/candidates" / f"{stable_id}.json"
        )
        assets[f"phase6_v1_candidate_{stable_id}"] = (
            ROOT / "outputs/phase6_candidate_agent_governance_v1/candidates" / f"{stable_id}.json"
        )
    return assets


def freeze_assets(paths: dict[str, Path]) -> dict[str, dict[str, str]]:
    missing = [str(path) for path in paths.values() if not path.is_file()]
    if missing:
        raise FileNotFoundError(f"Missing frozen assets: {missing}")
    return {
        name: {"path": str(path.relative_to(ROOT)).replace("\\", "/"), "sha256": sha256(path)}
        for name, path in paths.items()
    }


def decision_distribution(rows: list[dict[str, Any]], key: str) -> dict[str, int]:
    counts = Counter(row[key] for row in rows)
    return {decision: int(counts.get(decision, 0)) for decision in DECISIONS}


def matrix_markdown(rows: list[dict[str, Any]]) -> str:
    lines = [
        "# Phase 6.1 Governance V1 vs V2 Comparison",
        "",
        "> MIXED_EVIDENCE_SHADOW_POLICY_TEST：主案例使用 Phase 5.5 冻结维度，其余候选保持 Phase 6 V1 已审计维度。",
        "",
        "| Candidate | Rank | Score | V1 dimensions | V1 | V2 dimensions | V2 | Changed | Target Existing Role | Quality Flags | Review |",
        "|---|---:|---:|---|---|---|---|---|---|---|---|",
    ]
    for row in rows:
        v1_dims = "/".join(row[f"v1_{dimension}"] for dimension in DIMENSIONS)
        v2_dims = "/".join(row[f"v2_{dimension}"] for dimension in DIMENSIONS)
        flags = ", ".join(row["quality_flags"]) or "-"
        lines.append(
            f"| {row['candidate']} | {row['rank']} | {row['score']:.4f} | {v1_dims} | "
            f"{row['v1_decision']} | {v2_dims} | {row['v2_decision']} | "
            f"{'YES' if row['decision_changed'] else 'NO'} | {row['target_existing_role'] or '-'} | "
            f"{flags} | {row['review_status']} |"
        )
    return "\n".join(lines) + "\n"


def over_creation_markdown(diagnostic: dict[str, Any]) -> str:
    return "\n".join(
        [
            "# Phase 6.1 Over-creation Diagnostic",
            "",
            "本诊断不是人工金标意义上的 false positive 评估，而是检查规则变化是否把弱证据候选大量推入新岗位提案。",
            "",
            f"- 新增 PROPOSE：{diagnostic['new_propose_count']}",
            f"- 非主案例 PROPOSE（false-looking proxy）：{diagnostic['false_looking_propose_count']}",
            f"- 弱证据 PROPOSE：{diagnostic['weak_evidence_propose_count']}",
            f"- 高 Discovery Score + 弱证据 PROPOSE：{diagnostic['high_score_weak_evidence_propose_count']}",
            f"- DEFER → PROPOSE：{diagnostic['defer_to_propose_count']}",
            f"- DIRECTION → PROPOSE：{diagnostic['direction_to_propose_count']}",
            f"- UPDATE → PROPOSE：{diagnostic['update_to_propose_count']}",
            f"- Maker/Arduino：{diagnostic['maker_arduino']['v2_decision']}",
            f"- 隐私计算：{diagnostic['privacy_computing']['v2_decision']}",
            "",
            f"结论：{diagnostic['assessment']}",
        ]
    ) + "\n"


def validation_markdown(report: dict[str, Any]) -> str:
    lines = ["# Phase 6.1 Validation Report", "", f"- Status：**{report['status']}**", ""]
    for name, passed in report["checks"].items():
        lines.append(f"- [{'x' if passed else ' '}] {name}")
    lines.extend(
        [
            "",
            f"- V1 distribution：{report['v1_distribution']}",
            f"- V2 distribution：{report['v2_distribution']}",
            "- Paid API calls：0",
            "- Phase 7：未执行",
        ]
    )
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Phase 6.1 generic V2 shadow governance replay.")
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT)
    args = parser.parse_args()
    output_dir = args.output_dir.resolve()
    output_dir.mkdir(parents=True, exist_ok=True)

    v1_rules = read_json(ROOT / "config/phase6_governance_rules_v1.json")
    v2_rules = read_json(ROOT / "config/phase6_governance_rules_v2.json")
    phase5_summary = read_json(
        ROOT / "outputs/phase5_candidate_semantic_enrichment_v1/candidate_phase5_summary.json"
    )
    v1_matrix = read_json(
        ROOT / "outputs/phase6_candidate_agent_governance_v1/governance_matrix.json"
    )
    phase5_5 = read_json(
        ROOT / "outputs/phase5_5_existing_role_semantic_baseline_v1/phase6_semantic_dimension_reassessment_diagnostic.json"
    )
    stable_ids = [row["stable_candidate_id"] for row in phase5_summary]
    asset_paths = frozen_asset_paths(stable_ids)
    frozen_before = freeze_assets(asset_paths)

    summary_by_id = {row["stable_candidate_id"]: row for row in phase5_summary}
    v1_by_id = {row["stable_candidate_id"]: row for row in v1_matrix}
    main_cases = [row for row in phase5_summary if row["sample_group"] == MAIN_CASE_SELECTOR]
    if len(main_cases) != 1:
        raise ValueError("Expected exactly one frozen main-case candidate")
    main_case_id = main_cases[0]["stable_candidate_id"]

    matrix_rows: list[dict[str, Any]] = []
    results: dict[str, dict[str, Any]] = {}
    for stable_id in stable_ids:
        summary = summary_by_id[stable_id]
        v1_row = v1_by_id[stable_id]
        phase5_bundle = read_json(
            ROOT / "outputs/phase5_candidate_semantic_enrichment_v1/candidates" / f"{stable_id}.json"
        )
        v1_result = read_json(
            ROOT / "outputs/phase6_candidate_agent_governance_v1/candidates" / f"{stable_id}.json"
        )
        v1_dimensions = {dimension: v1_row[dimension] for dimension in DIMENSIONS}
        dimensions = (
            dict(phase5_5["new_shadow_dimensions"])
            if stable_id == main_case_id
            else dict(v1_dimensions)
        )
        conflict_count = sum(
            claim.get("audit_status") == "CONFLICT"
            for claim in v1_result["evidence_audit"]["claims"]
        )
        alternative = v1_result["existing_position_falsifier"][
            "strongest_existing_role_alternative"
        ]
        context = {
            "single_company_support": int(summary["independent_company_count"]) <= 1,
            "unresolved_unsupported_count": int(v1_result["evidence_audit"]["unsupported_count"])
            + conflict_count,
            "stable_bundle": int(summary["responsibility_pattern_count"])
            >= int(v2_rules["thresholds"]["stable_bundle_min_responsibility_patterns"]),
            "arbitration_triggered": bool(v1_result["arbitration"]["triggered"]),
            "target_existing_role": alternative,
            "quality_flags": list(summary.get("quality_flags") or []),
        }
        result = apply_shadow_governance_rule(dimensions, context, v2_rules)
        result.update(
            {
                "stable_candidate_id": stable_id,
                "candidate": phase5_bundle["tentative_name"],
                "evidence_source": (
                    "PHASE5_5_FROZEN_SHADOW_DIMENSIONS"
                    if stable_id == main_case_id
                    else "PHASE6_V1_AUDITED_DIMENSIONS"
                ),
                "v1_decision": v1_row["governance_decision"],
            }
        )
        results[stable_id] = result

        changed = v1_row["governance_decision"] != result["decision"]
        change_reason = (
            "Phase 5.5 frozen dimensions satisfy the recalibrated generic PROPOSE rule."
            if changed and result["decision"] == "PROPOSE_NEW_POSITION"
            else "No V2 decision change under the dimensions available for shadow replay."
        )
        matrix_rows.append(
            {
                "candidate": phase5_bundle["tentative_name"],
                "stable_candidate_id": stable_id,
                "rank": int(summary["frozen_candidate_rank"]),
                "score": float(summary["discovery_score"]),
                **{f"v1_{dimension}": v1_dimensions[dimension] for dimension in DIMENSIONS},
                "v1_decision": v1_row["governance_decision"],
                **{f"v2_{dimension}": dimensions[dimension] for dimension in DIMENSIONS},
                "v2_decision": result["decision"],
                "decision_changed": changed,
                "change_reason": change_reason,
                "target_existing_role": alternative.get("standard_job_name", ""),
                "quality_flags": list(summary.get("quality_flags") or []),
                "review_status": result["review_status"],
                "evidence_source": result["evidence_source"],
            }
        )

    v1_distribution = decision_distribution(matrix_rows, "v1_decision")
    v2_distribution = decision_distribution(matrix_rows, "v2_decision")
    changed_rows = [row for row in matrix_rows if row["decision_changed"]]
    proposed_rows = [row for row in matrix_rows if row["v2_decision"] == "PROPOSE_NEW_POSITION"]
    weak_proposed = [
        row
        for row in proposed_rows
        if row["v2_duty_closure_difference"] != "HIGH"
        or row["v2_output_difference"] not in {"MEDIUM", "HIGH"}
        or "LIMITED_EVIDENCE_COVERAGE" in row["quality_flags"]
    ]
    maker_row = next(row for row in matrix_rows if "Arduino" in row["candidate"])
    privacy_row = next(row for row in matrix_rows if "隐私计算" in row["candidate"])
    over_creation = {
        "diagnostic_name": "Over-creation Diagnostic",
        "not_a_gold_false_positive_evaluation": True,
        "new_propose_count": len([row for row in changed_rows if row["v2_decision"] == "PROPOSE_NEW_POSITION"]),
        "new_propose_candidates": [row["candidate"] for row in changed_rows if row["v2_decision"] == "PROPOSE_NEW_POSITION"],
        "false_looking_propose_count": len([row for row in proposed_rows if row["stable_candidate_id"] != main_case_id]),
        "weak_evidence_propose_count": len(weak_proposed),
        "high_score_weak_evidence_propose_count": len([row for row in weak_proposed if row["score"] >= 0.85]),
        "defer_to_propose_count": len([row for row in matrix_rows if row["v1_decision"] == "DEFER" and row["v2_decision"] == "PROPOSE_NEW_POSITION"]),
        "direction_to_propose_count": len([row for row in matrix_rows if row["v1_decision"] == "DIRECTION_OR_VARIANT" and row["v2_decision"] == "PROPOSE_NEW_POSITION"]),
        "update_to_propose_count": len([row for row in matrix_rows if row["v1_decision"] == "UPDATE_EXISTING_POSITION" and row["v2_decision"] == "PROPOSE_NEW_POSITION"]),
        "maker_arduino": {"stable_candidate_id": maker_row["stable_candidate_id"], "v2_decision": maker_row["v2_decision"]},
        "privacy_computing": {"stable_candidate_id": privacy_row["stable_candidate_id"], "v2_decision": privacy_row["v2_decision"]},
        "assessment": (
            "NO_OBVIOUS_OVER_CREATION_SIDE_EFFECT"
            if not weak_proposed and len(proposed_rows) == 1
            else "OVER_CREATION_REVIEW_REQUIRED"
        ),
    }

    main_result = results[main_case_id]
    main_trace = selected_rule_trace(main_result)
    proposal_eval = next(
        row for row in main_result["rule_evaluations"] if row["rule"] == "PROPOSE_NEW_POSITION"
    )
    main_trace.update(
        {
            "schema_version": "phase6_1_main_case_rule_trace_v2",
            "candidate_reference": "frozen_main_case_candidate",
            "stable_candidate_id": main_case_id,
            "evidence_source": "PHASE5_5_FROZEN_SHADOW_DIMENSIONS",
            "admission_checks": proposal_eval["conditions"],
            "governance_decision": main_result["decision"],
            "formal_position_created": False,
            "human_approved": False,
        }
    )

    frozen_after = freeze_assets(asset_paths)
    hashes_preserved = frozen_before == frozen_after
    propose_rule = v2_rules["decision_rules"]["PROPOSE_NEW_POSITION"]
    checks = {
        "v1_rule_file_unchanged": frozen_before["phase6_v1_rules"] == frozen_after["phase6_v1_rules"],
        "v2_existing_role_requires_medium": propose_rule["existing_role_coverage"] == ["MEDIUM"],
        "v2_has_no_low_propose_path": "LOW" not in propose_rule["existing_role_coverage"],
        "v2_duty_difference_requires_high": propose_rule["duty_closure_difference"] == ["HIGH"],
        "v2_output_accepts_medium_high": propose_rule["output_difference"] == ["MEDIUM", "HIGH"],
        "v2_cross_company_requires_high": propose_rule["cross_company_boundary_repeat"] == ["HIGH"],
        "single_company_forbidden_preserved": propose_rule["single_company_forbidden"] is True,
        "unsupported_claim_forbidden_preserved": propose_rule["unresolved_unsupported_forbidden"] is True,
        "nine_candidates_replayed": len(matrix_rows) == 9,
        "main_case_dimensions_from_phase5_5_unchanged": main_result["input_dimensions"] == phase5_5["new_shadow_dimensions"],
        "main_case_matches_generic_propose": main_result["decision"] == "PROPOSE_NEW_POSITION",
        "all_results_pending_human_review": all(row["review_status"] == "PENDING_HUMAN_REVIEW" for row in results.values()),
        "discovery_priority_not_used": all(not row["discovery_priority_used"] for row in results.values()),
        "candidate_identity_not_used": all(not row["candidate_identity_used"] for row in results.values()),
        "no_formal_dictionary_write": all(not row["formal_dictionary_write"] for row in results.values()),
        "phase7_not_executed": all(not row["phase7_executed"] for row in results.values()),
        "over_creation_diagnostic_completed": over_creation["assessment"] in {"NO_OBVIOUS_OVER_CREATION_SIDE_EFFECT", "OVER_CREATION_REVIEW_REQUIRED"},
        "v1_v2_matrix_completed": len(matrix_rows) == 9,
        "frozen_hashes_preserved": hashes_preserved,
        "no_paid_api_calls": True,
    }
    status = "PASS" if all(checks.values()) else "FAIL"

    write_json(output_dir / "governance_v1_vs_v2_comparison.json", matrix_rows)
    (output_dir / "governance_v1_vs_v2_comparison.md").write_text(
        matrix_markdown(matrix_rows), encoding="utf-8"
    )
    csv_fields = list(matrix_rows[0])
    with (output_dir / "governance_v1_vs_v2_comparison.csv").open(
        "w", encoding="utf-8-sig", newline=""
    ) as handle:
        writer = csv.DictWriter(handle, fieldnames=csv_fields)
        writer.writeheader()
        for row in matrix_rows:
            writer.writerow({**row, "quality_flags": "|".join(row["quality_flags"])})
    write_json(output_dir / "candidate_shadow_results.json", list(results.values()))
    write_json(output_dir / "AIDD_governance_v2_rule_trace.json", main_trace)
    distributions = {
        "v1": v1_distribution,
        "v2": v2_distribution,
        "changed_candidate_count": len(changed_rows),
        "changed_candidates": [
            {
                "candidate": row["candidate"],
                "stable_candidate_id": row["stable_candidate_id"],
                "from": row["v1_decision"],
                "to": row["v2_decision"],
            }
            for row in changed_rows
        ],
    }
    write_json(output_dir / "decision_distribution.json", distributions)
    write_json(output_dir / "over_creation_diagnostic.json", over_creation)
    (output_dir / "over_creation_diagnostic.md").write_text(
        over_creation_markdown(over_creation), encoding="utf-8"
    )
    shutil.copyfile(
        ROOT / "docs/phase6_governance_rule_change_v1_to_v2.md",
        output_dir / "phase6_governance_rule_change_v1_to_v2.md",
    )
    cost_audit = {
        "runtime_mode": "LOCAL_DETERMINISTIC_SHADOW_REPLAY",
        "paid_external_api_used": False,
        "api_call_count": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "actual_cost_cny": 0.0,
        "llm_re_extraction_performed": False,
    }
    write_json(output_dir / "cost_audit.json", cost_audit)
    report = {
        "phase": "Phase 6.1",
        "status": status,
        "runtime_mode": "MIXED_EVIDENCE_SHADOW_POLICY_TEST",
        "checks": checks,
        "v1_distribution": v1_distribution,
        "v2_distribution": v2_distribution,
        "frozen_assets_before": frozen_before,
        "frozen_assets_after": frozen_after,
        "v1_overwritten": False,
        "phase5_5_reextracted": False,
        "formal_dictionary_write": False,
        "phase7_executed": False,
    }
    write_json(output_dir / "phase6_1_validation_report.json", report)
    (output_dir / "phase6_1_validation_report.md").write_text(
        validation_markdown(report), encoding="utf-8"
    )
    write_json(
        output_dir / "run_manifest.json",
        {
            "phase": "Phase 6.1",
            "status": status,
            "rule_version": v2_rules["schema_version"],
            "runtime_mode": v2_rules["runtime_mode"],
            "candidate_count": len(matrix_rows),
            "main_case_decision": main_result["decision"],
            "review_status": main_result["review_status"],
            "api_call_count": 0,
            "phase7_executed": False,
        },
    )
    print(json.dumps({"status": status, **distributions, "over_creation": over_creation}, ensure_ascii=False, indent=2))
    return 0 if status == "PASS" else 1


if __name__ == "__main__":
    raise SystemExit(main())
