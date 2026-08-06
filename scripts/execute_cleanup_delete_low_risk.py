#!/usr/bin/env python3
"""Delete only the reviewed, reproducible low-risk cleanup candidates.

Dry-run is the default.  The executor refuses protected paths, symlinks,
junctions and anything resolving outside the project workspace.  It deletes
files only; directories are deliberately left in place for a later review.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
from collections import Counter
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
AUDIT_DIR = (
    ROOT / "outputs" / "019fc022-272b-7ab1-8343-93a3a0265e58"
    / "project_cleanup_audit_v1"
)
DEFAULT_INVENTORY = AUDIT_DIR / "project_cleanup_inventory.csv"
DEFAULT_PLAN = AUDIT_DIR / "low_risk_delete_plan.jsonl"
DEFAULT_SUMMARY = AUDIT_DIR / "low_risk_delete_summary.json"
PROTECTED_ROOTS = {
    ".git", ".venv", ".cache", "career-starmap-agent-jd-data-acquisition",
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
    "data/raw-out/year_dedup_output/test/skill_pool_output/outputs/position_v14_fixed200_calibration_20260802/",
)
LOW_RISK_MARKERS = (
    "/node_modules/",
    "/site-packages/",
    "/__pycache__/",
    "/.pytest_cache/",
    "/.venv_",
    "/.venv/",
    "/cache/",
)
LOW_RISK_SUFFIXES = (
    ".pyc",
    ".pyo",
    ".inspect.ndjson",
    ".xlsx.inspect.ndjson",
    ".stdout.log",
    ".stderr.log",
)


def is_low_risk(rel: str) -> tuple[bool, str]:
    lower = "/" + rel.casefold().lstrip("/")
    if any(marker in lower for marker in LOW_RISK_MARKERS):
        return True, "reproducible_dependency_or_cache"
    if lower.endswith(LOW_RISK_SUFFIXES):
        return True, "reproducible_runtime_or_inspection_file"
    return False, ""


def has_reparse_ancestor(path: Path, root: Path, cache: dict[Path, bool]) -> bool:
    current = path.parent
    chain = []
    while current != root and current.is_relative_to(root):
        if current in cache:
            result = cache[current]
            for item in chain:
                cache[item] = result
            return result
        chain.append(current)
        is_junction = bool(getattr(current, "is_junction", lambda: False)())
        if current.is_symlink() or is_junction:
            for item in chain:
                cache[item] = True
            return True
        current = current.parent
    for item in chain:
        cache[item] = False
    return False


def build_plan(inventory: Path) -> dict[str, Any]:
    root = ROOT.resolve()
    selected = []
    blocked = []
    missing = []
    reparse_cache: dict[Path, bool] = {}
    with inventory.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            if row["category"] != "可删除候选":
                continue
            rel = row["path"].replace("\\", "/")
            eligible, basis = is_low_risk(rel)
            if not eligible:
                continue
            first = rel.split("/", 1)[0]
            if first in PROTECTED_ROOTS or rel.startswith(PROTECTED_PREFIXES):
                blocked.append({"path": rel, "reason": "protected_path"})
                continue
            lexical = root / Path(rel)
            if not lexical.exists():
                missing.append(rel)
                continue
            if not lexical.is_file() or lexical.is_symlink():
                blocked.append({"path": rel, "reason": "not_regular_file_or_symlink"})
                continue
            if has_reparse_ancestor(lexical, root, reparse_cache):
                blocked.append({"path": rel, "reason": "reparse_ancestor"})
                continue
            resolved = lexical.resolve(strict=True)
            if not resolved.is_relative_to(root):
                blocked.append({"path": rel, "reason": "resolves_outside_workspace"})
                continue
            actual_size = lexical.stat().st_size
            expected_size = int(row["size_bytes"])
            if actual_size != expected_size:
                blocked.append({"path": rel, "reason": "size_changed_since_audit"})
                continue
            selected.append({
                "path": rel,
                "absolute_path": str(lexical),
                "size_bytes": actual_size,
                "selection_basis": basis,
                "audit_sha256": row.get("sha256") or "",
            })
    top_level = Counter(item["path"].split("/", 1)[0] for item in selected)
    basis_counts = Counter(item["selection_basis"] for item in selected)
    top_level_bytes = Counter()
    prefix_counts = Counter()
    prefix_bytes = Counter()
    for item in selected:
        parts = item["path"].split("/")
        top_level_bytes[parts[0]] += item["size_bytes"]
        prefix = "/".join(parts[:5])
        prefix_counts[prefix] += 1
        prefix_bytes[prefix] += item["size_bytes"]
    largest_prefixes = [
        {"prefix": prefix, "count": prefix_counts[prefix], "bytes": size}
        for prefix, size in prefix_bytes.most_common(20)
    ]
    return {
        "status": "preflight",
        "inventory": str(inventory.resolve()),
        "selected_count": len(selected),
        "selected_bytes": sum(item["size_bytes"] for item in selected),
        "blocked_count": len(blocked),
        "missing_count": len(missing),
        "selected_by_top_level": dict(sorted(top_level.items())),
        "selected_bytes_by_top_level": dict(sorted(top_level_bytes.items())),
        "selected_by_basis": dict(sorted(basis_counts.items())),
        "largest_selected_prefixes": largest_prefixes,
        "selected": selected,
        "blocked": blocked,
        "missing": missing,
    }


def execute(plan: dict[str, Any], plan_path: Path, summary_path: Path) -> dict[str, Any]:
    if plan_path.exists() or summary_path.exists():
        raise FileExistsError("删除计划或结果文件已存在，拒绝覆盖")
    with plan_path.open("x", encoding="utf-8", newline="\n") as handle:
        for item in plan["selected"]:
            handle.write(json.dumps(item, ensure_ascii=False, separators=(",", ":")) + "\n")
    deleted = 0
    deleted_bytes = 0
    failures = []
    for item in plan["selected"]:
        path = Path(item["absolute_path"])
        try:
            path.unlink()
            if path.exists():
                raise RuntimeError("file_still_exists")
            deleted += 1
            deleted_bytes += item["size_bytes"]
        except Exception as exc:  # preserve a complete failure ledger
            failures.append({"path": item["path"], "error": repr(exc)})
    result = {
        "status": "completed" if not failures else "completed_with_failures",
        "recoverability": "dependencies_and_caches_are_reproducible; file contents were not quarantined",
        "selected_count": plan["selected_count"],
        "deleted_count": deleted,
        "selected_bytes": plan["selected_bytes"],
        "deleted_bytes": deleted_bytes,
        "blocked_count": plan["blocked_count"],
        "missing_count": plan["missing_count"],
        "failure_count": len(failures),
        "failures": failures,
        "plan": str(plan_path),
        "directories_removed": 0,
    }
    summary_path.write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return result


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="执行低风险可再生文件删除")
    parser.add_argument("--inventory", default=str(DEFAULT_INVENTORY))
    parser.add_argument("--plan", default=str(DEFAULT_PLAN))
    parser.add_argument("--summary", default=str(DEFAULT_SUMMARY))
    parser.add_argument("--execute", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    plan = build_plan(Path(args.inventory))
    public = {key: value for key, value in plan.items() if key not in {"selected", "blocked", "missing"}}
    if not args.execute:
        print(json.dumps({**public, "status": "preflight_passed_no_changes"}, ensure_ascii=False, indent=2))
        return
    print(json.dumps(execute(plan, Path(args.plan), Path(args.summary)), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
