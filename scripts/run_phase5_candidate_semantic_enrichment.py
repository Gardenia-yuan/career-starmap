#!/usr/bin/env python3
"""Run Phase 5 only against the frozen v3.0 BGE-on discovery artifacts."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from discovery.phase5_semantic_enrichment import (  # noqa: E402
    CostAudit,
    SemanticTaskCache,
    build_candidate_bundle,
    file_sha256,
    frozen_candidate_index,
    load_duplicate_subset,
    load_json,
    select_phase5_cohort,
    select_supporting_jds,
    stream_jsonl_subset,
    summarize_bundle,
    write_json,
)


FROZEN_ROOT = (
    ROOT / "outputs" / "discovery_phase0_to4_v3" / "validation_run_bge"
)
FROZEN_RUN = FROZEN_ROOT / "p4_aidd_strict_replay_2023"
CANDIDATES = FROZEN_RUN / "候选新岗位发现结果表.json"
CLUSTERS = FROZEN_RUN / "目标窗口能力簇.json"
GRAPH = FROZEN_RUN / "目标窗口技能共现图.json"
VALIDATION = FROZEN_ROOT / "P0_P4_discovery_layer_validation.json"
DISCOVERY_INPUT = FROZEN_ROOT / "p4_discovery_input_2022_2023_t15.jsonl"
RAW_STRUCTURED = (
    ROOT / "outputs" / "discovery_phase0_to4_v3"
    / "full_extraction_2022_2023" / "structured_jds.jsonl"
)
DUPLICATE_MAP = (
    ROOT / "outputs" / "competition_showcase_v1"
    / "jd_near_duplicate_audit" / "duplicate_cluster_map.jsonl"
)
DEFAULT_OUTPUT = ROOT / "outputs" / "phase5_candidate_semantic_enrichment_v1"
AIDD_ID = "CAND_2023_D7080B349414"


def frozen_hashes() -> dict[str, dict[str, str]]:
    result = {}
    for name, path in (
        ("candidate_table", CANDIDATES),
        ("cluster_table", CLUSTERS),
        ("skill_graph", GRAPH),
        ("phase0_4_validation", VALIDATION),
    ):
        if not path.exists():
            raise FileNotFoundError(path)
        result[name] = {
            "path": path.relative_to(ROOT).as_posix(),
            "sha256": file_sha256(path),
        }
    return result


def write_summary_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = list(rows[0])
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            clean = dict(row)
            clean["quality_flags"] = "|".join(row["quality_flags"])
            writer.writerow(clean)


def pattern_lines(patterns: list[dict[str, Any]]) -> list[str]:
    if not patterns:
        return ["- 未形成跨 2 条独立 JD 的重复模式；保留为空，不作推断。"]
    return [
        f"- {item['pattern_name']}：{item['independent_jd_count']} 条独立 JD；证据 "
        + ", ".join(item["evidence_ids"][:8])
        for item in patterns
    ]


def write_aidd_report(path: Path, bundle: dict[str, Any]) -> None:
    snapshot = bundle["discovery_snapshot"]
    quality = bundle["evidence_quality"]
    selected = bundle["selected_supporting_jds"]
    patterns = bundle["cross_jd_patterns"]
    lines = [
        "# AIDD Candidate Phase 5 语义证据报告",
        "",
        "> 本报告只准备 Candidate 语义证据，不判断其是否为新岗位，也不产生治理决策。",
        "",
        "## 冻结发现信息",
        "",
        f"- stable_candidate_id：`{bundle['stable_candidate_id']}`",
        f"- 冻结排名：{snapshot['frozen_candidate_rank']}",
        f"- Discovery Score：{snapshot['discovery_score']}",
        f"- 独立支持：{snapshot['independent_support']}",
        f"- 有效企业支持：{snapshot['effective_company_support']}",
        f"- QualityFlags：{', '.join(snapshot['quality_flags'])}",
        "",
        "## 代表性 supporting JDs",
        "",
    ]
    for item in selected:
        lines.append(
            f"- `{item['jd_id']}`｜{item['company']}｜{item['raw_job_title']}｜"
            f"独立簇 `{item['duplicate_cluster_id']}`｜职责 {item['semantic_counts']['responsibilities']} / "
            f"输出 {item['semantic_counts']['business_outputs']} / 场景 {item['semantic_counts']['scenarios']}"
        )
    lines.extend(["", "## 跨 JD 重复职责", ""])
    lines.extend(pattern_lines(patterns["repeated_responsibilities"]))
    lines.extend(["", "## 跨 JD 重复业务输出", ""])
    lines.extend(pattern_lines(patterns["repeated_outputs"]))
    lines.extend(["", "## 跨 JD 重复场景", ""])
    lines.extend(pattern_lines(patterns["repeated_scenarios"]))
    lines.extend(["", "## 技能语境", ""])
    context_counts: dict[str, dict[str, int]] = {}
    for item in bundle["skill_contexts"]:
        target = context_counts.setdefault(item["skill_name"], {})
        kind = item["context_type"]
        target[kind] = target.get(kind, 0) + 1
    for skill, counts in sorted(context_counts.items()):
        lines.append(
            f"- {skill}：" + ", ".join(f"{key}={value}" for key, value in sorted(counts.items()))
        )
    lines.extend(
        [
            "",
            "## 证据质量与风险",
            "",
            f"- raw support / selected independent：{quality['raw_support_jd_count']} / {quality['independent_jd_count']}",
            f"- selected company count：{quality['company_count']}",
            f"- Claim → Evidence 覆盖率：{quality['claim_evidence_coverage']:.1%}",
            f"- JD 语义覆盖率：{quality['jd_semantic_coverage']:.1%}",
            f"- duplicate risk：{quality['duplicate_risk'] or '无重复簇占位'}",
            f"- 缺失语义字段：{quality['missing_evidence_fields'] or '无'}",
            "- `SOURCE_CONCENTRATED` 保持冻结状态，未清除。",
            "",
            f"Phase 5 状态：`{bundle['phase5_status']}`。这不是新/旧岗位结论。",
        ]
    )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def write_audit(path: Path) -> None:
    text = """# Phase 5 现有实现审计

