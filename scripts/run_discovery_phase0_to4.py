#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Execute and freeze the v3.0 Phase 0--4 discovery-layer validation.

The replay consumes the full locally structured 2022--2023 JD set and the
existing T15 duplicate-cluster map.  It never reads 2024--2026 raw files and
never invokes an external model or semantic-governance stage.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from discovery.new_job_discovery import (  # noqa: E402
    DiscoveryConfig,
    louvain_local_moving,
    run_pipeline,
)


DEFAULT_OUTPUT = ROOT / "outputs" / "discovery_phase0_to4_v3" / "validation_run"
DEFAULT_STRUCTURED = (
    ROOT / "outputs" / "discovery_phase0_to4_v3"
    / "full_extraction_fast_2022_2023" / "structured_jds.jsonl"
)
T15_MAP = (
    ROOT / "outputs" / "competition_showcase_v1"
    / "jd_near_duplicate_audit" / "duplicate_cluster_map.jsonl"
)
FROZEN_DISCOVERY = (
    ROOT / "outputs" / "historical_pre_p8" / "full_run_zero_llm_20220807"
    / "new_job_discovery_v2_guarded"
)
FROZEN_EVOLUTION = (
    ROOT / "outputs" / "historical_pre_p8" / "full_run_zero_llm_20220807"
    / "job_ability_evolution_2025_complete"
)


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_t15_map(years: set[int]) -> tuple[dict[str, dict[str, Any]], dict[str, Any]]:
    mapping: dict[str, dict[str, Any]] = {}
    cluster_members: dict[tuple[int, str], int] = defaultdict(int)
    cluster_companies: dict[tuple[int, str], set[str]] = defaultdict(set)
    with T15_MAP.open("r", encoding="utf-8") as handle:
        for line in handle:
            row = json.loads(line)
            year = int(row.get("year") or 0)
            if year not in years:
                continue
            jd_id = str(row["jd_id"])
            cluster = str(row["duplicate_cluster_id"])
            mapping[jd_id] = row
            key = (year, cluster)
            cluster_members[key] += 1
            company = str(row.get("company") or "").strip()
            if company:
                cluster_companies[key].add(company)
    non_singletons = sum(count > 1 for count in cluster_members.values())
    cross_company = sum(
        len(cluster_companies[key]) > 1
        for key, count in cluster_members.items() if count > 1
    )
    return mapping, {
        "mapped_jd_count": len(mapping),
        "cluster_count": len(cluster_members),
        "non_singleton_cluster_count": non_singletons,
        "cross_company_duplicate_cluster_count": cross_company,
        "source": str(T15_MAP.relative_to(ROOT)).replace("\\", "/"),
        "sha256": sha256(T15_MAP),
    }


DISCOVERY_FIELDS = (
    "jd_id", "year", "company", "company_name", "raw_job_title",
    "standard_job_id", "standard_job_name", "job_is_pending",
    "normalized_skills", "unique_skill_ids", "normalized_responsibilities",
    "unique_responsibility_ids", "normalized_scenarios", "unique_scenario_ids",
    "source_name", "source_url", "source_version_id", "source_provenance",
    "content_hash", "publish_time",
)


