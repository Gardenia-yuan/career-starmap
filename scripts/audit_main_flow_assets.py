#!/usr/bin/env python3
"""Read-only audit of live code, configs, and dictionary version roles."""

from __future__ import annotations

import ast
import csv
import json
from collections import Counter, defaultdict, deque
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
AUDIT_DIR = ROOT / "outputs" / "019fc022-272b-7ab1-8343-93a3a0265e58" / "project_cleanup_audit_v1"
ASSET_CSV = AUDIT_DIR / "main_flow_asset_audit_v3.csv"
DICT_CSV = AUDIT_DIR / "dictionary_version_audit_v3.csv"
SUMMARY_JSON = AUDIT_DIR / "main_flow_reachability_audit_v3.json"
REPORT_MD = AUDIT_DIR / "主流程与历史资产审计V3.md"

MAIN_ENTRY = "src/pipeline/jd_structured_main.py"
DYNAMIC_MAIN_ROOTS = {
    "src/discovery/new_job_discovery.py",
    "src/analytics/job_ability_evolution.py",
}
PRODUCTION_COMPATIBILITY = {
    "src/common/dictionary_paths.py",
    "archive/source_workflows/dictionary_bootstrap/iterative_dictionary_bootstrap.py",
    "src/preprocessing/prepare_cross_year_data.py",
    "scripts/run_cross_year_rule_first.cmd",
    "scripts/run_cross_year_rule_first.ps1",
    "scripts/run_dictionary_iteration.cmd",
}
DOWNSTREAM_MANUAL = {
    "src/discovery/apply_definition_collision_guardrail.py",
    "src/discovery/consolidate_role_definitions.py",
    "src/discovery/llm_workflow.py",
    "src/discovery/merge_dual_model_decisions.py",
    "src/discovery/run_guarded_llm_tasks.py",
    "src/discovery/validate_role_definitions.py",
    "src/analytics/job_heat_metrics.py",
    "src/analytics/skill_trend_metrics.py",
}
CLEANUP_TOOLS = {
    "scripts/audit_cleanup_stage2.py", "scripts/audit_project_cleanup.py",
    "scripts/audit_main_flow_assets.py", "scripts/execute_cleanup_archive.py",
    "scripts/execute_cleanup_delete_low_risk.py", "scripts/execute_cleanup_empty_dirs.py",
    "scripts/execute_cleanup_stage2_archive.py", "scripts/execute_cleanup_stage2_low_risk.py",
    "scripts/plan_cleanup_deletion.py",
}
HISTORICAL_MARKERS = (
    "v4", "v5_1", "v5_2", "v5_3", "v5.1", "v5.2", "v5.3",
    "blind", "newtest", "supplement", "masked", "mask_backtest",
)
REFERENCE_NOISE_PREFIXES = (
    "scripts/audit_", "scripts/execute_cleanup_", "scripts/plan_cleanup_",
    "docs/project_docs/archive/",
)