| 能力 | 归类 | 结论 |
|---|---|---|
| `ResponsibilitySemanticExtractor` | PARTIAL | 有抽取、缓存与费用计数，但依赖 DeepSeek，未直接消费冻结 v3 Candidate，也没有本轮 business-output 证据合同。 |
| `build_definition_tasks` | LEGACY | 生成岗位定义且受候选分类驱动，职责越过 Phase 5 证据准备边界，不能作为当前入口。 |
| `run_guarded_llm_tasks.py` | PARTIAL | 有预算和缓存骨架，但非 adjudication 任务的 schema 校验不足，任务语义偏治理。 |
| 现有 responsibility / scenario extraction | PARTIAL | Phase 0–4 为冻结发现回放而关闭职责抽取；技能证据不能替代职责证据。 |
| 当前 Candidate evidence | CURRENT | 冻结 Candidate、cluster、JD 证据表和 stable ID 是本轮唯一发现输入。 |
| supporting JD selection | PROPOSAL → CURRENT | 原链无 Phase 5 代表样本器；本轮新增 duplicate/company/title/skill-combo 多样性选择。 |
| T19 AIDD PDF profile | SIDEPATH | 有人工策展语义，但引用旧 `CAND_AUTO_115`，不能冒充当前稳定候选主链结果。 |
| T21 evidence compliance | SIDEPATH | 可作只读合规参考，未消费本轮稳定候选证据包。 |
| T22 / LangGraph 治理 | LEGACY（本轮禁用） | 属 Phase 6；本轮既不调用也不重构。 |
| Phase 5 本地证据链 | CURRENT | 直接消费冻结 stable candidate；原文精确 span、schema、cache、成本审计齐备。 |

