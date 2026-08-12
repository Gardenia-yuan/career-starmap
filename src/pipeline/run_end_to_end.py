#!/usr/bin/env python3
"""Run the JD-owned chain with an explicit precision or zero-LLM profile."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any, Iterable, Mapping
import unicodedata


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_PROFILES = ROOT / "config" / "end_to_end_profiles_v1.json"
MAIN_ENTRY = ROOT / "src" / "pipeline" / "jd_structured_main.py"
API_FLAGS = {
    "position": "--execute-position-api",
    "skill": "--execute-skill-api",
    "scenario": "--execute-scenario-api",
    "responsibility": "--execute-responsibility-api",
}
DOWNSTREAM_FLAGS = {
    "skill_trends": "--run-skill-trends",
    "job_heat": "--run-job-heat",
    "new_job_discovery": "--run-discovery",
    "job_ability_evolution": "--run-evolution",
}
EXPECTED_OUTPUTS = {
    "structured_jds": Path("structured_jds.jsonl"),
    "skill_trends": Path("skill_trends") / "jd_skill_metrics_2022_2026.json",
    "job_heat": Path("job_heat") / "岗位热度汇总.json",
    "new_job_discovery": Path("new_job_discovery") / "候选新岗位发现结果表.json",
    "new_job_governance_plan": Path("new_job_governance") / "governance_plan.json",
    "job_ability_evolution": Path("job_ability_evolution") / "岗位能力演化汇总.json",
}


def load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"配置必须是JSON对象：{path}")
    return value


def under_root(value: str | Path) -> Path:
    path = Path(value)
    return path.resolve() if path.is_absolute() else (ROOT / path).resolve()


def first(row: Mapping[str, Any], names: Iterable[str]) -> str:
    for name in names:
        value = str(row.get(name) or "").strip()
        if value:
            return value
    return ""


def digest(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def build_cross_year_smoke_export(
    raw_files: Iterable[str],
    per_year: int,
    output_path: Path,
) -> dict[str, Any]:
    """Create a jd-source-hub compatible offline export without network access."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    envelopes: list[dict[str, Any]] = []
    source_counts: dict[str, int] = {}
    for raw_name in raw_files:
        raw_path = under_root(raw_name)
        selected = 0
        with raw_path.open("r", encoding="utf-8-sig", newline="") as handle:
            for source_index, row in enumerate(csv.DictReader(handle), start=1):
                title = first(row, ["招聘岗位", "岗位名称", "职位名称"])
                description = first(row, ["职位描述", "岗位描述", "JD文本"])
                if not title or len(description) < 20:
                    continue
                company = first(row, ["企业名称", "公司名称"])
                year = first(row, ["招聘发布年份", "年份", "数据年份"])
                publish_time = first(row, ["招聘发布日期", "发布日期"])
                identity_hash = digest(f"{company}\x1f{title}")
                content_hash = digest(f"{title}\x1f{description}")
                version_id = f"SMOKE_{year}_{content_hash[:12].upper()}"
                source_name = raw_path.stem
                envelopes.append({
                    "schema_version": "1.0",
                    "candidate": {
                        "schema_version": "1.0",
                        "source_name": source_name,
                        "source_type": "offline_csv",
                        "source_job_id": f"{year}-{source_index}",
                        "source_url": "",
                        "fetched_at": f"{year}-12-31T00:00:00+08:00",
                        "fetch_batch_id": "end-to-end-smoke-v1",
                        "adapter_version": "smoke-fixture-v1",
                        "fetch_status": "success",
                        "title_raw": title,
                        "company_raw": company,
                        "publish_time_raw": publish_time or f"{year}-01-01",
                        "full_text": description,
                        "raw_payload_uri": str(raw_path),
                        "identity_hash": identity_hash,
                        "content_hash": content_hash,
                        "missing_fields": [],
                        "fetch_warnings": ["offline_smoke_fixture_not_live_collection"],
                    },
                    "persisted": {
                        "raw_job_id": f"SMOKE_RAW_{identity_hash[:12].upper()}",
                        "version_id": version_id,
                        "version_number": 1,
                        "operation": "persisted",
                    },
                })
                selected += 1
                if selected >= per_year:
                    break
        source_counts[str(raw_path)] = selected
        if selected < per_year:
            raise ValueError(f"{raw_path} 只有{selected}条可用记录，少于所需{per_year}条")
    with output_path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in envelopes:
            handle.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
    return {
        "mode": "offline_cross_year_smoke_fixture",
        "external_requests_made": False,
        "output": str(output_path),
        "rows": len(envelopes),
        "per_source_rows": source_counts,
    }


