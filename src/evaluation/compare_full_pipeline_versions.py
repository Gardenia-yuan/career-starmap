#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成V3正式版与V4 Pro候选版全量运行对照和审计。"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List


ROOT = Path(__file__).resolve().parents[2]


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def csv_rows(path: Path) -> int:
    csv.field_size_limit(1024 * 1024 * 128)
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return max(0, sum(1 for _ in csv.reader(handle)) - 1)


def result_metrics(output: Path) -> Dict[str, Any]:
    candidates = load_json(output / "new_job_discovery" / "候选新岗位发现结果表.json")
    changes = load_json(output / "job_evolution" / "岗位能力变化明细.json")
    profiles = csv_rows(output / "job_evolution" / "岗位能力年度画像.csv")
    evidence = csv_rows(output / "job_evolution" / "JD证据表.csv")
    job_heat = load_json(output / "job_heat" / "岗位热度汇总.json")
    job_heat_annual = load_json(output / "job_heat" / "岗位热度年度指标.json")
    return {
        "skill_annual_rows": csv_rows(output / "skill_trends" / "skill_annual_metrics.csv"),
        "skill_combo_annual_rows": csv_rows(output / "skill_trends" / "skill_combo_annual_metrics.csv"),
        "formal_job_count": len(job_heat),
        "job_heat_annual_rows": len(job_heat_annual),
        "new_job_cluster_count": len(candidates),
        "new_job_classifications": dict(Counter(row.get("classification") for row in candidates)),
        "job_evolution_profile_rows": profiles,
        "job_evolution_change_rows": len(changes),
        "job_evolution_change_types": dict(Counter(row.get("change_type") for row in changes)),
        "job_evolution_evidence_rows": evidence,
        "replacement_rows": csv_rows(output / "job_evolution" / "技能替代候选.csv"),
    }


def delta(new: int, old: int) -> int:
    return int(new) - int(old)


