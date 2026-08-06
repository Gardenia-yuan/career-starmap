#!/usr/bin/env python3
"""Create a read-only cleanup inventory for the whole project.

The script never moves or deletes project files.  It skips protected/system
directories entirely and hashes only same-size files, which keeps the audit
bounded even when raw data files are large.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
SKIP_ROOTS = {
    ".git",
    ".venv",
    ".cache",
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
    "data/raw-out/year_dedup_output/test/skill_pool_output/outputs/position_v14_fixed200_calibration_20260802/",
)
PROTECTED_FILES = {
    "config/main_pipeline_candidate_v1.json",
    "docs/main_pipeline_candidate_v1.md",
    "scripts/build_main_pipeline_candidate_assets.py",
    "scripts/audit_project_cleanup.py",
    "src/pipeline/__init__.py",
    "src/pipeline/jd_structured_main.py",
    "tests/test_main_pipeline_candidate.py",
}
TEMP_SUFFIXES = (
    ".xlsx.inspect.ndjson",
    ".inspect.ndjson",
    ".pyc",
    ".pyo",
    ".tmp",
)
MIN_EXACT_DUPLICATE_SIZE = 1024 * 1024


def relative(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fast_fingerprint(path: Path, size: int) -> str:
    """Cheap prefilter; a full SHA256 still decides exact duplication."""
    digest = hashlib.blake2b(digest_size=16)
    with path.open("rb") as handle:
        if size <= 131072:
            digest.update(handle.read())
        else:
            digest.update(handle.read(65536))
            handle.seek(-65536, 2)
            digest.update(handle.read(65536))
    return digest.hexdigest()


def classify(rel: str, size: int) -> tuple[str, str]:
    lower = rel.casefold()
    if rel in PROTECTED_FILES or rel.startswith(PROTECTED_PREFIXES):
        return "禁止操作", "用户明确保留或当前正式候选主流程/冻结基线"
    if any(marker in lower for marker in ("/node_modules/", "/site-packages/", "/.venv_", "/.venv/")):
        return "可删除候选", "实验目录内的依赖副本，可由依赖清单重新安装"
    if "/__pycache__/" in lower or lower.startswith("__pycache__/"):
        return "可删除候选", "Python运行缓存，可自动重建"
    if lower.endswith(TEMP_SUFFIXES) or "/.pytest_cache/" in lower:
        return "可删除候选", "检查或运行产生的临时文件，可自动重建"
    if lower.startswith("tmp/") or "/tmp/" in lower:
        return "可删除候选", "临时工作目录内容，执行前仍需逐项确认"
    if "/cache/" in lower or lower.endswith((".stdout.log", ".stderr.log")):
        return "可删除候选", "实验缓存或运行日志，可再生但可能节省重算时间"
    if lower.startswith("archive/"):
        return "保留", "已经处于归档区，本轮不重复移动"
    if lower.startswith("data/raw-out/"):
        return "建议归档", "历史实验、评测和中间产物；已选主流程资产另有正式副本"
    if lower.startswith("outputs/"):
        return "建议归档", "非当前交付的历史运行输出"
    if lower.startswith("handoff_jd_normalization/"):
        return "建议归档-需复核", "独立交接副本，与当前src存在较多重复代码"
    if lower.startswith(("src/", "tests/", "config/", "docs/", "scripts/", "data/dictionaries/", "data/evaluation/")):
        return "保留", "当前代码、配置、文档、字典或评测基线"
    if "/preview_" in lower and lower.endswith(".png"):
        return "建议归档", "实验预览图，不建议直接删除"
    return "保留-需复核", "未命中自动规则，保持原位等待人工判断"


def scan(output_dir: Path) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for current, directories, filenames in os.walk(ROOT, topdown=True):
        current_path = Path(current)
        directories[:] = [
            name for name in directories
            if not (
                (current_path == ROOT and name in SKIP_ROOTS)
                or (current_path / name).is_relative_to(output_dir)
            )
        ]
        for filename in filenames:
            path = current_path / filename
            if path.is_relative_to(output_dir):
                continue
            rel = relative(path)
            size = path.stat().st_size
            category, reason = classify(rel, size)
            rows.append({
                "path": rel,
                "size_bytes": size,
                "category": category,
                "reason": reason,
                "sha256": "",
                "duplicate_group": "",
                "canonical_copy": "",
                "duplicate_action": "",
            })
    return rows


def attach_duplicates(rows: list[dict[str, Any]]) -> dict[str, Any]:
    by_size: dict[int, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        if row["size_bytes"] >= MIN_EXACT_DUPLICATE_SIZE:
            by_size[row["size_bytes"]].append(row)
    by_fingerprint: dict[tuple[int, str], list[dict[str, Any]]] = defaultdict(list)
    hashed_files = 0
    for size, same_size in by_size.items():
        if len(same_size) < 2:
            continue
        for row in same_size:
            fingerprint = fast_fingerprint(ROOT / row["path"], size)
            by_fingerprint[(size, fingerprint)].append(row)
    by_hash: dict[tuple[int, str], list[dict[str, Any]]] = defaultdict(list)
    for (size, _), likely_same in by_fingerprint.items():
        if len(likely_same) < 2:
            continue
        for row in likely_same:
            digest = sha256(ROOT / row["path"])
            row["sha256"] = digest
            by_hash[(size, digest)].append(row)
            hashed_files += 1
    groups = []
    rank = {"禁止操作": 0, "保留": 1, "保留-需复核": 2, "建议归档-需复核": 3, "建议归档": 4, "可删除候选": 5}
    reclaimable = 0
    for index, ((size, digest), group) in enumerate(
        sorted((item for item in by_hash.items() if len(item[1]) > 1), key=lambda item: (-item[0][0], item[0][1])),
        start=1,
    ):
        group_id = f"DUP_{index:05d}"
        canonical = min(group, key=lambda row: (rank.get(row["category"], 9), len(row["path"]), row["path"]))
        reclaimable += size * (len(group) - 1)
        for row in group:
            row["duplicate_group"] = group_id
            row["canonical_copy"] = canonical["path"]
            row["duplicate_action"] = "保留规范副本" if row is canonical else "重复副本候选-需确认"
        groups.append({
            "group_id": group_id,
            "size_bytes_each": size,
            "copy_count": len(group),
            "sha256": digest,
            "canonical_copy": canonical["path"],
            "other_copies": [row["path"] for row in group if row is not canonical],
        })
    return {
        "hashed_same_size_files": hashed_files,
        "exact_duplicate_groups": len(groups),
        "exact_duplicate_extra_copies": sum(group["copy_count"] - 1 for group in groups),
        "maximum_reclaimable_bytes_if_all_extra_copies_removed": reclaimable,
        "groups": groups,
    }


def write_outputs(output_dir: Path, rows: list[dict[str, Any]], duplicates: dict[str, Any]) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    rows.sort(key=lambda row: (row["category"], -row["size_bytes"], row["path"]))
    fields = ["path", "size_bytes", "category", "reason", "sha256", "duplicate_group", "canonical_copy", "duplicate_action"]
    with (output_dir / "project_cleanup_inventory.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)
    summary_by_category = defaultdict(lambda: {"files": 0, "size_bytes": 0})
    summary_by_top = defaultdict(lambda: {"files": 0, "size_bytes": 0})
    for row in rows:
        summary_by_category[row["category"]]["files"] += 1
        summary_by_category[row["category"]]["size_bytes"] += row["size_bytes"]
        top = row["path"].split("/", 1)[0]
        summary_by_top[top]["files"] += 1
        summary_by_top[top]["size_bytes"] += row["size_bytes"]
    summary = {
        "audit_mode": "read_only_no_move_no_delete",
        "workspace": str(ROOT),
        "scanned_file_count": len(rows),
        "scanned_size_bytes": sum(row["size_bytes"] for row in rows),
        "skipped_roots": sorted(SKIP_ROOTS),
        "protected_note": "career-starmap-agent-jd-data-acquisition was not traversed; position V1.4 and current main-flow assets are classified as forbidden to operate.",
        "by_category": dict(summary_by_category),
        "by_top_level": dict(summary_by_top),
        "duplicates": {key: value for key, value in duplicates.items() if key != "groups"},
        "exact_duplicate_minimum_size_bytes": MIN_EXACT_DUPLICATE_SIZE,
    }
    (output_dir / "project_cleanup_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (output_dir / "exact_duplicate_groups.json").write_text(json.dumps(duplicates["groups"], ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    category_lines = [
        f"| {name} | {value['files']} | {value['size_bytes'] / 1024 / 1024:.2f} MB |"
        for name, value in sorted(summary_by_category.items())
    ]
    report = f"""# ChallengeCup_TalentGraph2026 项目整理只读审计 V1