def build_main_command(
    profile_name: str,
    profile: Mapping[str, Any],
    pipeline_config: Path,
    input_path: Path,
    output_dir: Path,
    max_records: int,
    career_source_export: bool,
    allow_large_run: bool,
) -> list[str]:
    command = [
        sys.executable,
        str(MAIN_ENTRY),
        "--input", str(input_path),
        "--output-dir", str(output_dir),
        "--config", str(pipeline_config),
        "--max-records", str(max_records),
    ]
    if career_source_export:
        command.append("--career-source-export")
    if profile.get("allow_restricted_input"):
        command.append("--allow-restricted-input")
    if allow_large_run or max_records == 0 or max_records > 10:
        command.append("--allow-large-run")

    llm = profile.get("llm") or {}
    components = list(llm.get("components") or [])
    if bool(llm.get("enabled")) != bool(components):
        raise ValueError(f"{profile_name} 的LLM开关与组件列表不一致")
    for component in components:
        try:
            command.append(API_FLAGS[str(component)])
        except KeyError as exc:
            raise ValueError(f"未知LLM组件：{component}") from exc
    if "position" in components:
        command.extend(["--position-api-budget-cny", str(llm["position_budget_cny"])])
    if "skill" in components:
        command.extend(["--api-budget-cny", str(llm["skill_budget_cny"])])
    if "scenario" in components:
        command.extend([
            "--scenario-api-budget-cny", str(llm["scenario_budget_cny"]),
            "--scenario-api-max-calls", str(llm["scenario_max_calls"]),
        ])
    if "responsibility" in components:
        command.extend([
            "--enable-responsibility",
            "--responsibility-api-budget-cny", str(llm["responsibility_budget_cny"]),
            "--responsibility-api-max-calls", str(llm["responsibility_max_calls"]),
        ])

    for stage in profile.get("downstream") or []:
        try:
            command.append(DOWNSTREAM_FLAGS[str(stage)])
        except KeyError as exc:
            raise ValueError(f"未知下游模块：{stage}") from exc
    if profile.get("target_year"):
        command.extend(["--target-year", str(profile["target_year"])])
    partial_years = list(profile.get("partial_years") or [])
    if partial_years:
        command.extend(["--partial-years", *[str(year) for year in partial_years]])

    has_api_flag = any(flag in command for flag in API_FLAGS.values())
    if bool(llm.get("enabled")) != has_api_flag:
        raise AssertionError("运行命令未遵守配置中的LLM策略")
    return command


def successful_cache_rows(path: Path) -> tuple[int, float]:
    if not path.exists():
        return 0, 0.0
    count = 0
    cost = 0.0
    with path.open("r", encoding="utf-8-sig") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            if not isinstance(row, dict) or row.get("error") or not isinstance(row.get("result"), dict):
                continue
            count += 1
            cost += float((row.get("usage") or {}).get("estimated_cost_cny") or 0)
    return count, cost


def llm_execution_evidence(main_manifest: Mapping[str, Any], output_dir: Path) -> dict[str, Any]:
    current_calls = 0
    current_cost = 0.0
    cache_hits = 0
    for name in ("position_api", "scenario_api", "responsibility_api"):
        report = main_manifest.get(name) or {}
        current_calls += int(report.get("called") or 0)
        current_cost += float(report.get("estimated_cost_cny") or 0.0)
        cache_hits += int(report.get("cache_hits") or 0)
        cache_hits += int(report.get("confirm_cache_hits") or 0)

    cached_results = 0
    cached_cost = 0.0
    for name in (
        "position_semantic_cache.jsonl",
        "scenario_semantic_cache.jsonl",
        "responsibility_semantic_cache.jsonl",
        "responsibility_verify_cache.jsonl",
    ):
        count, cost = successful_cache_rows(output_dir / name)
        cached_results += count
        cached_cost += cost

    skill_stages = 0
    skill_cost = 0.0
    report_path = str((main_manifest.get("outputs") or {}).get("skill_stage_report") or "")
    if report_path and Path(report_path).exists():
        skill_report = load_json(Path(report_path))
        skill_cost = float(skill_report.get("cost_cny") or 0)
        for key in ("flash_extraction_cost_cny", "pro_review_cost_cny", "flash_verifier_cost_cny"):
            skill_stages += int(float(skill_report.get(key) or 0) > 0)
    observed_api_results = current_calls if current_calls else cached_results
    return {
        "current_successful_calls": current_calls,
        "current_cache_hits": cache_hits,
        "cached_successful_results": cached_results,
        "skill_paid_stages": skill_stages,
        "successful_result_evidence": observed_api_results + skill_stages,
        "current_estimated_cost_cny": round(current_cost + skill_cost, 6),
        "cached_historical_cost_cny": round(cached_cost, 6),
        "estimated_cost_cny": round(
            (current_cost if current_calls else cached_cost) + skill_cost,
            6,
        ),
    }


