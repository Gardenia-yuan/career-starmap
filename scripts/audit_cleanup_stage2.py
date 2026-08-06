#!/usr/bin/env python3
"""Read-only audit of empty trees and remaining historical experiment files."""

from __future__ import annotations

import csv
import json
import os
from collections import Counter, defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
AUDIT_DIR = (
    ROOT / "outputs" / "019fc022-272b-7ab1-8343-93a3a0265e58"
    / "project_cleanup_audit_v1"
)
SUMMARY_PATH = AUDIT_DIR / "stage2_remaining_audit.json"
GROUPS_PATH = AUDIT_DIR / "stage2_remaining_groups.csv"
FILES_PATH = AUDIT_DIR / "stage2_remaining_files.csv"

SKIP_ROOTS = {
    ".git", ".venv", ".cache", "archive",
    "career-starmap-agent-jd-data-acquisition",
}
PROTECTED_PREFIXES = (
    "data/raw/",
    "data/processed/cross_year_2022_2026_final/",
    "data/dictionaries/versions/main_pipeline_candidate_v1/",
    "outputs/full_2022_2026/",
    "outputs/019fc022-272b-7ab1-8343-93a3a0265e58/latest_gold_200_v20260802/",
    "outputs/019fc022-272b-7ab1-8343-93a3a0265e58/latest_gold_200_v20260802_freeze2/",
    "outputs/019fc022-272b-7ab1-8343-93a3a0265e58/main_pipeline_candidate_v1_smoke/",
    "outputs/019fc022-272b-7ab1-8343-93a3a0265e58/project_cleanup_audit_v1/",
    "outputs/019fc022-272b-7ab1-8343-93a3a0265e58/project_cleanup_delete_plan_v1/",
    "data/raw-out/year_dedup_output/test/skill_pool_output/outputs/position_v14_fixed200_calibration_20260802/",
)
RAW_BASE = "data/raw-out/year_dedup_output/test/skill_pool_output/"


def rel(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def is_reparse(path: Path) -> bool:
    return path.is_symlink() or bool(getattr(path, "is_junction", lambda: False)())


def protected(relative: str) -> bool:
    first = relative.split("/", 1)[0]
    value = relative.rstrip("/") + "/"
    return first in SKIP_ROOTS or any(value.startswith(prefix) for prefix in PROTECTED_PREFIXES)


def classify_file(relative: str) -> str | None:
    lower = relative.casefold()
    if lower.startswith("tmp/") or "/tmp/" in lower:
        return "temporary_experiment_content"
    if lower.startswith("data/raw-out/"):
        return "remaining_raw_out_experiment"
    if lower.startswith("outputs/"):
        return "remaining_output"
    if lower.startswith("handoff_jd_normalization/"):
        return "handoff_copy_review"
    return None


def experiment_group(relative: str) -> str:
    parts = relative.split("/")
    if relative.startswith(RAW_BASE):
        tail = relative[len(RAW_BASE):].split("/")
        if len(tail) >= 2 and tail[0] in {"outputs", "tmp"}:
            return RAW_BASE.rstrip("/") + "/" + "/".join(tail[:2])
        return RAW_BASE.rstrip("/") + "/" + tail[0]
    if parts[0] == "outputs" and len(parts) >= 2:
        return "/".join(parts[:2])
    if parts[0] == "tmp" and len(parts) >= 2:
        return "/".join(parts[:2])
    return parts[0]


def scan() -> tuple[list[dict[str, Any]], list[str], list[str]]:
    files: list[dict[str, Any]] = []
    direct_files: Counter[str] = Counter()
    child_dirs: dict[str, set[str]] = defaultdict(set)
    blocked_dirs: set[str] = set()
    visited_dirs: set[str] = set()

    for current, directories, filenames in os.walk(ROOT, topdown=True, followlinks=False):
        current_path = Path(current)
        current_rel = "" if current_path == ROOT else rel(current_path)
        visited_dirs.add(current_rel)
        kept = []
        for name in directories:
            child = current_path / name
            child_rel = rel(child)
            if protected(child_rel) or is_reparse(child):
                blocked_dirs.add(current_rel)
                continue
            kept.append(name)
            child_dirs[current_rel].add(child_rel)
        directories[:] = kept

        for name in filenames:
            path = current_path / name
            relative = rel(path)
            direct_files[current_rel] += 1
            kind = classify_file(relative)
            if kind is None or protected(relative):
                continue
            stat = path.stat()
            files.append({
                "category": kind,
                "group": experiment_group(relative),
                "path": relative,
                "size_bytes": stat.st_size,
                "modified_at": datetime.fromtimestamp(stat.st_mtime).isoformat(timespec="seconds"),
            })

    removable: set[str] = set()
    for directory in sorted(visited_dirs, key=lambda value: value.count("/"), reverse=True):
        if not directory or directory in blocked_dirs or direct_files[directory]:
            continue
        if all(child in removable for child in child_dirs[directory]):
            removable.add(directory)
    roots = sorted(
        directory for directory in removable
        if directory.rsplit("/", 1)[0] not in removable
    )
    leaf_empty = sorted(directory for directory in removable if not child_dirs[directory])
    return files, roots, leaf_empty


def write_outputs(files: list[dict[str, Any]], empty_roots: list[str], leaf_empty: list[str]) -> dict[str, Any]:
    groups: dict[str, dict[str, Any]] = {}
    for item in files:
        entry = groups.setdefault(item["group"], {
            "group": item["group"], "category": item["category"],
            "files": 0, "size_bytes": 0, "latest_modified_at": "",
        })
        entry["files"] += 1
        entry["size_bytes"] += item["size_bytes"]
        entry["latest_modified_at"] = max(entry["latest_modified_at"], item["modified_at"])

    with FILES_PATH.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["category", "group", "path", "size_bytes", "modified_at"])
        writer.writeheader()
        writer.writerows(sorted(files, key=lambda row: (row["group"], row["path"])))
    with GROUPS_PATH.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["group", "category", "files", "size_bytes", "latest_modified_at"])
        writer.writeheader()
        writer.writerows(sorted(groups.values(), key=lambda row: (-row["size_bytes"], row["group"])))

    by_category: dict[str, dict[str, int]] = defaultdict(lambda: {"files": 0, "size_bytes": 0})
    for item in files:
        by_category[item["category"]]["files"] += 1
        by_category[item["category"]]["size_bytes"] += item["size_bytes"]
    summary = {
        "status": "read_only_no_move_no_delete",
        "remaining_candidate_files": len(files),
        "remaining_candidate_bytes": sum(item["size_bytes"] for item in files),
        "remaining_groups": len(groups),
        "by_category": dict(by_category),
        "empty_tree_roots": empty_roots,
        "empty_tree_root_count": len(empty_roots),
        "empty_leaf_directory_count": len(leaf_empty),
        "protected_roots_skipped": sorted(SKIP_ROOTS),
        "reparse_directories_skipped": True,
        "recommendation_boundary": "Empty trees are low risk. Remaining files require group-level review before archive or deletion.",
    }
    SUMMARY_PATH.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return summary


def main() -> None:
    if any(path.exists() for path in (SUMMARY_PATH, GROUPS_PATH, FILES_PATH)):
        raise FileExistsError("Stage-2 audit outputs already exist; refusing to overwrite them")
    files, empty_roots, leaf_empty = scan()
    print(json.dumps(write_outputs(files, empty_roots, leaf_empty), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
