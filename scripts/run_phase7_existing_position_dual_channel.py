from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.agent_governance.phase7_existing_position_dual_channel import (  # noqa: E402
    build_phase7_artifacts,
    build_reviewed_governance_artifact,
    file_sha256,
    read_json,
    snapshot_frozen_assets,
    validate_phase7,
    write_json,
)


PHASE63_OUTPUT = ROOT / "outputs/phase6_3_human_review_validation_v1"
REVIEWED_OUTPUT = ROOT / "outputs/phase6_3_reviewed_governance_v1"
PHASE7_OUTPUT = ROOT / "outputs/phase7_existing_position_dual_channel_v1"
QUEUE_SOURCE = ROOT / "outputs/phase6_2_human_review_queue_v1/phase6_2_review_queue_source.json"
PHASE62_MANIFEST = ROOT / "outputs/phase6_2_human_review_queue_v1/phase6_2_review_package_manifest.json"
TEMPORAL_DIR = ROOT / "outputs/historical_pre_p8/full_run_zero_llm_20220807/job_ability_evolution_2025_complete"


def _summary_markdown(reviewed: dict) -> str:
    lines = [
        "# Phase 6.3 Reviewed Governance Artifact",
        "",
        f"- Status: **{reviewed['artifact_status']}**",
        f"- Candidate count: {reviewed['candidate_count']}",
        f"- Decision distribution: {reviewed['decision_distribution']}",
        f"- Lifecycle distribution: {reviewed['lifecycle_distribution']}",
        "- Formal position / skill dictionary write: forbidden",
        "- Formal graph write: forbidden",
        "- External API / LLM / cost: 0 / 0 / ¥0",
        "",
        "| Candidate | Final decision | Lifecycle | Target |",
        "|---|---|---|---|",
    ]
    for row in reviewed["records"]:
        lines.append(
            f"| {row['candidate_display_name']} | {row['final_governance_decision']} | "
            f"{row['candidate_lifecycle_status']} | {row['target_existing_role_name'] or '-'} |"
        )
    return "\n".join(lines) + "\n"


