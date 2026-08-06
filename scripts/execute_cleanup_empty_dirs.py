#!/usr/bin/env python3
"""Remove only currently empty directory trees outside protected areas."""

from __future__ import annotations

import argparse
import json
import os
from collections import Counter, defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
AUDIT_DIR = ROOT / "outputs" / "019fc022-272b-7ab1-8343-93a3a0265e58" / "project_cleanup_audit_v1"
PLAN_PATH = AUDIT_DIR / "post_archive_empty_dir_plan.json"
RESULT_PATH = AUDIT_DIR / "post_archive_empty_dir_summary.json"
SKIP_ROOTS = {
    ".git", ".venv", ".cache", ".agents", ".codex", "archive",
    "career-starmap-agent-jd-data-acquisition",
}
PROTECTED_PREFIXES = (
    "data/raw/", "data/processed/cross_year_2022_2026_final/",
    "data/dictionaries/versions/main_pipeline_candidate_v1/", "outputs/full_2022_2026/",
    "outputs/019fc022-272b-7ab1-8343-93a3a0265e58/latest_gold_200_v20260802/",
    "outputs/019fc022-272b-7ab1-8343-93a3a0265e58/latest_gold_200_v20260802_freeze2/",
    "outputs/019fc022-272b-7ab1-8343-93a3a0265e58/main_pipeline_candidate_v1_smoke/",
    "outputs/019fc022-272b-7ab1-8343-93a3a0265e58/project_cleanup_audit_v1/",
    "data/raw-out/year_dedup_output/test/skill_pool_output/outputs/position_v14_fixed200_calibration_20260802/",
)


def is_reparse(path: Path) -> bool:
    return path.is_symlink() or bool(getattr(path, "is_junction", lambda: False)())


def protected(relative: str) -> bool:
    first = relative.split("/", 1)[0]
    value = relative.rstrip("/") + "/"
    return first in SKIP_ROOTS or any(value.startswith(prefix) for prefix in PROTECTED_PREFIXES)


def build_plan() -> list[str]:
    direct_files: Counter[str] = Counter()
    child_dirs: dict[str, set[str]] = defaultdict(set)
    blocked: set[str] = set()
    visited: set[str] = set()
    for current, directories, filenames in os.walk(ROOT, topdown=True, followlinks=False):
        current_path = Path(current)
        current_rel = "" if current_path == ROOT else current_path.relative_to(ROOT).as_posix()
        visited.add(current_rel)
        direct_files[current_rel] += len(filenames)
        kept = []
        for name in directories:
            child = current_path / name
            child_rel = child.relative_to(ROOT).as_posix()
            if protected(child_rel) or is_reparse(child):
                blocked.add(current_rel)
                continue
            kept.append(name)
            child_dirs[current_rel].add(child_rel)
        directories[:] = kept
    removable: set[str] = set()
    for directory in sorted(visited, key=lambda value: value.count("/"), reverse=True):
        if not directory or directory in blocked or direct_files[directory]:
            continue
        if all(child in removable for child in child_dirs[directory]):
            removable.add(directory)
    plan = sorted(removable, key=lambda value: value.count("/"), reverse=True)
    for relative in plan:
        path = ROOT / relative
        if is_reparse(path) or not path.resolve(strict=True).is_relative_to(ROOT.resolve()):
            raise ValueError(f"Unsafe directory: {relative}")
    return plan


def execute(plan: list[str]) -> dict[str, object]:
    if PLAN_PATH.exists() or RESULT_PATH.exists():
        raise FileExistsError("Empty-directory plan or result already exists; refusing overwrite")
    PLAN_PATH.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    removed = 0
    failures = []
    for relative in plan:
        try:
            (ROOT / relative).rmdir()
            removed += 1
        except Exception as exc:
            failures.append({"path": relative, "error": repr(exc)})
    result = {
        "status": "completed" if not failures else "completed_with_failures",
        "planned_directories": len(plan), "removed_directories": removed,
        "failure_count": len(failures), "failures": failures,
        "policy": "non-recursive rmdir; directories containing any entry cannot be removed",
    }
    RESULT_PATH.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    plan = build_plan()
    if not args.execute:
        print(json.dumps({"status": "preflight", "directory_count": len(plan)}, ensure_ascii=False, indent=2))
        return
    print(json.dumps(execute(plan), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
