from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.agent_governance.phase6_3_human_review_validation import (  # noqa: E402
    read_json,
    validate_review_workbook,
    validation_markdown,
    write_json,
)


OUTPUT = ROOT / "outputs/phase6_3_human_review_validation_v1"
SOURCE_DATA = ROOT / "outputs/phase6_2_human_review_queue_v1/phase6_2_review_queue_source.json"


def main() -> int:
    parser = argparse.ArgumentParser(description="Validate a completed Phase 6.2 human review workbook.")
    parser.add_argument("workbook", type=Path)
    parser.add_argument("--output-dir", type=Path, default=OUTPUT)
    args = parser.parse_args()
    workbook = args.workbook.resolve()
    output = args.output_dir.resolve()
    output.mkdir(parents=True, exist_ok=True)
    report = validate_review_workbook(workbook, read_json(SOURCE_DATA))
    write_json(output / "phase6_3_human_review_validation.json", report)
    (output / "phase6_3_human_review_validation.md").write_text(
        validation_markdown(report, workbook), encoding="utf-8"
    )
    gate = {
        "schema_version": "phase7_execution_gate_v1",
        "source_review_workbook_sha256": report["workbook_sha256"],
        "human_review_validation_status": report["status"],
        "reviewed_governance_artifact_created": False,
        "phase7_enabled": report["phase7_enabled"],
        "reason": (
            "Human review validation passed."
            if report["phase7_enabled"]
            else "Human review correction is required before Reviewed Governance Artifact or Phase 7."
        ),
    }
    write_json(output / "phase7_execution_gate.json", gate)
    print(
        json.dumps(
            {
                "status": report["status"],
                "error_count": report["error_count"],
                "error_counts": report["error_counts"],
                "resolved_distribution": report["resolved_decision_distribution"],
                "phase7_enabled": report["phase7_enabled"],
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0 if report["status"] == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())
