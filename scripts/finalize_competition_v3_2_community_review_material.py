#!/usr/bin/env python3
"""Finalize the T30 workbook audit without inventing human labels or metrics."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "outputs" / "competition_v3_2"
SOURCE = OUT / "story" / "community_top20_direct_task_review_source.json"
WORKBOOK = OUT / "story" / "community_top20_direct_task_review.xlsx"
VERIFY = OUT / "story" / "community_top20_direct_task_review_workbook_verification.json"
AUDIT = OUT / "audits" / "V32_T30_community_task_review.json"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> None:
    source = json.loads(SOURCE.read_text(encoding="utf-8"))
    verification = json.loads(VERIFY.read_text(encoding="utf-8"))
    audit = json.loads(AUDIT.read_text(encoding="utf-8"))
    valid_labels = set(source["allowed_human_labels"])
    initial_labels = [row["human_label"] for row in source["unique_review_tasks"] if row["human_label"] in valid_labels]
    checks = {
        **audit["checks"],
        "workbook_exists_and_nonempty": WORKBOOK.is_file() and WORKBOOK.stat().st_size > 0,
        "workbook_hash_matches_artifact_verification": sha256(WORKBOOK) == verification["workbook_sha256"],
        "exact_four_verified_sheets": verification["sheet_names"] == ["填写说明", "审核任务", "算法映射", "标签规范"],
        "unique_tasks_and_rank_rows_reconciled": (
            verification["unique_review_tasks"] == len(source["unique_review_tasks"]) == 58
            and verification["algorithm_rank_rows"] == len(source["method_rank_mapping"]) == 60
        ),
        "initial_valid_human_label_count_zero": len(initial_labels) == verification["initial_valid_human_label_count"] == 0,
        "workbook_formula_error_matches_zero": verification["formula_error_matches"] == 0,
        "all_four_sheets_rendered_for_visual_review": verification["rendered_sheet_previews"] == 4,
        "review_remains_pending_and_no_metrics_emitted": source["review_status"] == "PENDING_HUMAN_REVIEW" and "metrics" not in source,
    }
    audit.update({
        "status": "PASS" if all(checks.values()) else "FAIL",
        "finalized_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "review_status": "PENDING_HUMAN_REVIEW",
        "workbook": {
            "path": WORKBOOK.relative_to(ROOT).as_posix(),
            "bytes": WORKBOOK.stat().st_size,
            "sha256": sha256(WORKBOOK),
            "sheet_names": verification["sheet_names"],
            "initial_human_label_count": 0,
        },
        "checks": checks,
        "result_boundary": "T30 passes as a review-material task. Algorithm task metrics and winner selection remain blocked on 58 human labels.",
    })
    temporary = AUDIT.with_suffix(".json.tmp")
    temporary.write_text(json.dumps(audit, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(AUDIT)
    print(json.dumps({"task_id": "V32-T30", "status": audit["status"], "review_status": audit["review_status"], "workbook": audit["workbook"], "checks": checks}, ensure_ascii=False, indent=2))
    if audit["status"] != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
