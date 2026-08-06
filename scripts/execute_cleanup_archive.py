#!/usr/bin/env python3
"""Execute the reviewed, reversible archive batch from cleanup audit V1."""

from __future__ import annotations

import argparse
import csv
import json
import os
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INVENTORY = (
    ROOT / "outputs" / "019fc022-272b-7ab1-8343-93a3a0265e58"
    / "project_cleanup_audit_v1" / "project_cleanup_inventory.csv"
)
DEFAULT_ARCHIVE_ROOT = ROOT / "archive" / "cleanup_20260802" / "project_experiments"
PROTECTED_ROOTS = {
    ".git", ".venv", ".cache", "career-starmap-agent-jd-data-acquisition"
}
PROTECTED_PREFIXES = (
    "data/raw/",
    "data/processed/cross_year_2022_2026_final/",
    "data/dictionaries/versions/main_pipeline_candidate_v1/",
    "outputs/full_2022_2026/",
    "outputs/019fc022-272b-7ab1-8343-93a3a0265e58/latest_gold_200_v20260802/",
    "outputs/019fc022-272b-7ab1-8343-93a3a0265e58/latest_gold_200_v20260802_freeze2/",
    "outputs/019fc022-272b-7ab1-8343-93a3a0265e58/main_pipeline_candidate_v1_smoke/",
    "data/raw-out/year_dedup_output/test/skill_pool_output/outputs/position_v14_fixed200_calibration_20260802/",
)


def load_candidates(path: Path) -> list[dict[str, Any]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return [row for row in csv.DictReader(handle) if row["category"] == "建议归档"]


def preflight(inventory: Path, archive_root: Path) -> dict[str, Any]:
    root = ROOT.resolve()
    archive = archive_root.resolve(strict=False)
    expected_archive_parent = (root / "archive" / "cleanup_20260802").resolve(strict=False)
    if not archive.is_relative_to(expected_archive_parent):
        raise ValueError(f"归档目标超出允许范围: {archive}")
    candidates = load_candidates(inventory)
    checked = []
    total_bytes = 0
    for row in candidates:
        rel = row["path"].replace("\\", "/")
        first = rel.split("/", 1)[0]
        if first in PROTECTED_ROOTS or rel.startswith(PROTECTED_PREFIXES):
            raise ValueError(f"清单包含受保护文件: {rel}")
        source = (root / rel).resolve(strict=True)
        if not source.is_relative_to(root) or not source.is_file() or source.is_symlink():
            raise ValueError(f"源文件不安全: {source}")
        destination = (archive / rel).resolve(strict=False)
        if not destination.is_relative_to(archive):
            raise ValueError(f"目标文件越界: {destination}")
        if destination.exists():
            raise FileExistsError(f"归档目标已存在，拒绝覆盖: {destination}")
        actual_size = source.stat().st_size
        expected_size = int(row["size_bytes"])
        if actual_size != expected_size:
            raise ValueError(f"文件大小已变化: {rel}: {actual_size} != {expected_size}")
        checked.append({
            "source": str(source),
            "destination": str(destination),
            "relative_path": rel,
            "size_bytes": actual_size,
            "audit_sha256": row.get("sha256") or "",
        })
        total_bytes += actual_size
    return {
        "mode": "preflight",
        "inventory": str(inventory.resolve()),
        "archive_root": str(archive),
        "file_count": len(checked),
        "total_bytes": total_bytes,
        "protected_roots_checked": sorted(PROTECTED_ROOTS),
        "items": checked,
    }


def execute(plan: dict[str, Any]) -> dict[str, Any]:
    archive_root = Path(plan["archive_root"])
    archive_root.mkdir(parents=True, exist_ok=True)
    journal_path = archive_root.parent / "project_experiments_move_journal.jsonl"
    summary_path = archive_root.parent / "project_experiments_archive_summary.json"
    moved = 0
    moved_bytes = 0
    with journal_path.open("x", encoding="utf-8", newline="\n") as journal:
        for item in plan["items"]:
            source = Path(item["source"])
            destination = Path(item["destination"])
            destination.parent.mkdir(parents=True, exist_ok=True)
            os.replace(source, destination)
            if source.exists() or not destination.is_file():
                raise RuntimeError(f"移动后状态异常: {item['relative_path']}")
            if destination.stat().st_size != item["size_bytes"]:
                raise RuntimeError(f"移动后大小异常: {item['relative_path']}")
            event = {**item, "status": "moved"}
            journal.write(json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n")
            journal.flush()
            moved += 1
            moved_bytes += item["size_bytes"]
    result = {
        "status": "completed",
        "reversible": True,
        "file_count_planned": plan["file_count"],
        "file_count_moved": moved,
        "bytes_planned": plan["total_bytes"],
        "bytes_moved": moved_bytes,
        "archive_root": str(archive_root),
        "journal": str(journal_path),
        "source_files_remaining": sum(Path(item["source"]).exists() for item in plan["items"]),
        "destination_files_present": sum(Path(item["destination"]).is_file() for item in plan["items"]),
    }
    summary_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="执行项目整理第一批可逆归档")
    parser.add_argument("--inventory", default=str(DEFAULT_INVENTORY))
    parser.add_argument("--archive-root", default=str(DEFAULT_ARCHIVE_ROOT))
    parser.add_argument("--execute", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    plan = preflight(Path(args.inventory), Path(args.archive_root))
    public_plan = {key: value for key, value in plan.items() if key != "items"}
    if not args.execute:
        print(json.dumps({**public_plan, "status": "preflight_passed_no_changes"}, ensure_ascii=False, indent=2))
        return
    print(json.dumps(execute(plan), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
