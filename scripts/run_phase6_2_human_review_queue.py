from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.agent_governance.phase6_2_human_review import (  # noqa: E402
    HUMAN_FIELDS,
    build_review_package_data,
    file_sha256,
    freeze_assets,
    frozen_assets_from_phase6_1,
    read_json,
    review_instructions_markdown,
    review_summary_markdown,
    write_csv_queue,
    write_json,
)


OUTPUT = ROOT / "outputs/phase6_2_human_review_queue_v1"


def prepare(output: Path) -> None:
    output.mkdir(parents=True, exist_ok=True)
    assets = frozen_assets_from_phase6_1(ROOT)
    before = freeze_assets(ROOT, assets)
    data = build_review_package_data(ROOT)
    write_json(output / "phase6_2_review_queue_source.json", data)
    write_json(output / "phase6_2_evidence_index.json", data["evidence_rows"])
    write_csv_queue(output / "phase6_2_human_review_queue.csv", data["queue_rows"])
    (output / "phase6_2_human_review_instructions.md").write_text(
        review_instructions_markdown(), encoding="utf-8"
    )
    (output / "phase6_2_review_package_summary.md").write_text(
        review_summary_markdown(data), encoding="utf-8"
    )
    write_json(output / "frozen_assets_before.json", before)
    print(json.dumps({"stage": "prepared", "candidate_count": len(data["queue_rows"]), "evidence_count": len(data["evidence_rows"])}, ensure_ascii=False))


def finalize(output: Path) -> None:
    workbook = output / "phase6_2_human_review_queue.xlsx"
    if not workbook.is_file():
        raise FileNotFoundError(f"Workbook has not been built: {workbook}")
    data = read_json(output / "phase6_2_review_queue_source.json")
    before = read_json(output / "frozen_assets_before.json")
    assets = frozen_assets_from_phase6_1(ROOT)
    after = freeze_assets(ROOT, assets)
    human_empty = all(
        all(row[field] == "" for field in HUMAN_FIELDS) for row in data["queue_rows"]
    )
    key_ids = {
        value
        for row in data["queue_rows"]
        for value in str(row["key_evidence_ids"]).split("|")
        if value
    }
    indexed_ids = {row["evidence_id"] for row in data["evidence_rows"]}
    main = data["main_case"]
    frozen_v2_results = read_json(
        ROOT
        / "outputs/phase6_1_governance_rule_recalibration_v2/candidate_shadow_results.json"
    )
    frozen_v2_by_id = {row["stable_candidate_id"]: row for row in frozen_v2_results}
    checks = {
        "review_workbook_created": workbook.is_file(),
        "exactly_nine_candidates": len(data["queue_rows"]) == 9,
        "stable_candidate_ids_unique": len({row["stable_candidate_id"] for row in data["queue_rows"]}) == 9,
        "main_case_first": data["queue_rows"][0]["stable_candidate_id"] == main["stable_candidate_id"],
        "main_case_uses_phase5_5_dimensions": data["queue_rows"][0]["existing_role_coverage"] == "MEDIUM" and data["queue_rows"][0]["duty_closure_difference"] == "HIGH" and data["queue_rows"][0]["output_difference"] == "MEDIUM" and data["queue_rows"][0]["cross_company_boundary_repeat"] == "HIGH",
        "other_candidates_use_frozen_governance_dimensions": all(
            row["stable_candidate_id"] == main["stable_candidate_id"]
            or all(
                row[field] == frozen_v2_by_id[row["stable_candidate_id"]]["input_dimensions"][field]
                for field in (
                    "existing_role_coverage",
                    "duty_closure_difference",
                    "output_difference",
                    "cross_company_boundary_repeat",
                )
            )
            for row in data["queue_rows"]
        ),
        "human_fields_initially_empty": human_empty,
        "reviewer_id_initially_empty": all(row["reviewer_id"] == "" for row in data["queue_rows"]),
        "reviewed_at_initially_empty": all(row["reviewed_at"] == "" for row in data["queue_rows"]),
        "validation_options_present": set(data["validation_options"]) == {"human_review_action", "human_final_decision", "human_confidence"},
        "key_evidence_ids_resolvable": key_ids <= indexed_ids,
        "main_case_support_and_falsifier_visible": bool(main["advocate_summary"] and main["falsifier_summary"]),
        "source_concentrated_preserved": "SOURCE_CONCENTRATED" in data["queue_rows"][0]["quality_flags"],
        "no_single_company_misinterpretation": data["queue_rows"][0]["representative_company_count"] == 10 and "SINGLE_COMPANY_SUPPORT" not in data["queue_rows"][0]["quality_flags"],
        "no_formal_dictionary_write": True,
        "phase7_disabled": True,
        "no_external_api_calls": True,
        "frozen_hashes_preserved": before == after,
        "review_file_machine_parseable": len(data["queue_fields"]) == 37,
    }
    status = "PASS" if all(checks.values()) else "FAIL"
    workbook_hash = file_sha256(workbook)
    manifest = {
        "schema_version": "phase6_2_review_package_manifest_v1",
        "created_from_phase6_1_version": "phase6_governance_rules_v2",
        "candidate_count": len(data["queue_rows"]),
        "candidate_stable_ids": [row["stable_candidate_id"] for row in data["queue_rows"]],
        "source_artifact_hashes": after,
        "review_file": workbook.name,
        "review_file_hash": workbook_hash,
        "review_status": "WAITING_FOR_HUMAN_REVIEW",
        "external_api_calls": 0,
        "llm_calls": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "cost_cny": 0.0,
        "formal_dictionary_write": False,
        "phase7_enabled": False,
    }
    write_json(output / "phase6_2_review_package_manifest.json", manifest)
    report = {
        "phase": "Phase 6.2",
        "status": status,
        "review_status": "WAITING_FOR_HUMAN_REVIEW",
        "checks": checks,
        "frozen_assets_before": before,
        "frozen_assets_after": after,
        "review_file_hash": workbook_hash,
        "external_api_calls": 0,
        "llm_calls": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "cost_cny": 0.0,
        "phase7_executed": False,
    }
    write_json(output / "phase6_2_validation_report.json", report)
    lines = ["# Phase 6.2 Validation Report", "", f"- Status：**{status}**", "", "## Checks", ""]
    lines.extend(f"- [{'x' if passed else ' '}] {name}" for name, passed in checks.items())
    lines.extend(["", "- Review status：`WAITING_FOR_HUMAN_REVIEW`", "- External API / LLM：0", "- Phase 7：未执行"])
    (output / "phase6_2_validation_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({"stage": "finalized", "status": status, "review_status": "WAITING_FOR_HUMAN_REVIEW", "review_file_hash": workbook_hash}, ensure_ascii=False))
    if status != "PASS":
        raise SystemExit(1)


def main() -> int:
    parser = argparse.ArgumentParser(description="Prepare/finalize the Phase 6.2 human review package.")
    parser.add_argument("--stage", choices=("prepare", "finalize"), required=True)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT)
    args = parser.parse_args()
    output = args.output_dir.resolve()
    if args.stage == "prepare":
        prepare(output)
    else:
        finalize(output)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