def _phase7_markdown(report: dict, artifacts: dict) -> str:
    bundles = artifacts["ability_update_bundles"]
    lines = [
        "# Phase 7 Existing Position Dual-channel Validation",
        "",
        f"- Status: **{report['status']}**",
        f"- Route counts: {report['route_counts']}",
        "- StructuralAbilityChange: human-confirmed candidate backflow",
        "- AbilityUpdateBundle: HUMAN_PENDING (domain/evidence review still required)",
        "- Formal dictionaries and formal graph remain unchanged",
        "- External API / LLM / cost: 0 / 0 / ¥0",
        "",
        "## AbilityUpdateBundle",
        "",
        "| Target position | Channels | Structural candidates | Temporal changes | Status |",
        "|---|---|---:|---:|---|",
    ]
    for bundle in bundles:
        lines.append(
            f"| {bundle['target_position_name']} | {' + '.join(bundle['source_channels'])} | "
            f"{len(bundle['related_candidate_ids'])} | {len(bundle['related_change_ids'])} | "
            f"{bundle['review_status']} |"
        )
    lines.extend(["", "## Validation checks", ""])
    for name, passed in report["checks"].items():
        lines.append(f"- [{'x' if passed else ' '}] {name}")
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Materialize reviewed governance decisions and execute Phase 7 dual-channel routing."
    )
    parser.add_argument("workbook", type=Path)
    args = parser.parse_args()
    workbook = args.workbook.resolve()

    validation = read_json(PHASE63_OUTPUT / "phase6_3_human_review_validation.json")
    if validation["workbook_sha256"] != file_sha256(workbook):
        raise ValueError("PHASE6_3_VALIDATION_WORKBOOK_HASH_MISMATCH")
    if validation["status"] != "PASS":
        raise ValueError("PHASE6_3_VALIDATION_NOT_PASSED")

    phase62_manifest = read_json(PHASE62_MANIFEST)
    frozen_before = snapshot_frozen_assets(phase62_manifest)
    reviewed = build_reviewed_governance_artifact(
        validation,
        read_json(QUEUE_SOURCE),
        workbook,
    )
    REVIEWED_OUTPUT.mkdir(parents=True, exist_ok=True)
    reviewed_path = REVIEWED_OUTPUT / "reviewed_governance_artifact.json"
    write_json(reviewed_path, reviewed)
    (REVIEWED_OUTPUT / "reviewed_governance_summary.md").write_text(
        _summary_markdown(reviewed), encoding="utf-8"
    )
    reviewed_manifest = {
        "schema_version": "phase6_3_reviewed_governance_manifest_v1",
        "reviewed_governance_artifact": str(reviewed_path.relative_to(ROOT)),
        "reviewed_governance_artifact_sha256": file_sha256(reviewed_path),
        "source_review_workbook": str(workbook),
        "source_review_workbook_sha256": validation["workbook_sha256"],
        "candidate_count": reviewed["candidate_count"],
        "artifact_status": reviewed["artifact_status"],
        "phase7_enabled": True,
        "formal_dictionary_write": False,
        "external_api_calls": 0,
        "llm_calls": 0,
        "cost_cny": 0.0,
    }
    write_json(REVIEWED_OUTPUT / "manifest.json", reviewed_manifest)

    artifacts = build_phase7_artifacts(
        reviewed,
        read_json(TEMPORAL_DIR / "岗位能力变化明细.json"),
        read_json(TEMPORAL_DIR / "JD证据表.json"),
    )
    PHASE7_OUTPUT.mkdir(parents=True, exist_ok=True)
    for name, value in artifacts.items():
        write_json(PHASE7_OUTPUT / f"{name}.json", value)

    frozen_after = snapshot_frozen_assets(phase62_manifest)
    report = validate_phase7(reviewed, artifacts, frozen_before, frozen_after)
    write_json(PHASE7_OUTPUT / "phase7_validation_report.json", report)
    (PHASE7_OUTPUT / "phase7_validation_report.md").write_text(
        _phase7_markdown(report, artifacts), encoding="utf-8"
    )
    manifest = {
        "schema_version": "phase7_existing_position_dual_channel_manifest_v1",
        "status": report["status"],
        "source_reviewed_governance_artifact": str(reviewed_path.relative_to(ROOT)),
        "source_reviewed_governance_artifact_sha256": file_sha256(reviewed_path),
        "source_temporal_change_artifact": str(
            (TEMPORAL_DIR / "岗位能力变化明细.json").relative_to(ROOT)
        ),
        "source_temporal_change_artifact_sha256": file_sha256(
            TEMPORAL_DIR / "岗位能力变化明细.json"
        ),
        "route_counts": report["route_counts"],
        "output_hashes": {
            f"{name}.json": file_sha256(PHASE7_OUTPUT / f"{name}.json")
            for name in artifacts
        },
        "formal_position_dictionary_write": False,
        "formal_skill_dictionary_write": False,
        "formal_graph_write": False,
        "external_api_calls": 0,
        "llm_calls": 0,
        "cost_cny": 0.0,
    }
    write_json(PHASE7_OUTPUT / "phase7_manifest.json", manifest)

    gate = read_json(PHASE63_OUTPUT / "phase7_execution_gate.json")
    gate.update(
        {
            "reviewed_governance_artifact_created": True,
            "reviewed_governance_artifact_sha256": file_sha256(reviewed_path),
            "phase7_executed": True,
            "phase7_validation_status": report["status"],
            "phase7_enabled": report["status"] == "PASS",
            "reason": "Human review validated; reviewed artifact and Phase 7 routing completed.",
        }
    )
    write_json(PHASE63_OUTPUT / "phase7_execution_gate.json", gate)

    print(
        json.dumps(
            {
                "reviewed_status": reviewed["artifact_status"],
                "phase7_status": report["status"],
                "route_counts": report["route_counts"],
                "ability_bundle_targets": [
                    bundle["target_position_name"]
                    for bundle in artifacts["ability_update_bundles"]
                ],
                "formal_dictionary_write": False,
                "external_api_calls": 0,
                "llm_calls": 0,
                "cost_cny": 0.0,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if report["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