def build_discovery_input(
    structured: Path,
    destination: Path,
    t15: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    destination.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    mapped = 0
    years: dict[int, int] = defaultdict(int)
    with structured.open("r", encoding="utf-8") as source, destination.open(
        "w", encoding="utf-8", newline="\n"
    ) as target:
        for line in source:
            if not line.strip():
                continue
            row = json.loads(line)
            slim = {key: row.get(key) for key in DISCOVERY_FIELDS}
            duplicate = t15.get(str(row.get("jd_id")))
            if duplicate:
                mapped += 1
                for key in (
                    "duplicate_cluster_id", "representative_jd_id",
                    "counts_as_independent_support", "cross_company_copy_risk",
                    "cross_year_repost", "member_count",
                ):
                    if key in duplicate:
                        slim[key] = duplicate[key]
            target.write(json.dumps(slim, ensure_ascii=False, separators=(",", ":")) + "\n")
            count += 1
            years[int(row["year"])] += 1
    return {
        "record_count": count,
        "t15_mapped_record_count": mapped,
        "year_counts": dict(sorted(years.items())),
        "sha256": sha256(destination),
    }


def phase0_baseline() -> dict[str, Any]:
    metadata = read_json(FROZEN_DISCOVERY / "运行元数据.json")
    graph = read_json(FROZEN_DISCOVERY / "目标窗口技能共现图.json")
    clusters = read_json(FROZEN_DISCOVERY / "目标窗口能力簇.json")
    candidates = read_json(FROZEN_DISCOVERY / "候选新岗位发现结果表.json")
    aidd = next(
        (row for row in candidates if "人工智能药物研发(AIDD)" in row.get("required_skills", [])),
        None,
    )
    compiler_rows = read_json(FROZEN_EVOLUTION / "岗位能力演化汇总.json")
    compiler = next(
        (row for row in compiler_rows if row.get("standard_job_name") == "编译器工程师"),
        None,
    )
    return {
        "source": str(FROZEN_DISCOVERY.relative_to(ROOT)).replace("\\", "/"),
        "candidate_count": len(candidates),
        "top_k": [
            {
                "candidate_id": row["candidate_id"],
                "score": row["overall_score"],
                "skills": row["required_skills"],
            }
            for row in sorted(candidates, key=lambda row: -float(row["overall_score"]))[:5]
        ],
        "node_count": len(graph["nodes"]),
        "edge_count": len(graph["edges"]),
        "community_count": len(clusters),
        "aidd_current_result": aidd,
        "compiler_current_result": compiler,
        "runtime_seconds": None,
        "runtime_note": "The pre-v3 frozen run did not record elapsed seconds; no value is inferred.",
        "target_window": metadata["target_window"],
    }


def metrics(run_dir: Path, runtime_seconds: float) -> dict[str, Any]:
    metadata = read_json(run_dir / "运行元数据.json")
    graph = read_json(run_dir / "目标窗口技能共现图.json")
    clusters = read_json(run_dir / "目标窗口能力簇.json")
    candidates = read_json(run_dir / "候选新岗位发现结果表.json")
    node_names = {row["skill_id"]: row["skill_name"] for row in graph["nodes"]}
    aidd_skill_id = next(
        (skill_id for skill_id, name in node_names.items() if name == "人工智能药物研发(AIDD)"),
        "",
    )
    adjacency: dict[str, dict[str, float]] = {skill_id: {} for skill_id in node_names}
    for edge in graph["edges"]:
        adjacency[edge["source"]][edge["target"]] = float(edge["weight"])
        adjacency[edge["target"]][edge["source"]] = float(edge["weight"])
    aidd_community = next(
        (community for community in louvain_local_moving(adjacency) if aidd_skill_id in community),
        set(),
    ) if aidd_skill_id else set()
    aidd_node = next((row for row in graph["nodes"] if row["skill_id"] == aidd_skill_id), None)
    aidd_hits = []
    for rank, row in enumerate(candidates, start=1):
        names = set(row.get("required_skills") or []) | set(row.get("bonus_skills") or [])
        if "人工智能药物研发(AIDD)" in names:
            aidd_hits.append({
                "rank": rank,
                "candidate_id": row["candidate_id"],
                "stable_candidate_id": row["stable_candidate_id"],
                "cluster_method": row["cluster_method"],
                "candidate_gate_passed": row["candidate_gate_passed"],
                "overall_score": row["overall_score"],
                "skills": row["required_skills"],
                "bonus_skills": row["bonus_skills"],
                "support": row["window_support"],
                "temporal_metrics": row["temporal_metrics"],
                "quality_flags": row["quality_flags"],
            })
    return {
        "target_window": metadata["target_window"],
        "record_count": metadata["record_count"],
        "as_of_record_count": metadata["as_of_record_count"],
        "target_window_raw_jd_count": metadata["target_window_raw_jd_count"],
        "target_window_independent_jd_count": metadata["target_window_jd_count"],
        "candidate_count": len(candidates),
        "node_count": len(graph["nodes"]),
        "edge_count": len(graph["edges"]),
        "community_count": len(clusters),
        "louvain_candidate_count": sum(row.get("cluster_method") == "louvain" for row in candidates),
        "emerging_candidate_count": sum(row.get("cluster_method") == "emerging_seed_ego" for row in candidates),
        "duplicate_aware": metadata["duplicate_aware"],
        "strict_historical_backtest": metadata["data_views"]["strict_historical_backtest"],
        "future_records_used_for_discovery": metadata["data_views"]["future_records_used_for_discovery"],
        "aidd_hits": aidd_hits,
        "aidd_recall_diagnostic": {
            "skill_id": aidd_skill_id,
            "present_in_graph": bool(aidd_skill_id),
            "target_independent_df": aidd_node.get("document_frequency") if aidd_node else 0,
            "idf": aidd_node.get("idf") if aidd_node else None,
            "louvain_community_skill_count": len(aidd_community),
            "louvain_community_skills": [node_names[item] for item in sorted(aidd_community)],
            "min_cluster_skills": 3,
            "emerging_seed_min_df": 20,
        },
        "top_k": [
            {
                "rank": rank,
                "stable_candidate_id": row["stable_candidate_id"],
                "score": row["overall_score"],
                "skills": row["required_skills"],
                "quality_flags": row["quality_flags"],
            }
            for rank, row in enumerate(candidates[:10], start=1)
        ],
        "runtime_seconds": round(runtime_seconds, 3),
    }


def scan_no_aidd_literal_dependency(paths: Iterable[Path]) -> dict[str, Any]:
    token = "aidd"
    hits = []
    for path in paths:
        text = path.read_text(encoding="utf-8").casefold()
        if token in text:
            hits.append(str(path.relative_to(ROOT)).replace("\\", "/"))
    return {
        "passed": not hits,
        "scanned": [str(path.relative_to(ROOT)).replace("\\", "/") for path in paths],
        "literal_hits": hits,
        "note": "Execution/report scripts are excluded because they audit the named AIDD case; algorithm and score modules must be literal-free.",
    }


def render_markdown(report: dict[str, Any]) -> str:
    replay = report["p4_aidd_strict_replay"]
    verdict = report["verdict"]
    hit = replay["aidd_hits"][0] if replay["aidd_hits"] else None
    lines = [
        "# Phase 0–4 发现层验证",
        "",
        f"- 结论：**{verdict['status']}**。{verdict['summary']}",
        f"- 全量严格回放：{replay['record_count']} 条 2022–2023 JD；2023 独立统计单元 {replay['target_window_independent_jd_count']} 条。",
        f"- 技能图：{replay['node_count']} 个节点、{replay['edge_count']} 条边；{replay['community_count']} 个候选能力簇。",
        f"- 双通道：Louvain {replay['louvain_candidate_count']} 个，Emerging-seed {replay['emerging_candidate_count']} 个。",
        f"- T15：目标年从 {replay['duplicate_aware']['target']['raw_record_count']} 条折叠为 {replay['duplicate_aware']['target']['independent_jd_unit_count']} 个独立单元。",
        f"- 严格时间隔离：{replay['strict_historical_backtest']}；未来记录参与发现：{replay['future_records_used_for_discovery']}。",
    ]
    if hit:
        lines.extend([
            f"- AIDD：自然召回，排名 {hit['rank']}，通道 {hit['cluster_method']}，独立支持 {hit['support']['support_jd_count']}，门槛通过 {hit['candidate_gate_passed']}。",
            f"- AIDD 能力簇：{'、'.join(hit['skills'] + hit['bonus_skills'])}。",
        ])
    else:
        lines.append("- AIDD：未进入候选队列；发现层不能判为成立。")
        diagnostic = replay["aidd_recall_diagnostic"]
        lines.extend([
            "",
            "## AIDD 未召回根因",
            "",
            f"- AIDD 标准技能节点已入图，独立 DF={diagnostic['target_independent_df']}，IDF={diagnostic['idf']}。",
            f"- Louvain 社区仅 {diagnostic['louvain_community_skill_count']} 个技能（{'、'.join(diagnostic['louvain_community_skills'])}），未达到 min_cluster_skills={diagnostic['min_cluster_skills']}。",
            f"- Emerging-seed 要求 DF>={diagnostic['emerging_seed_min_df']}，AIDD 未达到，因此第二通道也未补回。",
            "- 按冻结方案不得为 AIDD 单独降阈值。",
        ])
    extraction = report.get("extraction_audit") or {}
    local_semantic = extraction.get("local_batch_semantic") or {}
    extraction_note = (
        "完整 Batch-local 通道启用了本地 BGE；外部 API 调用为零。"
        if local_semantic.get("enabled") else
        "本次为关闭本地 BGE 的保守消融，只使用规则、正式候选字典和证据门控。"
    )
    lines.extend([
        "",
        "本轮只验证技能图、Louvain + Emerging-seed 与 5D 候选排序。它不证明 AIDD 已形成独立岗位；岗位边界必须留待 Phase 5 之后的职责证据、反证治理和人工审核。",
        "",
        extraction_note,
        "",
    ])
    return "\n".join(lines)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="v3.0 Phase 0--4 discovery validation")
    parser.add_argument("--structured-input", default=str(DEFAULT_STRUCTURED))
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT))
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    structured = Path(args.structured_input).resolve()
    output = Path(args.output_dir).resolve()
    if output.exists():
        raise FileExistsError(f"Refusing to overwrite validation freeze: {output}")
    output.mkdir(parents=True)

    baseline = phase0_baseline()
    (output / "phase0_frozen_baseline.json").write_text(
        json.dumps(baseline, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    t15, t15_audit = load_t15_map({2022, 2023})
    extraction_manifest = structured.parent / "run_manifest.json"
    extraction_audit = read_json(extraction_manifest) if extraction_manifest.exists() else {
        "status": "manifest_unavailable",
        "structured_input": str(structured),
    }
    input_path = output / "p4_discovery_input_2022_2023_t15.jsonl"
    input_audit = build_discovery_input(structured, input_path, t15)

    config = DiscoveryConfig()
    replay_dir = output / "p4_aidd_strict_replay_2023"
    started = time.perf_counter()
    run_pipeline(input_path, replay_dir, config, target_year=2023, discovery_only=True)
    replay = metrics(replay_dir, time.perf_counter() - started)

    literal_audit = scan_no_aidd_literal_dependency([
        ROOT / "src" / "discovery" / "new_job_discovery.py",
        ROOT / "src" / "analytics" / "job_ability_evolution.py",
    ])
    aidd_gate_hits = [row for row in replay["aidd_hits"] if row["candidate_gate_passed"]]
    contract_checks = {
        "full_target_window": replay["target_window_raw_jd_count"] >= 20,
        "graph_nonempty": replay["node_count"] > 0 and replay["edge_count"] > 0,
        "louvain_operational": replay["louvain_candidate_count"] > 0,
        "emerging_channel_operational": replay["emerging_candidate_count"] > 0,
        "strict_asof": replay["strict_historical_backtest"] and not replay["future_records_used_for_discovery"],
        "duplicate_map_consumed": input_audit["t15_mapped_record_count"] == input_audit["record_count"],
        "duplicate_collapse_observed": replay["duplicate_aware"]["target"]["duplicate_rows_excluded_from_statistics"] > 0,
        "aidd_natural_candidate_recalled": bool(aidd_gate_hits),
        "no_aidd_literal_in_algorithm": literal_audit["passed"],
    }
    established = all(contract_checks.values())
    verdict = {
        "status": "成立" if established else "不成立",
        "discovery_layer_established": established,
        "summary": (
            "AIDD 能力结构由通用双通道自然进入候选排名，且严格时间与复制治理检查通过。"
            if established else
            "至少一项发现层硬证据未通过；不能仅凭非空图或放宽阈值宣称成立。"
        ),
        "contract_checks": contract_checks,
        "scope": "Discovery only; no responsibility enrichment, new-job boundary decision, governance, or formal asset write.",
    }
    report = {
        "phase": "P0-P4",
        "phase0_frozen_baseline": baseline,
        "extraction_audit": extraction_audit,
        "p1_strict_data_view": {
            "target_year": 2023,
            "years_read": [2022, 2023],
            "future_years_forbidden": [2024, 2025, 2026],
            "future_records_used_for_discovery": False,
        },
        "p2_t15_duplicate_audit": t15_audit,
        "p2_input_audit": input_audit,
        "p3_score_version": "unified_v2",
        "p4_aidd_strict_replay": replay,
        "algorithm_literal_audit": literal_audit,
        "verdict": verdict,
    }
    (output / "P0_P4_discovery_layer_validation.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    (output / "P0_P4_discovery_layer_validation.md").write_text(
        render_markdown(report), encoding="utf-8"
    )
    (output / "P0_P4_aidd_recall_root_cause.json").write_text(
        json.dumps(replay["aidd_recall_diagnostic"], ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