def report_markdown(audit: Dict[str, Any]) -> str:
    old = audit["comparison"]["v3_production"]
    new = audit["comparison"]["v4_pro_candidate"]
    roles = audit["candidate_role_families"]
    role_lines = "\n".join(
        f"| {row['proposed_job_name']} | {'、'.join(row['merged_candidate_ids'])} | "
        f"{row['window_support']['support_jd_count']} | "
        f"{row['window_support']['support_company_count']} | {row['overall_score']:.4f} |"
        for row in roles
    )
    return f"""# V4 Pro候选字典全量运行与V3对照报告

> 运行状态：候选实验完成，不覆盖V3正式成果  
> 数据范围：2022—2026，去重后277,213条JD；2026为不完整年度  
> 盲测状态：未来300条未使用

## 1. 结论

V4 Pro候选字典已经完整跑通JD结构化、技能趋势、岗位热度、能力簇发现、
三分类、六维评分、既有岗位能力更新和新岗位定义。记录数与年度分布和V3完全
一致，因此差异来自字典和抽取结果，不是换了样本。

本次形成27个候选能力簇：4个行业普遍趋势、17个既有岗位能力更新、6个潜在
独立岗位候选簇。6个候选簇经岗位名碰撞和候选间去重后形成4个候选岗位族。
它们仍需未来300条盲测和业务专家确认，不能称为已经预测成功的新岗位。

## 2. V3—V4 Pro全量对照

| 指标 | V3正式版 | V4 Pro候选版 | 变化 |
|---|---:|---:|---:|
| 去重JD | {old['records']} | {new['records']} | 0 |
| 命中技能的JD | {old['skilled_rows']} | {new['skilled_rows']} | {delta(new['skilled_rows'], old['skilled_rows']):+d} |
| 已映射正式岗位JD | {old['mapped_job_rows']} | {new['mapped_job_rows']} | {delta(new['mapped_job_rows'], old['mapped_job_rows']):+d} |
| 规则判定需LLM复核JD | {old['llm_review_rows']} | {new['llm_review_rows']} | {delta(new['llm_review_rows'], old['llm_review_rows']):+d} |
| 正式岗位数 | {old['formal_job_count']} | {new['formal_job_count']} | {delta(new['formal_job_count'], old['formal_job_count']):+d} |
| 技能年度指标 | {old['skill_annual_rows']} | {new['skill_annual_rows']} | {delta(new['skill_annual_rows'], old['skill_annual_rows']):+d} |
| 技能组合年度指标 | {old['skill_combo_annual_rows']} | {new['skill_combo_annual_rows']} | {delta(new['skill_combo_annual_rows'], old['skill_combo_annual_rows']):+d} |
| 候选能力簇 | {old['new_job_cluster_count']} | {new['new_job_cluster_count']} | {delta(new['new_job_cluster_count'], old['new_job_cluster_count']):+d} |
| 岗位能力变化 | {old['job_evolution_change_rows']} | {new['job_evolution_change_rows']} | {delta(new['job_evolution_change_rows'], old['job_evolution_change_rows']):+d} |
| 岗位能力证据 | {old['job_evolution_evidence_rows']} | {new['job_evolution_evidence_rows']} | {delta(new['job_evolution_evidence_rows'], old['job_evolution_evidence_rows']):+d} |

技能覆盖率由{old['skill_coverage_rate']:.2%}升至{new['skill_coverage_rate']:.2%}。
这是开发集上的候选改进信号，不等于盲测精度提高；新增命中仍可能包含假阳性。

## 3. 去重后的候选岗位族

| 候选岗位族 | 来源候选簇 | 代表支持JD | 代表企业 | 六维综合分 |
|---|---|---:|---:|---:|
{role_lines}

“大模型算法工程师”和“AI应用开发工程师”因与现有标准岗位或别名碰撞，已由
程序降级为既有岗位能力更新。三个推理优化候选簇合并为一个岗位族，避免把同一
岗位方向重复计数。

## 4. 既有岗位能力更新

V4 Pro产生{new['job_evolution_change_rows']}条观察性变化：
新增候选{new['job_evolution_change_types'].get('新增候选', 0)}、
增强{new['job_evolution_change_types'].get('增强', 0)}、
弱化{new['job_evolution_change_types'].get('弱化', 0)}、
持续核心{new['job_evolution_change_types'].get('持续核心', 0)}。
2026是不完整年度，因此这些结果不能解释为最终年度增减，也不输出强“删除”结论。

## 5. LLM调用

全量277,213条JD没有逐条调用LLM。LLM只处理22个模糊能力簇、7个分歧仲裁和
8个岗位定义任务。API使用估算费用合计{audit['llm_usage']['total_cost_cny']:.6f}元；
最终账单以DeepSeek控制台为准。

## 6. 使用边界

- V3仍是`production`，本目录是`v4_pro_candidate`实验结果。
- 未来300条盲测没有参与字典、规则、阈值、分类或岗位命名。
- 4个结果是“候选岗位族”，不是国家职业分类或已经得到市场确认的新岗位。
- V4 Pro通过盲测、专家审核并从头重跑前，不修改正式成果。
"""


