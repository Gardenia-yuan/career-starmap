#!/usr/bin/env python3
"""Build the additive Phase 5.5 existing-role semantic baseline."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Any, Mapping, Sequence


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from common.deepseek_client import (  # noqa: E402
    DeepSeekConfig,
    DeepSeekJsonClient,
    estimate_tokens,
)
from discovery.phase5_5_existing_role_semantic import (  # noqa: E402
    EMBEDDING_MODEL,
    PROMPT_VERSION,
    SCHEMA_VERSION,
    CostAudit,
    ImmutableJsonlCache,
    LocalBGEEmbedder,
    aggregate_profile,
    attach_recalled_spans,
    canonical_json,
    compare_profiles,
    diversity_sample,
    file_sha256,
    recall_action_spans,
    recover_historical_role_units,
    recover_contemporary_role_units,
    sampling_document,
    semantic_cache_key,
    semantic_task,
    shadow_dimensions,
    shared_system_prompt,
    validate_semantic_result,
    hydrate_raw_jd_text,
)


DISCOVERY_ROOT = ROOT / "outputs" / "discovery_phase0_to4_v3" / "validation_run_bge"
PHASE4_RUN = DISCOVERY_ROOT / "p4_aidd_strict_replay_2023"
DISCOVERY_INPUT = DISCOVERY_ROOT / "p4_discovery_input_2022_2023_t15.jsonl"
STRUCTURED_INPUT = ROOT / "outputs" / "discovery_phase0_to4_v3" / "full_extraction_2022_2023" / "structured_jds.jsonl"
PHASE5_ROOT = ROOT / "outputs" / "phase5_candidate_semantic_enrichment_v1"
AIDD_BUNDLE = PHASE5_ROOT / "AIDD_semantic_evidence_bundle.json"
PHASE6_ROOT = ROOT / "outputs" / "phase6_candidate_agent_governance_v1"
RULES = ROOT / "config" / "phase6_governance_rules_v1.json"
CONFIG = ROOT / "config" / "phase5_5_semantic_baseline_v1.json"
DEFAULT_OUTPUT = ROOT / "outputs" / "phase5_5_existing_role_semantic_baseline_v1"
TARGET_ROLE_ID = "POS_002512EA11"
TARGET_ROLE_NAME = "算法工程师"
TARGET_YEAR = 2023


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def frozen_assets() -> dict[str, dict[str, str]]:
    paths: dict[str, Path] = {
        "phase4_candidate_table": PHASE4_RUN / "候选新岗位发现结果表.json",
        "phase4_historical_baseline": PHASE4_RUN / "已有岗位能力基线.csv",
        "phase4_validation": DISCOVERY_ROOT / "P0_P4_discovery_layer_validation.json",
        "phase5_summary": PHASE5_ROOT / "candidate_phase5_summary.json",
        "phase5_aidd_bundle": AIDD_BUNDLE,
        "phase5_validation": PHASE5_ROOT / "phase5_validation_report.json",
        "phase6_rules": RULES,
        "phase6_validation": PHASE6_ROOT / "phase6_validation_report.json",
        "phase6_matrix": PHASE6_ROOT / "governance_matrix.md",
        "phase6_aidd_result": PHASE6_ROOT / "main_case_governance_result.json",
    }
    for path in sorted((PHASE5_ROOT / "candidates").glob("CAND_*.json")):
        paths[f"phase5_candidate_{path.stem}"] = path
    for path in sorted((PHASE6_ROOT / "candidate_results").glob("CAND_*.json")):
        paths[f"phase6_candidate_{path.stem}"] = path
    missing = [str(path) for path in paths.values() if not path.exists()]
    if missing:
        raise FileNotFoundError(f"FROZEN_ASSET_MISSING:{missing}")
    return {
        key: {"path": str(path.relative_to(ROOT)).replace("\\", "/"), "sha256": file_sha256(path)}
        for key, path in paths.items()
    }


def resolve_role_from_frozen_baseline() -> dict[str, Any]:
    rows = []
    path = PHASE4_RUN / "已有岗位能力基线.csv"
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            if (
                str(row.get("standard_job_id")) == TARGET_ROLE_ID
                and str(row.get("standard_job_name")) == TARGET_ROLE_NAME
                and int(row.get("year") or 0) < TARGET_YEAR
            ):
                rows.append(row)
    if len(rows) != 1:
        raise RuntimeError(f"EXACT_ROLE_BASELINE_NOT_UNIQUE:{len(rows)}")
    return rows[0]


def aidd_selected_jds(bundle: Mapping[str, Any]) -> list[dict[str, Any]]:
    rows = []
    for item in bundle.get("selected_supporting_jds") or []:
        raw = item.get("raw_evidence_view") or {}
        row = {
            "jd_id": item.get("jd_id"),
            "year": int(bundle.get("target_year") or TARGET_YEAR),
            "company": item.get("company"),
            "company_name": item.get("company"),
            "raw_job_title": item.get("raw_job_title"),
            "duplicate_cluster_id": item.get("duplicate_cluster_id"),
            "discovery_unit_id": f"{bundle.get('target_year')}:{item.get('duplicate_cluster_id')}",
            "source_name": item.get("source_name"),
            "content_hash": raw.get("content_hash"),
            "jd_text": raw.get("jd_text"),
            "unique_skill_ids": item.get("skill_ids") or [],
            "normalized_skills": [],
        }
        row["recalled_spans"] = recall_action_spans(row)
        if not row["recalled_spans"]:
            raise RuntimeError(f"AIDD_SELECTED_JD_WITHOUT_ACTION_SPAN:{row['jd_id']}")
        rows.append(row)
    if len(rows) != 10:
        raise RuntimeError(f"AIDD_FROZEN_SELECTED_COUNT_CHANGED:{len(rows)}")
    return rows


def sampling_report(statistics: Mapping[str, Any], recall: Mapping[str, Any], selected: Sequence[Mapping[str, Any]]) -> str:
    lines = [
        "# Algorithm Engineer Historical Diversity Sampling",
        "",
        "## Scope",
        "",
        f"- exact role：`{statistics['standard_job_id']}` / {statistics['standard_job_name']}",
        f"- years used：{statistics['years_used']}（strictly pre-2023）",
        f"- raw role-labelled JD：{statistics['raw_jd_count']}",
        f"- role-labelled duplicate units：{statistics['role_labeled_duplicate_unit_count']}",
        f"- Phase-4-compatible global independent role units：{statistics['independent_jd_count']}",
        f"- action-oriented candidate spans：{recall['responsibility_output_candidate_span_count']}",
        f"- selected representatives：{len(selected)}",
        f"- selected companies：{len({str(row.get('company') or '') for row in selected if row.get('company')})}",
        "",
        "## Anti-bias contract",
        "",
        "Sampling uses only historical algorithm-engineer responsibility spans, company, duplicate unit, raw title, and skill combination. "
        "No AIDD text, AIDD embedding, discovery score, candidate rank, or expected governance result enters the sampler.",
        "",
        "Algorithm: deterministic composite k-center (`semantic 0.70 + new company 0.12 + new title 0.08 + skill novelty 0.10`).",
        "",
        "## Selected JDs",
        "",
        "| # | JD | Company | Raw title | Semantic cluster size | Sampling reason |",
        "|---:|---|---|---|---:|---|",
    ]
    for index, row in enumerate(selected, start=1):
        reason = row["sampling_reason"]
        lines.append(
            f"| {index} | `{row.get('jd_id')}` | {row.get('company') or '-'} | "
            f"{str(row.get('raw_job_title') or '-').replace('|', '/')} | "
            f"{reason['represented_semantic_cluster_size']} | {reason['reason']} |"
        )
    return "\n".join(lines) + "\n"


def implementation_audit() -> str:
    return """# Phase 5.5 Existing Implementation Audit

