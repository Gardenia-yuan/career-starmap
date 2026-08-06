#!/usr/bin/env python3
"""Reversibly archive remaining reviewed temporary evidence and handoff copies."""

from __future__ import annotations

import argparse
import csv
import json
import os
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
AUDIT_DIR = ROOT / "outputs" / "019fc022-272b-7ab1-8343-93a3a0265e58" / "project_cleanup_audit_v1"
INVENTORY = AUDIT_DIR / "stage2_remaining_files.csv"
ARCHIVE_ROOT = ROOT / "archive" / "cleanup_20260803" / "project_temp_evidence"
JOURNAL = ARCHIVE_ROOT.parent / "project_temp_evidence_move_journal.jsonl"
SUMMARY = ARCHIVE_ROOT.parent / "project_temp_evidence_archive_summary.json"
EXCLUDED_GROUP = "data/raw-out/year_dedup_output/test/skill_pool_output/tmp/uv_cache_extract"
PROTECTED_FRAGMENTS = (
    "career-starmap-agent-jd-data-acquisition",
    "position_v14_fixed200_calibration_20260802",
    "main_pipeline_candidate_v1",
    "latest_gold_200_v20260802",
)


def is_reparse(path: Path) -> bool:
    return path.is_symlink() or bool(getattr(path, "is_junction", lambda: False)())


def preflight() -> dict[str, Any]:
    root = ROOT.resolve()
    archive = ARCHIVE_ROOT.resolve(strict=False)
    if not archive.is_relative_to((root / "archive" / "cleanup_20260803").resolve(strict=False)):
        raise ValueError("Archive target is outside the approved cleanup archive")
    if ARCHIVE_ROOT.exists() or JOURNAL.exists() or SUMMARY.exists():
        raise FileExistsError("Stage-2 archive outputs already exist; refusing overwrite")
    items = []
    with INVENTORY.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            if row["group"] == EXCLUDED_GROUP:
                continue
            lexical = ROOT / row["path"]
            if not lexical.exists():
                continue
            if not lexical.is_file() or is_reparse(lexical):
                raise ValueError(f"Unsafe source: {lexical}")
            source = lexical.resolve(strict=True)
            if not source.is_relative_to(root):
                raise ValueError(f"Source outside workspace: {source}")
            relative = source.relative_to(root).as_posix()
            if any(fragment in relative for fragment in PROTECTED_FRAGMENTS):
                raise ValueError(f"Protected source: {relative}")
            if source.stat().st_size != int(row["size_bytes"]):
                raise ValueError(f"Size changed since audit: {relative}")
            destination = archive / relative
            if destination.exists() or not destination.resolve(strict=False).is_relative_to(archive):
                raise ValueError(f"Unsafe or conflicting destination: {destination}")
            items.append({
                "source": str(source), "destination": str(destination),
                "relative_path": relative, "size_bytes": source.stat().st_size,
                "category": row["category"], "group": row["group"],
            })
    return {
        "status": "preflight",
        "archive_root": str(archive),
        "file_count": len(items),
        "total_bytes": sum(item["size_bytes"] for item in items),
        "items": items,
    }


def execute(plan: dict[str, Any]) -> dict[str, Any]:
    ARCHIVE_ROOT.mkdir(parents=True, exist_ok=False)
    moved = 0
    moved_bytes = 0
    with JOURNAL.open("x", encoding="utf-8", newline="\n") as handle:
        for item in plan["items"]:
            source = Path(item["source"])
            destination = Path(item["destination"])
            destination.parent.mkdir(parents=True, exist_ok=True)
            os.replace(source, destination)
            if source.exists() or not destination.is_file() or destination.stat().st_size != item["size_bytes"]:
                raise RuntimeError(f"Move verification failed: {item['relative_path']}")
            handle.write(json.dumps({**item, "status": "moved"}, ensure_ascii=False, separators=(",", ":")) + "\n")
            handle.flush()
            moved += 1
            moved_bytes += item["size_bytes"]
    result = {
        "status": "completed",
        "reversible": True,
        "moved_files": moved,
        "moved_bytes": moved_bytes,
        "source_files_remaining": sum(Path(item["source"]).exists() for item in plan["items"]),
        "destination_files_present": sum(Path(item["destination"]).is_file() for item in plan["items"]),
        "archive_root": str(ARCHIVE_ROOT),
        "journal": str(JOURNAL),
    }
    SUMMARY.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    plan = preflight()
    if not args.execute:
        print(json.dumps({key: value for key, value in plan.items() if key != "items"}, ensure_ascii=False, indent=2))
        return
    print(json.dumps(execute(plan), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
