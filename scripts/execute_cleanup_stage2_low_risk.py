#!/usr/bin/env python3
"""Delete the reviewed uv dependency cache and verified empty directories only."""

from __future__ import annotations

import argparse
import csv
import json
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
AUDIT_DIR = (
    ROOT / "outputs" / "019fc022-272b-7ab1-8343-93a3a0265e58"
    / "project_cleanup_audit_v1"
)
FILES_AUDIT = AUDIT_DIR / "stage2_remaining_files.csv"
SUMMARY_AUDIT = AUDIT_DIR / "stage2_remaining_audit.json"
PLAN_PATH = AUDIT_DIR / "stage2_low_risk_delete_plan.json"
RESULT_PATH = AUDIT_DIR / "stage2_low_risk_delete_summary.json"
CACHE_REL = "data/raw-out/year_dedup_output/test/skill_pool_output/tmp/uv_cache_extract"
PROTECTED_FRAGMENTS = (
    "career-starmap-agent-jd-data-acquisition",
    "position_v14_fixed200_calibration_20260802",
    "main_pipeline_candidate_v1",
    "latest_gold_200_v20260802",
)


def is_reparse(path: Path) -> bool:
    return path.is_symlink() or bool(getattr(path, "is_junction", lambda: False)())


def validate_path(path: Path) -> Path:
    if is_reparse(path):
        raise ValueError(f"Refusing reparse path: {path}")
    resolved = path.resolve(strict=True)
    if not resolved.is_relative_to(ROOT.resolve()):
        raise ValueError(f"Path resolves outside workspace: {path}")
    relative = resolved.relative_to(ROOT.resolve()).as_posix()
    if any(fragment in relative for fragment in PROTECTED_FRAGMENTS):
        raise ValueError(f"Refusing protected path: {relative}")
    return resolved


def collect_empty_tree(root: Path) -> list[Path]:
    root = validate_path(root)
    directories = []
    for item in root.rglob("*"):
        if is_reparse(item):
            raise ValueError(f"Refusing tree containing reparse point: {item}")
        if item.is_file():
            raise ValueError(f"Tree is no longer empty: {item}")
        if item.is_dir():
            directories.append(item)
    directories.append(root)
    return sorted(directories, key=lambda path: len(path.parts), reverse=True)


def build_plan() -> dict[str, Any]:
    cache_root = validate_path(ROOT / CACHE_REL)
    files = []
    with FILES_AUDIT.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            if row["group"] != CACHE_REL:
                continue
            path = validate_path(ROOT / row["path"])
            if not path.is_file() or not path.is_relative_to(cache_root):
                raise ValueError(f"Unexpected cache candidate: {path}")
            size = path.stat().st_size
            if size != int(row["size_bytes"]):
                raise ValueError(f"Size changed since stage-2 audit: {path}")
            files.append({"path": row["path"], "size_bytes": size})

    audit = json.loads(SUMMARY_AUDIT.read_text(encoding="utf-8"))
    empty_dirs: list[Path] = []
    for relative in audit["empty_tree_roots"]:
        empty_dirs.extend(collect_empty_tree(ROOT / relative))

    cache_dirs = []
    for item in cache_root.rglob("*"):
        if is_reparse(item):
            raise ValueError(f"Cache contains reparse point: {item}")
        if item.is_dir():
            cache_dirs.append(item)
    cache_dirs.append(cache_root)
    all_dirs = {str(path): path for path in empty_dirs + cache_dirs}
    directories = [
        path.relative_to(ROOT.resolve()).as_posix()
        for path in sorted(all_dirs.values(), key=lambda value: len(value.parts), reverse=True)
    ]
    return {
        "status": "preflight",
        "file_count": len(files),
        "file_bytes": sum(item["size_bytes"] for item in files),
        "directory_count": len(directories),
        "files": files,
        "directories": directories,
    }


def execute(plan: dict[str, Any]) -> dict[str, Any]:
    if PLAN_PATH.exists() or RESULT_PATH.exists():
        raise FileExistsError("Stage-2 plan or result already exists; refusing overwrite")
    PLAN_PATH.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    deleted_files = 0
    deleted_bytes = 0
    removed_dirs = 0
    failures = []
    for item in plan["files"]:
        path = ROOT / item["path"]
        try:
            path.unlink()
            deleted_files += 1
            deleted_bytes += item["size_bytes"]
        except Exception as exc:
            failures.append({"path": item["path"], "error": repr(exc)})
    for relative in plan["directories"]:
        path = ROOT / relative
        try:
            path.rmdir()
            removed_dirs += 1
        except FileNotFoundError:
            pass
        except Exception as exc:
            failures.append({"path": relative, "error": repr(exc)})
    result = {
        "status": "completed" if not failures else "completed_with_failures",
        "deleted_files": deleted_files,
        "deleted_bytes": deleted_bytes,
        "removed_directories": removed_dirs,
        "failure_count": len(failures),
        "failures": failures,
        "scope": "uv_cache_extract plus verified empty directory trees only",
        "recoverability": "uv dependency cache is reproducible; empty directories contained no files",
    }
    RESULT_PATH.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    plan = build_plan()
    if not args.execute:
        print(json.dumps({key: value for key, value in plan.items() if key not in {"files", "directories"}}, ensure_ascii=False, indent=2))
        return
    print(json.dumps(execute(plan), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