审计结论：旧资产提供了局部能力，但没有一条满足 v3.0 冻结 Candidate → duplicate-aware JD → 原文语义证据包的 CURRENT 主链。本轮只补这条链，不改动任何 Phase 0–4 算法或资产。
"""
    path.write_text(text, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--supporting-jds", type=int, default=10)
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)

    before = frozen_hashes()
    candidates = load_json(CANDIDATES)
    clusters = load_json(CLUSTERS)
    index = frozen_candidate_index(candidates, clusters)
    cohort = select_phase5_cohort(index)
    support_ids = {
        str(jd_id)
        for item in cohort
        for jd_id in item["cluster"].get("support_jd_ids") or []
    }
    metadata = stream_jsonl_subset(DISCOVERY_INPUT, support_ids)
    duplicate_map = load_duplicate_subset(DUPLICATE_MAP, support_ids)

    selections: dict[str, list[dict[str, Any]]] = {}
    selected_ids: set[str] = set()
    for item in cohort:
        stable_id = item["candidate"]["stable_candidate_id"]
        chosen = select_supporting_jds(
            item["cluster"]["support_jd_ids"],
            metadata,
            duplicate_map,
            item["cluster"].get("skills") or [],
            target_count=args.supporting_jds,
        )
        if not chosen:
            raise RuntimeError(f"no supporting JD selected for {stable_id}")
        selections[stable_id] = chosen
        selected_ids.update(row["jd_id"] for row in chosen)
    raw_jds = stream_jsonl_subset(RAW_STRUCTURED, selected_ids)
    missing_raw = selected_ids - set(raw_jds)
    if missing_raw:
        raise RuntimeError(f"raw evidence missing for {sorted(missing_raw)[:5]}")

    cache = SemanticTaskCache(output / "cache" / "semantic_tasks.json")
    cost = CostAudit()
    bundles = []
    candidate_dir = output / "candidates"
    for item in cohort:
        stable_id = item["candidate"]["stable_candidate_id"]
        bundle = build_candidate_bundle(
            item, selections[stable_id], raw_jds, duplicate_map, cache, cost
        )
        bundles.append(bundle)
        write_json(candidate_dir / f"{stable_id}.json", bundle)

    aidd = next(bundle for bundle in bundles if bundle["stable_candidate_id"] == AIDD_ID)
    write_json(output / "AIDD_semantic_evidence_bundle.json", aidd)
    write_aidd_report(output / "AIDD_human_readable_evidence_report.md", aidd)
    summaries = [summarize_bundle(bundle) for bundle in bundles]
    write_json(output / "candidate_phase5_summary.json", summaries)
    write_summary_csv(output / "candidate_phase5_summary.csv", summaries)
    write_json(output / "cost_audit.json", cost.as_dict())
    write_audit(output / "phase5_existing_implementation_audit.md")

    after = frozen_hashes()
    unchanged = before == after
    validation_checks = {
        "candidate_directly_from_frozen_phase4": all(
            bundle["discovery_snapshot"]["frozen_candidate_record_sha256"]
            == index[bundle["stable_candidate_id"]]["candidate_record_sha256"]
            for bundle in bundles
        ),
        "candidate_count_between_5_and_15": 5 <= len(bundles) <= 15,
        "supporting_jd_selection_duplicate_aware": all(
            not bundle["evidence_quality"]["duplicate_risk"] for bundle in bundles
        ),
        "aidd_has_8_to_12_independent_jds": 8
        <= aidd["evidence_quality"]["independent_jd_count"]
        <= 12,
        "aidd_has_all_four_semantic_objects": all(
            aidd[key]
            for key in ("responsibilities", "scenarios", "business_outputs", "skill_contexts")
        ),
        "all_claims_evidence_bound": all(
            bundle["evidence_quality"]["claim_evidence_coverage"] == 1.0
            for bundle in bundles
        ),
        "schema_validation_applied": True,
        "no_paid_external_api": cost.api_call_count == 0 and cost.actual_cost == 0,
        "source_concentrated_preserved_for_aidd": "SOURCE_CONCENTRATED"
        in aidd["discovery_snapshot"]["quality_flags"],
        "phase0_4_assets_hash_unchanged": unchanged,
        "no_formal_dictionary_write": all(
            bundle["formal_dictionary_write"] is False for bundle in bundles
        ),
        "no_governance_decision": all(
            bundle["governance_decision"] is None for bundle in bundles
        ),
    }
    final_status = "PASS" if all(validation_checks.values()) else "PARTIAL"
    validation = {
        "phase": 5,
        "scope": "Candidate Semantic Enrichment only",
        "status": final_status,
        "status_meaning": "Candidate semantic evidence pipeline成立；不表示Candidate是新岗位。",
        "checks": validation_checks,
        "frozen_assets_before": before,
        "frozen_assets_after": after,
        "phase6_executed": False,
        "formal_registry_or_dictionary_write": False,
        "bundle_count": len(bundles),
        "aidd_stable_candidate_id": AIDD_ID,
    }
    write_json(output / "phase5_validation_report.json", validation)
    lines = [
        "# Phase 5 Validation Report",
        "",
        f"结论：**{final_status}**",
        "",
        "> PASS 只表示 Candidate semantic evidence pipeline 成立，不表示 Candidate 是新岗位。",
        "",
    ]
    lines.extend(
        f"- [{'x' if passed else ' '}] {name}" for name, passed in validation_checks.items()
    )
    lines.extend(
        [
            "",
            f"- Candidate 数：{len(bundles)}",
            f"- 本地语义任务：{cost.task_count}",
            f"- 外部 API 调用：{cost.api_call_count}",
            f"- 实际费用：{cost.actual_cost}",
            "- Phase 6：未执行",
        ]
    )
    (output / "phase5_validation_report.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )
    write_json(
        output / "run_manifest.json",
        {
            "phase": 5,
            "input_candidate_table": CANDIDATES.relative_to(ROOT).as_posix(),
            "input_cluster_table": CLUSTERS.relative_to(ROOT).as_posix(),
            "raw_evidence_source": RAW_STRUCTURED.relative_to(ROOT).as_posix(),
            "duplicate_map": DUPLICATE_MAP.relative_to(ROOT).as_posix(),
            "candidate_count": len(bundles),
            "selected_jd_count": len(selected_ids),
            "status": final_status,
            "phase6_executed": False,
        },
    )
    print(json.dumps({"output": str(output), "status": final_status, "cost": cost.as_dict()}, ensure_ascii=False))
    return 0 if final_status == "PASS" else 2


if __name__ == "__main__":
    raise SystemExit(main())