def relative(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def module_name(path: Path) -> str:
    rel = path.relative_to(ROOT / "src").with_suffix("")
    parts = list(rel.parts)
    if parts[-1] == "__init__":
        parts.pop()
    return ".".join(parts)


def local_import_graph(src_files: list[Path]) -> dict[str, set[str]]:
    module_to_path = {module_name(path): relative(path) for path in src_files}
    graph: dict[str, set[str]] = defaultdict(set)
    for path in src_files:
        source_rel = relative(path)
        try:
            tree = ast.parse(path.read_text(encoding="utf-8-sig"))
        except (SyntaxError, UnicodeDecodeError):
            continue
        current_module = module_name(path)
        current_package = current_module.rsplit(".", 1)[0] if "." in current_module else ""
        for node in ast.walk(tree):
            names: list[str] = []
            if isinstance(node, ast.Import):
                names.extend(alias.name for alias in node.names)
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ""
                if node.level:
                    package_parts = current_package.split(".") if current_package else []
                    prefix = package_parts[: max(0, len(package_parts) - node.level + 1)]
                    base = ".".join(prefix + ([base] if base else []))
                names.append(base)
                names.extend(f"{base}.{alias.name}".strip(".") for alias in node.names)
            for name in names:
                candidate = name
                while candidate:
                    if candidate in module_to_path:
                        graph[source_rel].add(module_to_path[candidate])
                        break
                    candidate = candidate.rsplit(".", 1)[0] if "." in candidate else ""
    return graph


def reachable(graph: dict[str, set[str]]) -> set[str]:
    seen = set()
    queue = deque([MAIN_ENTRY, *sorted(DYNAMIC_MAIN_ROOTS)])
    while queue:
        item = queue.popleft()
        if item in seen:
            continue
        seen.add(item)
        queue.extend(sorted(graph.get(item, set()) - seen))
    return seen


def live_texts() -> dict[str, str]:
    roots = [ROOT / name for name in ("src", "scripts", "config", "docs", "tests")]
    paths = [ROOT / "README.md", ROOT / "data" / "dictionaries" / "registry.json"]
    for base in roots:
        if not base.exists():
            continue
        paths.extend(path for path in base.rglob("*") if path.is_file() and "__pycache__" not in path.parts)
    result = {}
    for path in paths:
        try:
            result[relative(path)] = path.read_text(encoding="utf-8-sig")
        except (UnicodeDecodeError, OSError):
            pass
    return result


def reference_count(asset: str, texts: dict[str, str]) -> tuple[int, list[str]]:
    basename = Path(asset).name
    hits = []
    for path, text in texts.items():
        if path == asset:
            continue
        if path.startswith(REFERENCE_NOISE_PREFIXES):
            continue
        if asset in text or basename in text:
            hits.append(path)
    return len(hits), sorted(hits)[:8]


def classify_asset(path: str, active: set[str]) -> tuple[str, str, str]:
    lower = path.casefold()
    if "__pycache__" in lower or lower.endswith((".pyc", ".pyo")):
        return "generated_cache", "运行自动生成", "删除"
    if path in active:
        return "candidate_main_runtime", "由候选主入口静态导入或作为下游子进程调用", "保留并纳入正式化"
    if path == "src/common/__init__.py":
        return "candidate_main_runtime", "common.data_isolation 的包初始化文件", "保留并纳入正式化"
    if path == "src/pipeline/__init__.py":
        return "candidate_main_maintenance", "候选主流程包初始化文件", "保留"
    if path == "src/common/deepseek_client.py":
        return "dictionary_maintenance", "字典维护与岗位审核共享的模型调用组件", "保留并统一调用入口"
    if path == "scripts/build_main_pipeline_candidate_assets.py":
        return "candidate_main_maintenance", "构建候选主流程冻结资产", "保留"
    if path in PRODUCTION_COMPATIBILITY:
        return "production_compatibility_required", "当前 registry 的 production/formal 仍指向 v3_frozen", "切换生产别名前不得归档"
    if path in DOWNSTREAM_MANUAL:
        return "downstream_extension_not_wired", "属于岗位发现后续环节，但当前主入口未自动调用", "评估是否接入后再处理"
    if path in CLEANUP_TOOLS:
        return "project_maintenance_tool", "项目整理、审计与可逆归档工具", "本轮整理完成后集中归档工具"
    if path.startswith("tools/evaluation/"):
        return "evaluation_maintenance", "评估与审计代码，不属于线上运行", "保留精简后的基准入口，其余归档"
    if path.startswith("tools/visualization/"):
        return "analysis_maintenance", "分析展示工具，不属于主运行链", "保留或移入 tools"
    if path.startswith("src/preprocessing/"):
        if any(marker in lower for marker in HISTORICAL_MARKERS):
            return "historical_version_workflow", "服务旧候选版本或旧验证阶段", "确认无引用后归档"
        return "dictionary_maintenance", "字典构建、候选审核或数据准备", "整理为统一字典维护流程"
    if path.startswith("scripts/"):
        if any(marker in lower for marker in HISTORICAL_MARKERS):
            return "historical_runner", "服务旧候选版本或旧评估输出", "确认无引用后归档"
        return "operations_maintenance", "手工运行、数据准备或审核入口", "保留有效入口并统一命名"
    if path.startswith("config/"):
        if path == "config/main_pipeline_candidate_v1.json":
            return "candidate_main_config", "候选主入口默认配置", "保留并在正式化时改名冻结"
        if any(marker in lower for marker in HISTORICAL_MARKERS):
            return "historical_candidate_config", "服务旧候选提取流程", "随对应流程归档"
        return "shared_maintenance_config", "LLM或开放技能维护配置", "保留"
    return "review_required", "未命中自动分类规则", "人工复核"


def audit_assets() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    src_files = sorted(path for path in (ROOT / "src").rglob("*.py") if "__pycache__" not in path.parts)
    script_files = sorted(path for path in (ROOT / "scripts").iterdir() if path.is_file())
    config_files = sorted(path for path in (ROOT / "config").iterdir() if path.is_file())
    graph = local_import_graph(src_files)
    active = reachable(graph)
    texts = live_texts()
    rows = []
    for path in [*src_files, *script_files, *config_files]:
        rel = relative(path)
        category, basis, action = classify_asset(rel, active)
        count, refs = reference_count(rel, texts)
        rows.append({
            "path": rel, "asset_type": rel.split("/", 1)[0], "classification": category,
            "basis": basis, "live_reference_count": count,
            "sample_references": " | ".join(refs), "recommendation": action,
        })
    summary = {
        "main_entry": MAIN_ENTRY,
        "dynamic_main_roots": sorted(DYNAMIC_MAIN_ROOTS),
        "candidate_runtime_reachable": sorted(active),
        "import_edges": {key: sorted(value) for key, value in sorted(graph.items()) if value},
        "asset_counts_by_class": dict(Counter(row["classification"] for row in rows)),
    }
    return rows, summary


def registry_roles(registry: dict[str, Any]) -> dict[str, list[str]]:
    roles: dict[str, list[str]] = defaultdict(list)
    for alias, version in registry.get("aliases", {}).items():
        roles[version].append(alias)
    return roles


def dictionary_reference_count(version: str, texts: dict[str, str]) -> tuple[int, list[str]]:
    hits = sorted(
        path for path, text in texts.items()
        if version in text
        and path != "data/dictionaries/registry.json"
        and not path.startswith(REFERENCE_NOISE_PREFIXES)
    )
    return len(hits), hits[:10]


def audit_dictionaries() -> list[dict[str, Any]]:
    registry = json.loads((ROOT / "data" / "dictionaries" / "registry.json").read_text(encoding="utf-8-sig"))
    roles = registry_roles(registry)
    texts = live_texts()
    rows = []
    versions_root = ROOT / "data" / "dictionaries" / "versions"
    for directory in sorted(path for path in versions_root.iterdir() if path.is_dir()):
        version = directory.name
        files = [path for path in directory.rglob("*") if path.is_file()]
        registered = registry.get("versions", {}).get(version, {})
        aliases = roles.get(version, [])
        refs, samples = dictionary_reference_count(version, texts)
        if version == "main_pipeline_candidate_v1":
            classification = "candidate_main_bundle"
            action = "保留；正式化后成为单一运行资产入口"
        elif "production" in aliases or "formal" in aliases:
            classification = "current_production_formal"
            action = "必须保留，直到生产别名正式切换"
        elif version == "v5.3_candidate":
            classification = "registry_candidate_and_component_source"
            action = "保留；候选别名和主流程职责字典仍引用"
        elif version == "v5.4_candidate":
            classification = "candidate_component_source"
            action = "保留；主流程场景字典来源"
        elif version in {"v5MS", "v5.1_candidate", "v5.2_candidate"}:
            classification = "unregistered_required_candidate_lineage"
            action = "必须保留；先补全 registry 的 V5MS→V5.1→V5.2→V5.3 继承链"
        elif registered or aliases:
            classification = "registered_version_lineage"
            action = "暂不删除；registry 精简或外置版本历史后再归档"
        else:
            classification = "unregistered_candidate_lineage"
            action = "核对 manifest 继承关系后可归档，不建议删除"
        rows.append({
            "version": version, "classification": classification,
            "registry_status": registered.get("status", "not_registered"),
            "registry_aliases": ",".join(sorted(aliases)),
            "parent": registered.get("parent", ""), "files": len(files),
            "size_bytes": sum(path.stat().st_size for path in files),
            "live_reference_count": refs, "sample_references": " | ".join(samples),
            "recommendation": action,
        })
    return rows


def write(rows: list[dict[str, Any]], dictionaries: list[dict[str, Any]], summary: dict[str, Any]) -> None:
    for path in (ASSET_CSV, DICT_CSV, SUMMARY_JSON, REPORT_MD):
        if path.exists():
            raise FileExistsError(f"Audit output already exists: {path}")
    with ASSET_CSV.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader(); writer.writerows(rows)
    with DICT_CSV.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(dictionaries[0]))
        writer.writeheader(); writer.writerows(dictionaries)
    summary["dictionary_counts_by_class"] = dict(Counter(row["classification"] for row in dictionaries))
    summary["integrity_findings"] = [
        "main_pipeline_candidate_v1 is not registered and remains candidate_not_production_frozen",
        "registry production/formal still point to v3_frozen",
        "v5.3_candidate manifest was seeded from v5.2_candidate, but registry records parent v4_pro_candidate",
        "v5MS, v5.1_candidate, and v5.2_candidate are required lineage versions missing from registry",
        "new-job LLM adjudication and definition-governance modules are not wired into the candidate main entry",
    ]
    summary["audit_mode"] = "read_only_no_move_no_delete"
    SUMMARY_JSON.write_text(json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    class_rows = "\n".join(
        f"| {name} | {count} |" for name, count in sorted(summary["asset_counts_by_class"].items())
    )
    dict_rows = "\n".join(
        f"| {row['version']} | {row['classification']} | {row['registry_aliases'] or '-'} | {row['files']} | {row['size_bytes']/1024/1024:.2f} MB | {row['recommendation']} |"
        for row in dictionaries
    )
    report = f"""# 主流程、维护工具与历史资产审计 V3

本审计只读取 `src`、`scripts`、`config`、测试引用、文档引用和字典 registry；没有移动或删除任何文件。

## 核心结论

- 新入口仍是候选主流程，不是 registry 中的正式生产版本。
- registry 的 `production` 与 `formal` 仍指向 `v3_frozen`，因此旧生产兼容链暂不能归档。
- 候选主入口静态/动态可达源码共 {len(summary['candidate_runtime_reachable'])} 个。
- 新岗位发现的后续 LLM 审核和定义治理代码尚未接入主入口，应先决定是否纳入正式流程。
- V5.3 的实际生成链是 `v4_pro_candidate → v5MS → v5.1_candidate → v5.2_candidate → v5.3_candidate`，但 registry 缺少中间三版且父版本记录不一致。

## 代码与配置分类

| 分类 | 文件数 |
|---|---:|
{class_rows}

## 字典版本

| 版本 | 分类 | registry 别名 | 文件数 | 大小 | 建议 |
|---|---|---|---:|---:|---|
{dict_rows}

## 执行边界

1. 当前可以直接删除的只有运行缓存；源码和字典版本本轮均不建议直接删除。
2. 先将候选主流程正式化，并明确是否切换 `production/formal`，再处理旧生产链。
3. 评估代码优先保留少量统一入口，其余按版本整体归档，不能散文件删除。
4. 未注册候选字典可归档但不建议删除，必须保留 manifest 与生成链证据。
"""
    REPORT_MD.write_text(report, encoding="utf-8")


def main() -> None:
    rows, summary = audit_assets()
    dictionaries = audit_dictionaries()
    write(rows, dictionaries, summary)
    print(json.dumps({
        "status": "completed_read_only", "asset_files": len(rows),
        "dictionary_versions": len(dictionaries),
        "candidate_runtime_reachable": len(summary["candidate_runtime_reachable"]),
        "asset_counts_by_class": summary["asset_counts_by_class"],
        "dictionary_counts_by_class": summary["dictionary_counts_by_class"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