| Component | Before Phase 5.5 | Current action |
|---|---|---|
| Phase 4 `已有岗位能力基线.csv` | Historical support and skills; responsibility fields effectively empty; no outputs | Frozen and read-only |
| Phase 5 candidate evidence | Rule-normalized responsibility/output observations for 9 candidates | Frozen and read-only |
| Historical role raw-JD recovery | No dedicated semantic baseline path | Added exact ID/name, pre-target, duplicate-aware recovery |
| Representative sampling | None | Added local BGE composite k-center diversity sampling |
| Responsibility closure schema | Coarse labels only | Added shared fine-grained evidence-bound schema |
| Business output schema | Coarse labels only | Added separate evidence-bound output schema |
| Candidate/existing-role comparability | Different/missing historical schema | Same model, prompt, schema, validation, and missing-field policy |
| Governance output | AIDD frozen as DEFER | Remains frozen; new result is diagnostic shadow only |
"""


def comparison_markdown(
    role: Mapping[str, Any],
    candidate: Mapping[str, Any],
    comparison: Mapping[str, Any],
    shadow: Mapping[str, Any],
) -> str:
    def pattern_lines(patterns: Sequence[Mapping[str, Any]], limit: int = 12) -> list[str]:
        if not patterns:
            return ["- 无"]
        rows = []
        for item in list(patterns)[:limit]:
            evidence = "、".join(f"`{value}`" for value in (item.get("evidence_ids") or [])[:4])
            rows.append(
                f"- {item.get('summary')}（独立JD {item.get('independent_jd_count', '-') } / "
                f"企业 {item.get('company_count', '-')}；证据 {evidence or '-'}）"
            )
        return rows

    def shared_lines(patterns: Sequence[Mapping[str, Any]], limit: int = 12) -> list[str]:
        if not patterns:
            return ["- 无"]
        return [
            f"- AIDD：{item.get('candidate_summary')}\n  - 算法工程师：{item.get('existing_role_summary')}"
            for item in list(patterns)[:limit]
        ]

    role_stable_closures = [item for item in role["responsibility_closures"] if int(item.get("independent_jd_count") or 0) >= 2]
    role_stable_outputs = [item for item in role["business_outputs"] if int(item.get("independent_jd_count") or 0) >= 2]
    candidate_stable_closures = [item for item in candidate["responsibility_closures"] if int(item.get("independent_jd_count") or 0) >= 2]
    candidate_stable_outputs = [item for item in candidate["business_outputs"] if int(item.get("independent_jd_count") or 0) >= 2]
    new = shadow["new_shadow_dimensions"]
    lines = [
        "# AIDD vs 2022 Algorithm Engineer Semantic Boundary Comparison",
        "",
        "## Human-readable closure chains",
        "",
        "### 2022 算法工程师稳定闭环",
        "",
        *pattern_lines(role_stable_closures),
        "",
        "### 2023 AIDD 稳定闭环",
        "",
        *pattern_lines(candidate_stable_closures),
        "",
        "## Stable business outputs",
        "",
        "### 2022 算法工程师",
        "",
        *pattern_lines(role_stable_outputs),
        "",
        "### 2023 AIDD",
        "",
        *pattern_lines(candidate_stable_outputs),
        "",
        "## Shared responsibility closures",
        "",
        *shared_lines(comparison["shared_responsibility_closures"]),
        "",
        "## AIDD-only responsibility closures",
        "",
        *pattern_lines(comparison["candidate_only_responsibility_closures"]),
        "",
        "## Shared business outputs",
        "",
        *shared_lines(comparison["shared_business_outputs"]),
        "",
        "## AIDD-only business outputs",
        "",
        *pattern_lines(comparison["candidate_only_business_outputs"]),
        "",
        "## Coverage and shadow diagnostic",
        "",
        f"- responsibility_closure_coverage：`{comparison['coverage']['responsibility_closure_coverage']}`",
        f"- business_output_coverage：`{comparison['coverage']['business_output_coverage']}`",
        f"- skill_coverage：`{comparison['coverage']['skill_coverage']}`",
        f"- AIDD-only closure：{comparison['candidate_only_closure_independent_jd_count']} 个独立JD / {comparison['candidate_only_closure_company_count']} 家企业",
        f"- AIDD-only output：{comparison['candidate_only_output_independent_jd_count']} 个独立JD / {comparison['candidate_only_output_company_count']} 家企业",
        f"- shadow dimensions：Existing `{new['existing_role_coverage']}` / Duty `{new['duty_closure_difference']}` / Output `{new['output_difference']}` / Cross-company `{new['cross_company_boundary_repeat']}`",
        f"- shadow assessment：`{shadow['semantic_condition_assessment']}`",
        "",
        "Embedding 只用于采样、聚类和 top-5 匹配召回；共享/独有判定还要求领域、动作和交付物结构兼容。Phase 6 正式结果仍为 `DEFER`。",
    ]
    return "\n".join(lines) + "\n"


def preflight_and_run(
    tasks: Sequence[Mapping[str, Any]],
    *,
    config: Mapping[str, Any],
    output: Path,
    execute: bool,
) -> tuple[list[dict[str, Any]], CostAudit, dict[str, Any]]:
    llm_config_path = ROOT / str(config["llm"]["config"])
    loaded = DeepSeekConfig.load(llm_config_path)
    runtime_config = replace(
        loaded,
        retries=int(config["llm"].get("retries", 0)),
        max_tokens=int(config["llm"]["expected_output_tokens_per_task"]),
    )
    client = DeepSeekJsonClient(runtime_config)
    system = shared_system_prompt()
    expected_output = int(config["llm"]["expected_output_tokens_per_task"])
    budget = float(config["llm"]["budget_cny"])
    cache = ImmutableJsonlCache(output / "cache" / "semantic_responses.jsonl")
    audit = CostAudit(model=runtime_config.model)
    audit.planned_jd_count = len(tasks)
    audit.planned_task_count = len(tasks)
    audit.estimated_input_tokens = sum(
        estimate_tokens(system + canonical_json(task)) for task in tasks
    )
    audit.estimated_output_tokens = expected_output * len(tasks)
    pending: list[tuple[Mapping[str, Any], str, float]] = []
    cached_results: dict[str, dict[str, Any]] = {}
    for task in tasks:
        key = semantic_cache_key(task)
        previous = cache.get(key)
        if previous and previous.get("result") and not previous.get("error"):
            cached_results[str(task["task_id"])] = previous
            audit.cache_hit_count += 1
            continue
        estimate = client.estimate_request_cost_cny(system, dict(task), expected_output)
        pending.append((task, key, estimate))
        audit.estimated_cost_cny += estimate
    audit.estimated_cost_cny = round(audit.estimated_cost_cny, 6)
    preflight = {
        "planned_jd_count": audit.planned_jd_count,
        "planned_task_count": audit.planned_task_count,
        "estimated_input_tokens": audit.estimated_input_tokens,
        "estimated_output_tokens": audit.estimated_output_tokens,
        "model": runtime_config.model,
        "estimated_cost_cny": audit.estimated_cost_cny,
        "cache_hit_count": audit.cache_hit_count,
        "pending_api_call_count": len(pending),
        "budget_cny": budget,
        "within_budget": audit.estimated_cost_cny <= budget,
        "execute_requested": execute,
        "prompt_version": PROMPT_VERSION,
        "schema_version": SCHEMA_VERSION,
    }
    initial_preflight = output / "paid_api_preflight_cost_audit_initial.json"
    if not initial_preflight.exists():
        write_json(initial_preflight, preflight)
    write_json(output / "paid_api_preflight_cost_audit.json", preflight)
    if audit.estimated_cost_cny > budget:
        raise RuntimeError("PREFLIGHT_ESTIMATE_EXCEEDS_BUDGET")
    if not execute:
        return [], audit, preflight
    if pending and not runtime_config.api_key():
        raise RuntimeError(f"MISSING_API_KEY:{runtime_config.api_key_env}")

    def call(item: tuple[Mapping[str, Any], str, float]) -> dict[str, Any]:
        task, key, estimate = item
        try:
            result, usage = client.call_json(system, dict(task), max_tokens=expected_output)
            return {
                "cache_key": key,
                "task_id": task["task_id"],
                "key_components": {
                    "model": task["model"],
                    "prompt_version": task["prompt_version"],
                    "schema_version": task["schema_version"],
                    "jd_content_hash": task["jd_content_hash"],
                    "evidence_span_hash": task["evidence_span_hash"],
                },
                "result": result,
                "usage": usage,
                "estimated_cost_cny": estimate,
                "retry_count": 0,
            }
        except Exception as exc:
            return {
                "cache_key": key,
                "task_id": task["task_id"],
                "error": f"{type(exc).__name__}: {exc}",
                "estimated_cost_cny": estimate,
                "retry_count": 0,
            }

    called_rows: list[dict[str, Any]] = []
    failed_rows: list[dict[str, Any]] = []
    if pending:
        workers = max(1, min(int(config["llm"]["concurrency"]), len(pending)))
        with ThreadPoolExecutor(max_workers=workers) as executor:
            for row in executor.map(call, pending):
                if row.get("error"):
                    failed_rows.append(row)
                else:
                    cache.append(row)
                    called_rows.append(row)
    if failed_rows:
        audit.api_call_count = len(called_rows)
        audit.failed_api_call_count = len(failed_rows)
        audit.current_run_cost_cny = round(sum(
            float(row.get("usage", {}).get("estimated_cost_cny") or row.get("estimated_cost_cny") or 0.0)
            for row in [*called_rows, *failed_rows]
        ), 6)
        write_json(output / "api_execution_failures.json", {
            "failure_count": len(failed_rows),
            "successfully_cached_count": len(called_rows),
            "failures": failed_rows,
            "conservative_current_run_cost_cny": audit.current_run_cost_cny,
        })
        write_json(output / "cost_audit.partial.json", audit.as_dict())
        raise RuntimeError(f"LLM_TASK_FAILURES:{len(failed_rows)}; successes_cached={len(called_rows)}")
    by_task = {**cached_results, **{str(row["task_id"]): row for row in called_rows}}
    validated = []
    for task in tasks:
        row = by_task.get(str(task["task_id"]))
        if row is None:
            raise RuntimeError(f"MISSING_LLM_RESULT:{task['task_id']}")
        validated.append(validate_semantic_result(task, row["result"]))
        usage = row.get("usage") or {}
        was_cache = str(task["task_id"]) in cached_results
        audit.api_call_count += int(not was_cache)
        audit.cumulative_successful_api_call_count += 1
        audit.input_tokens += int(usage.get("prompt_tokens") or 0)
        audit.output_tokens += int(usage.get("completion_tokens") or 0)
        audit.actual_cost_cny += float(usage.get("estimated_cost_cny") or 0.0)
        audit.current_run_cost_cny += float(usage.get("estimated_cost_cny") or 0.0) if not was_cache else 0.0
        audit.traces.append({
            "task_id": task["task_id"],
            "cache_key": semantic_cache_key(task),
            "cache_hit": was_cache,
            "input_tokens": int(usage.get("prompt_tokens") or 0),
            "output_tokens": int(usage.get("completion_tokens") or 0),
            "retry_count": int(row.get("retry_count") or 0),
            "cost_cny": float(usage.get("estimated_cost_cny") or 0.0),
        })
    audit.actual_cost_cny = round(audit.actual_cost_cny, 6)
    audit.current_run_cost_cny = round(audit.current_run_cost_cny, 6)
    return validated, audit, preflight


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Phase 5.5 historical existing-role semantic enrichment")
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT))
    parser.add_argument("--execute-llm", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    output = Path(args.output_dir).resolve()
    output.mkdir(parents=True, exist_ok=True)
    config = read_json(CONFIG)
    before = frozen_assets()
    (output / "phase5_5_existing_implementation_audit.md").write_text(implementation_audit(), encoding="utf-8")

    frozen_role = resolve_role_from_frozen_baseline()
    role_units, statistics = recover_historical_role_units(
        DISCOVERY_INPUT,
        target_year=TARGET_YEAR,
        standard_job_id=TARGET_ROLE_ID,
        standard_job_name=TARGET_ROLE_NAME,
    )
    statistics["phase4_frozen_support_jd_count"] = int(frozen_role["support_jd_count"])
    statistics["matches_phase4_frozen_support"] = statistics["independent_jd_count"] == int(frozen_role["support_jd_count"])
    if not statistics["matches_phase4_frozen_support"]:
        raise RuntimeError("HISTORICAL_SUPPORT_REPRODUCTION_FAILED")
    role_hydrated = hydrate_raw_jd_text(STRUCTURED_INPUT, role_units)
    role_eligible, recall = attach_recalled_spans(role_hydrated)
    statistics["recall"] = recall
    write_json(output / "algorithm_engineer_historical_jd_statistics.json", statistics)

    embedder = LocalBGEEmbedder(output / "cache" / "embeddings", str(config["embedding_model"]))
    documents = [sampling_document(row) for row in role_eligible]
    matrix, embedding_hit, embedding_fingerprint = embedder.encode(documents, "algorithm_engineer_sampling")
    selected_role = diversity_sample(
        role_eligible,
        matrix,
        sample_size=int(config["sampling"]["representative_jd_count"]),
    )
    for row in selected_role:
        row["embedding_model"] = EMBEDDING_MODEL
    write_json(output / "algorithm_engineer_selected_jds.json", selected_role)
    (output / "algorithm_engineer_sampling_report.md").write_text(
        sampling_report(statistics, recall, selected_role), encoding="utf-8"
    )

    aidd_bundle = read_json(AIDD_BUNDLE)
    selected_aidd = aidd_selected_jds(aidd_bundle)
    selected_aidd_ids = {str(row["jd_id"]) for row in selected_aidd}
    selected_aidd_clusters = {str(row.get("duplicate_cluster_id") or "") for row in selected_aidd}
    control_units: list[dict[str, Any]] = []
    control_statistics: dict[str, Any] = {}
    selected_control: list[dict[str, Any]] = []
    if bool(config.get("contemporary_control", {}).get("enabled")):
        control_units, control_statistics = recover_contemporary_role_units(
            DISCOVERY_INPUT,
            year=int(config["contemporary_control"]["year"]),
            standard_job_id=TARGET_ROLE_ID,
            standard_job_name=TARGET_ROLE_NAME,
            excluded_jd_ids=selected_aidd_ids,
            excluded_duplicate_cluster_ids=selected_aidd_clusters,
        )
        hydrated_control = hydrate_raw_jd_text(STRUCTURED_INPUT, control_units)
        eligible_control, control_recall = attach_recalled_spans(hydrated_control)
        control_statistics["recall"] = control_recall
        control_documents = [sampling_document(row) for row in eligible_control]
        control_matrix, _, control_embedding_fingerprint = embedder.encode(control_documents, "algorithm_engineer_2023_control_sampling")
        selected_control = diversity_sample(
            eligible_control,
            control_matrix,
            sample_size=int(config["contemporary_control"]["representative_jd_count"]),
        )
        control_statistics.update({
            "selected_jd_count": len(selected_control),
            "selected_company_count": len({str(row.get("company") or "") for row in selected_control if row.get("company")}),
            "selected_duplicate_cluster_count": len({str(row.get("discovery_unit_id") or "") for row in selected_control}),
            "embedding_fingerprint": control_embedding_fingerprint,
            "all_aidd_jds_excluded": not bool({str(row.get("jd_id")) for row in selected_control} & selected_aidd_ids),
            "all_aidd_duplicate_clusters_excluded": not bool({str(row.get("duplicate_cluster_id") or "") for row in selected_control} & selected_aidd_clusters),
        })
        write_json(output / "algorithm_engineer_2023_control_statistics.json", control_statistics)
        write_json(output / "algorithm_engineer_2023_control_selected_jds.json", selected_control)
    llm_config = DeepSeekConfig.load(ROOT / str(config["llm"]["config"]))
    tasks = [
        semantic_task(row, subject_type="existing_role", model=llm_config.model)
        for row in selected_role
    ] + [
        semantic_task(row, subject_type="candidate", model=llm_config.model)
        for row in selected_aidd
    ] + [
        semantic_task(row, subject_type="contemporary_control", model=llm_config.model)
        for row in selected_control
    ]
    extracted, cost, preflight = preflight_and_run(
        tasks, config=config, output=output, execute=bool(args.execute_llm)
    )
    cost_payload = cost.as_dict()
    cost_payload.update({
        "runtime_mode": "REAL_LLM" if args.execute_llm else "PREFLIGHT_ONLY",
        "embedding_model": EMBEDDING_MODEL,
        "embedding_cache_hit": embedding_hit,
        "embedding_fingerprint": embedding_fingerprint,
        "paid_external_api_used": bool(cost.cumulative_successful_api_call_count),
        "current_run_external_api_used": bool(cost.api_call_count),
    })
    incident_path = output / "api_execution_incident_20260811.json"
    if incident_path.exists():
        incident = read_json(incident_path)
        incident_cost = float(incident.get("conservative_estimated_cost_cny") or 0.0)
        cost_payload.update({
            "prior_unpersisted_incident_present": True,
            "prior_incident_exact_api_attempt_count": incident.get("exact_api_attempt_count"),
            "prior_incident_conservative_cost_cny": incident_cost,
            "total_conservative_cost_cny": round(cost.actual_cost_cny + incident_cost, 6),
            "exact_total_cost_known": False,
        })
    else:
        cost_payload.update({
            "prior_unpersisted_incident_present": False,
            "total_conservative_cost_cny": cost.actual_cost_cny,
            "exact_total_cost_known": True,
        })
    write_json(output / "cost_audit.json", cost_payload)
    if not args.execute_llm:
        after = frozen_assets()
        report = {
            "phase": 5.5,
            "status": "PREFLIGHT_READY",
            "checks": {
                "historical_role_recovered": statistics["matches_phase4_frozen_support"],
                "duplicate_aware_statistics_complete": statistics["independent_jd_count"] == 942,
                "action_span_recall_complete": recall["responsibility_output_candidate_span_count"] > 0,
                "embedding_diversity_sampling_complete": len(selected_role) == 40,
                "aidd_frozen_ten_jds_loaded": len(selected_aidd) == 10,
                "contemporary_control_sampled": not selected_control or len(selected_control) == int(config["contemporary_control"]["representative_jd_count"]),
                "cost_preflight_complete": preflight["within_budget"],
                "frozen_assets_unchanged": before == after,
            },
            "frozen_assets_before": before,
            "frozen_assets_after": after,
        }
        write_json(output / "phase5_5_validation_report.json", report)
        (output / "phase5_5_validation_report.md").write_text(
            "# Phase 5.5 Validation\n\nStatus: `PREFLIGHT_READY`\n\nLLM has not been executed.\n", encoding="utf-8"
        )
        print(json.dumps({"status": "PREFLIGHT_READY", "preflight": preflight}, ensure_ascii=False))
        return

    role_extracted = extracted[:len(selected_role)]
    aidd_start = len(selected_role)
    aidd_end = aidd_start + len(selected_aidd)
    aidd_extracted = extracted[aidd_start:aidd_end]
    control_extracted = extracted[aidd_end:]
    write_json(output / "semantic_extraction_results.json", {
        "schema_version": SCHEMA_VERSION,
        "existing_role": role_extracted,
        "candidate": aidd_extracted,
        "contemporary_control": control_extracted,
    })
    role_profile = aggregate_profile(
        subject={
            "subject_id": TARGET_ROLE_ID,
            "subject_name": TARGET_ROLE_NAME,
            "standard_job_id": TARGET_ROLE_ID,
            "standard_job_name": TARGET_ROLE_NAME,
            "year": 2022,
            "historical_support": statistics,
        },
        selected_jds=selected_role,
        extractions=role_extracted,
        embedder=embedder,
        semantic_cluster_threshold=float(config["aggregation"]["semantic_cluster_threshold"]),
    )
    role_profile["selected_jds"] = [{
        "jd_id": row.get("jd_id"), "company": row.get("company"),
        "raw_job_title": row.get("raw_job_title"), "discovery_unit_id": row.get("discovery_unit_id"),
    } for row in selected_role]
    candidate_profile = aggregate_profile(
        subject={
            "subject_id": aidd_bundle["stable_candidate_id"],
            "subject_name": "AIDD",
            "candidate_name": "AIDD",
            "stable_candidate_id": aidd_bundle["stable_candidate_id"],
            "year": int(aidd_bundle["target_year"]),
            "source_phase5_bundle_sha256": file_sha256(AIDD_BUNDLE),
        },
        selected_jds=selected_aidd,
        extractions=aidd_extracted,
        embedder=embedder,
        semantic_cluster_threshold=float(config["aggregation"]["semantic_cluster_threshold"]),
    )
    candidate_profile["selected_jds"] = [{
        "jd_id": row.get("jd_id"), "company": row.get("company"),
        "raw_job_title": row.get("raw_job_title"), "discovery_unit_id": row.get("discovery_unit_id"),
    } for row in selected_aidd]
    comparison = compare_profiles(candidate_profile, role_profile, embedder)
    candidate_skills = {str(item.get("skill_id")) for item in aidd_bundle.get("candidate_skills") or [] if item.get("skill_id")}
    historical_skills = {value for value in str(frozen_role.get("skill_ids") or "").split("；") if value}
    comparison["coverage"]["skill_coverage"] = round(len(candidate_skills & historical_skills) / len(candidate_skills), 6) if candidate_skills else None
    control_profile: dict[str, Any] | None = None
    control_comparison: dict[str, Any] | None = None
    if selected_control:
        control_profile = aggregate_profile(
            subject={
                "subject_id": f"{TARGET_ROLE_ID}_CONTROL_2023",
                "subject_name": "2023 non-AIDD Algorithm Engineer Control",
                "standard_job_id": TARGET_ROLE_ID,
                "standard_job_name": TARGET_ROLE_NAME,
                "year": 2023,
                "control_statistics": control_statistics,
            },
            selected_jds=selected_control,
            extractions=control_extracted,
            embedder=embedder,
            semantic_cluster_threshold=float(config["aggregation"]["semantic_cluster_threshold"]),
        )
        control_profile["selected_jds"] = [{
            "jd_id": row.get("jd_id"), "company": row.get("company"),
            "raw_job_title": row.get("raw_job_title"), "discovery_unit_id": row.get("discovery_unit_id"),
        } for row in selected_control]
        control_comparison = compare_profiles(candidate_profile, control_profile, embedder)
        control_skill_ids = {str(value) for row in selected_control for value in row.get("unique_skill_ids") or [] if value}
        control_comparison["coverage"]["skill_coverage"] = round(len(candidate_skills & control_skill_ids) / len(candidate_skills), 6) if candidate_skills else None
    shadow = shadow_dimensions(comparison, "HIGH", config["diagnostic_thresholds"])
    levels = shadow["new_shadow_dimensions"]
    if (
        levels["existing_role_coverage"] == "LOW"
        and levels["duty_closure_difference"] == "HIGH"
        and levels["output_difference"] in {"MEDIUM", "HIGH"}
        and levels["cross_company_boundary_repeat"] in {"MEDIUM", "HIGH"}
    ):
        shadow["semantic_condition_assessment"] = "MEETS_PROPOSE_REVIEW_CONDITIONS_SHADOW_ONLY"
    elif levels["existing_role_coverage"] == "HIGH" and levels["duty_closure_difference"] in {"LOW", "MEDIUM"}:
        shadow["semantic_condition_assessment"] = "EXISTING_ROLE_OR_DIRECTION_EXPLANATION_SUPPORTED"
    else:
        shadow["semantic_condition_assessment"] = "CONTINUE_DEFER_OR_HUMAN_REVIEW"

    write_json(output / "existing_role_semantic_baseline_v1.json", role_profile)
    write_json(output / "AIDD_semantic_boundary_profile_v1.json", candidate_profile)
    write_json(output / "aidd_vs_algorithm_engineer_semantic_comparison.json", comparison)
    write_json(output / "phase6_semantic_dimension_reassessment_diagnostic.json", shadow)
    (output / "aidd_vs_algorithm_engineer_semantic_comparison.md").write_text(
        comparison_markdown(role_profile, candidate_profile, comparison, shadow), encoding="utf-8"
    )
    if control_profile is not None and control_comparison is not None:
        write_json(output / "algorithm_engineer_2023_control_semantic_profile_v1.json", control_profile)
        write_json(output / "aidd_vs_2023_non_aidd_algorithm_engineer_control.json", control_comparison)
    after = frozen_assets()
    all_extractions = [*role_extracted, *aidd_extracted]
    all_bound = all(row.get("validation", {}).get("all_claims_evidence_bound") for row in all_extractions)
    checks = {
        "historical_baseline_uses_pre_target_year_only": statistics["years_used"] == [2022],
        "algorithm_engineer_exact_identity": statistics["standard_job_id"] == TARGET_ROLE_ID and statistics["standard_job_name"] == TARGET_ROLE_NAME,
        "historical_support_reproduced": statistics["matches_phase4_frozen_support"],
        "algorithm_engineer_sampling_duplicate_aware": len({row["discovery_unit_id"] for row in selected_role}) == len(selected_role),
        "sampling_not_aidd_similarity_biased": all(not row["sampling_reason"]["candidate_similarity_used"] for row in selected_role),
        "representative_jd_count_between_30_and_50": 30 <= len(selected_role) <= 50,
        "same_semantic_schema_for_candidate_and_existing_role": role_profile["schema_version"] == candidate_profile["schema_version"] == SCHEMA_VERSION,
        "aidd_uses_frozen_ten_jds": len(selected_aidd) == 10,
        "contemporary_control_excludes_aidd_jds_and_duplicates": not selected_control or (
            bool(control_statistics.get("all_aidd_jds_excluded"))
            and bool(control_statistics.get("all_aidd_duplicate_clusters_excluded"))
        ),
        "all_claims_have_raw_evidence": all_bound,
        "historical_profile_aggregated": bool(role_profile["responsibility_closures"]),
        "aidd_profile_aggregated": bool(candidate_profile["responsibility_closures"]),
        "business_outputs_independently_extracted": bool(role_profile["business_outputs"]) and bool(candidate_profile["business_outputs"]),
        "comparison_complete": comparison["coverage"]["responsibility_closure_coverage"] is not None and comparison["coverage"]["business_output_coverage"] is not None,
        "historical_support_separate_from_existing_role_coverage": shadow["basis"]["historical_support_used_as_reliability_not_coverage"],
        "embedding_not_direct_governance_decision": not comparison["method"]["embedding_direct_governance_decision"],
        "phase6_result_not_overwritten": shadow["old_frozen_result"]["decision"] == "DEFER" and not shadow["phase6_result_overwritten"],
        "phase0_to6_frozen_hashes_preserved": before == after,
        "paid_api_has_cost_audit": cost.api_call_count + cost.cache_hit_count == len(tasks),
        "cost_within_budget": cost.actual_cost_cny <= float(config["llm"]["budget_cny"]),
        "no_future_year_in_historical_baseline": max(statistics["years_used"]) < TARGET_YEAR,
    }
    status = "PASS" if all(checks.values()) else "PARTIAL"
    validation = {
        "phase": 5.5,
        "status": status,
        "runtime_mode": "REAL_LLM",
        "checks": checks,
        "frozen_assets_before": before,
        "frozen_assets_after": after,
        "phase6_formal_result": "DEFER (UNCHANGED)",
        "shadow_assessment": shadow["semantic_condition_assessment"],
    }
    write_json(output / "phase5_5_validation_report.json", validation)
    lines = ["# Phase 5.5 Validation", "", f"Status: `{status}`", "", "## Checks", ""]
    lines.extend(f"- [{'x' if value else ' '}] `{key}`" for key, value in checks.items())
    lines.extend(["", "Phase 6 formal AIDD result remains `DEFER`; the reassessment is diagnostic only."])
    (output / "phase5_5_validation_report.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": status,
        "statistics": statistics,
        "cost": cost_payload,
        "coverage": comparison["coverage"],
        "shadow": shadow,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