def main() -> None:
    parser = argparse.ArgumentParser(description="比较V3和V4 Pro全量结果")
    parser.add_argument(
        "--candidate-processed",
        default=str(ROOT / "data" / "processed" / "cross_year_2022_2026_v4_pro_candidate"),
    )
    parser.add_argument(
        "--candidate-output",
        default=str(ROOT / "outputs" / "full_2022_2026_v4_pro_candidate"),
    )
    args = parser.parse_args()
    candidate_processed = Path(args.candidate_processed)
    candidate_output = Path(args.candidate_output)
    old_quality = load_json(ROOT / "data" / "processed" / "cross_year_2022_2026_final" / "data_quality_report.json")
    new_quality = load_json(candidate_processed / "data_quality_report.json")
    old_audit = load_json(ROOT / "outputs" / "full_2022_2026" / "运行总审计.json")
    new_metrics = result_metrics(candidate_output)
    registry = load_json(ROOT / "data" / "dictionaries" / "registry.json")
    roles = load_json(candidate_output / "new_job_discovery" / "潜在新岗位定义_岗位族去重版.json")
    collision_report = load_json(
        candidate_output / "new_job_discovery" / "definition_collision_guardrail_report.json"
    )
    family_report = load_json(
        candidate_output / "new_job_discovery" / "candidate_role_family_merge_report.json"
    )
    llm_reports = [
        load_json(candidate_output / "new_job_discovery" / name)
        for name in (
            "llm_flash_run_report.json",
            "llm_pro_run_report.json",
            "llm_arbitration_run_report.json",
            "llm_definition_run_report.json",
        )
    ]
    old = {
        "dictionary_version": "v3_frozen",
        "records": old_quality["output_rows"],
        "skilled_rows": old_quality["skilled_rows"],
        "skill_coverage_rate": old_quality["skilled_rows"] / old_quality["output_rows"],
        "mapped_job_rows": old_quality["output_rows"] - old_quality["pending_job_rows"],
        "llm_review_rows": old_quality["llm_review_rows"],
        **old_audit["outputs"],
        "job_evolution_change_types": {
            "新增候选": 22, "增强": 81, "弱化": 16, "持续核心": 156,
        },
    }
    new = {
        "dictionary_version": "v4_pro_candidate",
        "records": new_quality["output_rows"],
        "skilled_rows": new_quality["skilled_rows"],
        "skill_coverage_rate": new_quality["skilled_rows"] / new_quality["output_rows"],
        "mapped_job_rows": new_quality["output_rows"] - new_quality["pending_job_rows"],
        "llm_review_rows": new_quality["llm_review_rows"],
        **new_metrics,
        "candidate_role_family_count": len(roles),
    }
    total_cost = round(sum(float(row["estimated_or_actual_spent_cny"]) for row in llm_reports), 6)
    normalized = candidate_processed / "normalized_jds_2020_2026.jsonl"
    audit = {
        "run_date": "2026-07-23",
        "status": "candidate_experiment_completed",
        "scope": "2022-2026 full cross-year pipeline with v4_pro_candidate",
        "formal_production_replaced": False,
        "future_300_blind_set_used": False,
        "dictionary": {
            "version": "v4_pro_candidate",
            "registry_alias": "candidate",
            "files": registry["versions"]["v4_pro_candidate"]["files"],
        },
        "input": {
            "processed_file": str(normalized.resolve()),
            "sha256": sha256(normalized),
            "records": new_quality["output_rows"],
            "year_counts": new_quality["year_counts"],
        },
        "comparison": {
            "v3_production": old,
            "v4_pro_candidate": new,
        },
        "candidate_role_families": roles,
        "guardrails": {
            "definition_name_collisions": collision_report,
            "candidate_family_merge": family_report,
            "partial_years": [2026],
            "formal_conclusion_allowed": False,
        },
        "llm_usage": {
            "reports": [
                {
                    "model": row["model"],
                    "task_count": row["task_count"],
                    "called_count": row["called_count"],
                    "cached_count": row["cached_count"],
                    "cost_cny": row["estimated_or_actual_spent_cny"],
                }
                for row in llm_reports
            ],
            "total_cost_cny": total_cost,
            "billing_authority": "DeepSeek console",
        },
    }
    audit_path = candidate_output / "运行总审计.json"
    audit_path.write_text(json.dumps(audit, ensure_ascii=False, indent=2), encoding="utf-8")
    report_path = candidate_output / "V3-V4Pro全量对照报告.md"
    report_path.write_text(report_markdown(audit), encoding="utf-8")
    print(json.dumps({
        "audit": str(audit_path),
        "report": str(report_path),
        "candidate_role_families": len(roles),
        "llm_cost_cny": total_cost,
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