本报告只做清点与空间估算，没有移动、归档或删除任何项目文件。

## 扫描边界

- 已扫描文件：{len(rows)} 个，合计 {summary['scanned_size_bytes'] / 1024 / 1024 / 1024:.2f} GB；
- 完全跳过：`.git`、`.venv`、`.cache`、`career-starmap-agent-jd-data-acquisition`；
- 明确禁止操作：岗位V1.4、当前候选主流程、冻结测试集V1/V2、原始业务数据；
- ≥1MB精确重复文件：{duplicates['exact_duplicate_groups']} 组，额外副本 {duplicates['exact_duplicate_extra_copies']} 个；
- 理论最大可回收：{duplicates['maximum_reclaimable_bytes_if_all_extra_copies_removed'] / 1024 / 1024:.2f} MB。该数字不是自动删除建议。
- 小于1MB的文件仍进入分类清单，但不逐个计算重复哈希，避免审计成本高于可回收空间。

## 四类结果

| 分类 | 文件数 | 大小 |
|---|---:|---:|
{chr(10).join(category_lines)}

## 执行建议

1. 先确认“建议归档”和“建议归档-需复核”；归档只移动，不删除。
2. 再单独审核“可删除候选”，优先处理运行缓存、检查文件和临时目录。
3. 精确重复副本必须保留清单指定的规范副本，且不得触碰“禁止操作”项。
4. 每批操作后运行候选主流程的合成测试，不运行200条或全量数据。
"""
    (output_dir / "项目整理只读审计V1.md").write_text(report, encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="项目整理只读审计")
    parser.add_argument("--output-dir", required=True)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    output_dir = Path(args.output_dir).resolve()
    if not output_dir.is_relative_to(ROOT):
        raise ValueError("输出目录必须位于项目内")
    rows = scan(output_dir)
    duplicates = attach_duplicates(rows)
    write_outputs(output_dir, rows, duplicates)
    print(json.dumps({
        "output_dir": str(output_dir),
        "files": len(rows),
        "duplicates": {key: value for key, value in duplicates.items() if key != "groups"},
        "category_counts": dict(Counter(row["category"] for row in rows)),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