def responsibility_evidence_validation(path: Path) -> dict[str, Any]:
    rows = 0
    rows_with_mentions = 0
    mention_count = 0
    normalized_count = 0
    supported_count = 0
    with path.open("r", encoding="utf-8-sig") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            rows += 1
            jd_text = unicodedata.normalize("NFKC", str(row.get("jd_text") or ""))
            jd_text = " ".join(jd_text.split())
            mentions = list(row.get("responsibility_mentions") or [])
            normalized_count += len(row.get("normalized_responsibilities") or [])
            mention_count += len(mentions)
            rows_with_mentions += int(bool(mentions))
            for mention in mentions:
                evidence = unicodedata.normalize("NFKC", str(mention.get("evidence") or ""))
                evidence = " ".join(evidence.split())
                supported_count += int(bool(evidence) and evidence in jd_text)
    pass_rate = supported_count / mention_count if mention_count else 0.0
    return {
        "rows": rows,
        "rows_with_mentions": rows_with_mentions,
        "mention_count": mention_count,
        "normalized_responsibility_count": normalized_count,
        "contiguous_evidence_supported": supported_count,
        "contiguous_evidence_pass_rate": round(pass_rate, 6),
        "passed": bool(mention_count and supported_count == mention_count),
    }


def verify_outputs(
    profile_name: str,
    profile: Mapping[str, Any],
    output_dir: Path,
    main_manifest: Mapping[str, Any],
) -> dict[str, Any]:
    expected = {"structured_jds": EXPECTED_OUTPUTS["structured_jds"]}
    for stage in profile.get("downstream") or []:
        expected[str(stage)] = EXPECTED_OUTPUTS[str(stage)]
        if stage == "new_job_discovery":
            expected["new_job_governance_plan"] = EXPECTED_OUTPUTS["new_job_governance_plan"]
    resolved = {name: output_dir / relative for name, relative in expected.items()}
    missing = [str(path) for path in resolved.values() if not path.exists()]
    if missing:
        raise RuntimeError(f"端到端产物缺失：{missing}")

    llm_enabled = bool((profile.get("llm") or {}).get("enabled"))
    if bool(main_manifest.get("api_called")) != llm_enabled:
        raise RuntimeError("主流程API审计结果与运行通道不一致")
    llm_evidence = llm_execution_evidence(main_manifest, output_dir)
    observed_results = int(llm_evidence["successful_result_evidence"])
    if llm_enabled and observed_results < 1:
        raise RuntimeError("精度通道已声明启用LLM，但没有观察到成功调用或可核验费用")
    if not llm_enabled and observed_results:
        raise RuntimeError("零LLM通道观察到外部模型调用")
    responsibility_validation: dict[str, Any] | None = None
    components = set((profile.get("llm") or {}).get("components") or [])
    if "responsibility" in components:
        responsibility_validation = responsibility_evidence_validation(
            resolved["structured_jds"]
        )
        if not responsibility_validation["passed"]:
            raise RuntimeError("职责抽取存在无连续JD原文证据的结果")
    return {
        "passed": True,
        "profile": profile_name,
        "rows_processed": int(main_manifest.get("rows_processed") or 0),
        "llm_enabled": llm_enabled,
        "llm_execution_evidence": llm_evidence,
        **(
            {"responsibility_validation": responsibility_validation}
            if responsibility_validation is not None
            else {}
        ),
        "outputs": {name: str(path) for name, path in resolved.items()},
    }


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="两通道JD端到端统一入口")
    parser.add_argument(
        "--profile",
        choices=["precision", "competition-responsibility", "batch-local"],
        required=True,
    )
    parser.add_argument("--profiles-config", default=str(DEFAULT_PROFILES))
    parser.add_argument("--input", help="覆盖profile默认输入；batch-local不传时自动构造跨年离线样本")
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--max-records", type=int, help="覆盖profile的小规模记录数")
    parser.add_argument("--career-source-export", action="store_true", help="覆盖输入是career离线标准导出")
    parser.add_argument("--allow-large-run", action="store_true", help="显式允许超过10条；本轮跑通不需要")
    parser.add_argument("--resume", action="store_true", help="大批量零LLM任务从检查点续跑")
    parser.add_argument("--force-streaming", action="store_true", help="强制batch-local使用分块流式模式")
    parser.add_argument("--dry-run", action="store_true", help="只生成计划和必要的离线样本，不运行主流程")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    profiles_path = Path(args.profiles_config).resolve()
    config = load_json(profiles_path)
    profile = dict((config.get("profiles") or {})[args.profile])
    pipeline_config = under_root(config["pipeline_config"])
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    max_records = int(args.max_records if args.max_records is not None else profile["max_records"])
    if max_records < 1:
        raise ValueError("统一入口要求--max-records至少为1")
    if args.profile == "precision" and max_records > 3:
        raise ValueError("精度通道实时LLM跑通测试最多3条")
    if max_records > 10 and not args.allow_large_run:
        raise ValueError("超过10条必须显式传入--allow-large-run")

    preparation: dict[str, Any]
    if args.input:
        input_path = Path(args.input).resolve()
        career_source_export = bool(args.career_source_export)
        preparation = {
            "mode": "user_supplied_input",
            "input": str(input_path),
            "career_source_export": career_source_export,
        }
    elif args.profile == "batch-local":
        smoke = profile["smoke_source"]
        input_path = output_dir / "prepared_input" / "career_export_2022_2026_smoke.jsonl"
        preparation = build_cross_year_smoke_export(
            smoke["raw_files"], int(smoke["per_year"]), input_path,
        )
        career_source_export = True
    else:
        input_path = under_root(profile["default_input"])
        career_source_export = profile.get("input_contract") == "career_offline_export"
        preparation = {"mode": "profile_default_input", "input": str(input_path)}

    command = build_main_command(
        args.profile, profile, pipeline_config, input_path, output_dir,
        max_records, career_source_export, args.allow_large_run,
    )
    if args.resume:
        if args.profile != "batch-local":
            raise ValueError("--resume当前仅支持batch-local零LLM通道")
        command.append("--resume")
    if args.force_streaming:
        if args.profile != "batch-local":
            raise ValueError("--force-streaming当前仅支持batch-local零LLM通道")
        command.append("--force-streaming")
    plan = {
        "profile": args.profile,
        "description": profile.get("description"),
        "llm_policy": profile.get("llm"),
        "responsibility_enabled": "--enable-responsibility" in command,
        "preparation": preparation,
        "command": command,
        "dry_run": bool(args.dry_run),
    }
    plan_path = output_dir / "end_to_end_plan.json"
    plan_path.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if args.dry_run:
        print(json.dumps(plan, ensure_ascii=False, indent=2))
        return

    if bool((profile.get("llm") or {}).get("enabled")) and not (
        os.environ.get("DEEPSEEK_API_KEY") or _windows_user_environment("DEEPSEEK_API_KEY")
    ):
        raise RuntimeError("精度通道需要环境变量DEEPSEEK_API_KEY")
    subprocess.run(command, cwd=ROOT, check=True)
    main_manifest_path = output_dir / "run_manifest.json"
    main_manifest = load_json(main_manifest_path)
    verification = verify_outputs(args.profile, profile, output_dir, main_manifest)
    manifest = {
        **plan,
        "dry_run": False,
        "main_manifest": str(main_manifest_path),
        "verification": verification,
    }
    manifest_path = output_dir / "end_to_end_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"status": "passed", "manifest": str(manifest_path), **verification}, ensure_ascii=False, indent=2))


def _windows_user_environment(name: str) -> str:
    if os.name != "nt":
        return ""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
            value, _ = winreg.QueryValueEx(key, name)
        return str(value)
    except (FileNotFoundError, OSError):
        return ""


if __name__ == "__main__":
    main()
