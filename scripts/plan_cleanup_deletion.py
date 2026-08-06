#!/usr/bin/env python3
"""Build deletion batches from cleanup audit V1 without deleting anything."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
from collections import defaultdict
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INVENTORY = (
    ROOT / "outputs" / "019fc022-272b-7ab1-8343-93a3a0265e58"
    / "project_cleanup_audit_v1" / "project_cleanup_inventory.csv"
)
DEFAULT_OUTPUT = (
    ROOT / "outputs" / "019fc022-272b-7ab1-8343-93a3a0265e58"
    / "project_cleanup_delete_plan_v1"
)
PROTECTED_ROOTS = {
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


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def path_has_reparse_ancestor(path: Path) -> bool:
    current = path.parent
    root = ROOT.resolve()
    while current != root and current.is_relative_to(root):
        if current.is_symlink() or (hasattr(os.path, "isjunction") and os.path.isjunction(current)):
            return True
        current = current.parent
    return False


def batch_for(rel: str) -> tuple[str, str] | None:
    lower = rel.casefold()
    name = Path(lower).name
    if any(marker in lower for marker in ("/node_modules/", "/site-packages/", "/.venv_", "/.venv/")):
        return "A1_实验依赖副本", "实验目录中的node_modules、site-packages或虚拟环境副本"
    if name.endswith((".xlsx.inspect.ndjson", ".inspect.ndjson")) or name in {
        "report_formula_errors.ndjson", "report_summary_inspect.ndjson",
        "blind_arbitration_inspect.ndjson", "blind_arbitration_formula_errors.ndjson",
    }:
        return "A2_检查中间文件", "表格检查、公式扫描或渲染检查中间文件"
    if "/__pycache__/" in lower or name.endswith((".pyc", ".pyo", ".tmp")):
        return "A3_运行临时文件", "Python缓存或临时文件"
    if lower.startswith("tmp/") or "/tmp/" in lower:
        return "A3_运行临时文件", "项目实验临时目录"
    if name.endswith((".stdout.log", ".stderr.log")):
        return "A4_运行日志", "可再生成的标准输出或错误日志"
    if "/cache/" in lower:
        return "B_模型与计算缓存", "可再生成但可能节省模型下载或向量重算时间"
    return None


def load_delete_candidates(inventory: Path) -> list[dict[str, str]]:
    with inventory.open("r", encoding="utf-8-sig", newline="") as handle:
        return [row for row in csv.DictReader(handle) if row["category"] == "可删除候选"]


def build_plan(inventory: Path) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    plan: list[dict[str, Any]] = []
    excluded: list[dict[str, Any]] = []
    root = ROOT.resolve()
    for row in load_delete_candidates(inventory):
        rel = row["path"].replace("\\", "/")
        classification = batch_for(rel)
        if not classification:
            excluded.append({"path": rel, "reason": "未命中低风险批次规则"})
            continue
        first = rel.split("/", 1)[0]
        if first in PROTECTED_ROOTS or rel.startswith(PROTECTED_PREFIXES):
            excluded.append({"path": rel, "reason": "保护范围"})
            continue
        lexical = root / Path(rel)
        if not lexical.exists():
            excluded.append({"path": rel, "reason": "文件已不存在（可能已归档）"})
            continue
        if not lexical.is_file() or lexical.is_symlink() or path_has_reparse_ancestor(lexical):
            excluded.append({"path": rel, "reason": "非普通文件或位于目录链接下"})
            continue
        resolved = lexical.resolve()
        if not resolved.is_relative_to(root):
            excluded.append({"path": rel, "reason": "解析后超出项目根目录"})
            continue
        size = resolved.stat().st_size
        if size != int(row["size_bytes"]):
            excluded.append({"path": rel, "reason": "文件大小相较审计清单已变化"})
            continue
        batch, reason = classification
        digest = row.get("sha256") or (sha256(resolved) if size >= 1024 * 1024 else "")
        plan.append({
            "batch": batch,
            "path": rel,
            "absolute_path": str(resolved),
            "size_bytes": size,
            "sha256": digest,
            "reason": reason,
        })
    return plan, excluded


def write_plan(output_dir: Path, plan: list[dict[str, Any]], excluded: list[dict[str, Any]]) -> dict[str, Any]:
    output_dir.mkdir(parents=True, exist_ok=True)
    fields = ["batch", "path", "absolute_path", "size_bytes", "sha256", "reason"]
    with (output_dir / "delete_candidates_current.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(sorted(plan, key=lambda row: (row["batch"], -row["size_bytes"], row["path"])))
    with (output_dir / "excluded_from_delete.json").open("w", encoding="utf-8") as handle:
        json.dump(excluded, handle, ensure_ascii=False, indent=2)
        handle.write("\n")
    by_batch = defaultdict(lambda: {"files": 0, "size_bytes": 0})
    for row in plan:
        by_batch[row["batch"]]["files"] += 1
        by_batch[row["batch"]]["size_bytes"] += row["size_bytes"]
    summary = {
        "status": "plan_only_no_files_deleted",
        "inventory": str(DEFAULT_INVENTORY),
        "candidate_files": len(plan),
        "candidate_bytes": sum(row["size_bytes"] for row in plan),
        "excluded_files": len(excluded),
        "by_batch": dict(by_batch),
        "execution_policy": {
            "batch_A": "lowest risk; delete only after explicit confirmation",
            "batch_B": "model/computation cache; requires a separate decision",
            "empty_directories": "not included; do not remove in deletion batch",
        },
    }
    (output_dir / "delete_plan_summary.json").write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    lines = [
        f"| {name} | {value['files']} | {value['size_bytes'] / 1024 / 1024:.2f} MB |"
        for name, value in sorted(by_batch.items())
    ]
    report = f"""# 项目低风险删除计划 V1

本计划没有删除任何文件。所有候选均重新验证为项目内普通文件，且不经过Junction或符号链接。

| 批次 | 文件数 | 预计释放 |
|---|---:|---:|
{chr(10).join(lines)}

## 推荐

- 推荐先执行A1—A4；这些是实验依赖副本、检查中间文件、临时文件和日志。
- B批次包含模型与计算缓存，删除后可能需要重新下载模型或计算向量，暂不推荐与A批次一起执行。
- 本计划不删除空目录，不触碰归档区、岗位V1.4、当前主流程、冻结测试集、正式成果或指定排除文件夹。
"""
    (output_dir / "低风险删除计划V1.md").write_text(report, encoding="utf-8")
    return summary


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="生成项目低风险删除计划")
    parser.add_argument("--inventory", default=str(DEFAULT_INVENTORY))
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT))
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    inventory = Path(args.inventory).resolve()
    output_dir = Path(args.output_dir).resolve()
    if not output_dir.is_relative_to(ROOT.resolve()):
        raise ValueError("输出目录必须位于项目内")
    plan, excluded = build_plan(inventory)
    summary = write_plan(output_dir, plan, excluded)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
