#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""汇总多个时间起点的严格历史遮罩实验，并保留改进前诊断基线。"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List


ROOT = Path(__file__).resolve().parents[2]
EVALUATION = ROOT / "outputs" / "evaluation"
OUTPUT = EVALUATION / "rolling_multi_target_mask"


def load_report(folder: str) -> Dict[str, Any]:
    path = EVALUATION / folder / "多目标遮罩指标.json"
    return json.loads(path.read_text(encoding="utf-8"))


def row(report: Dict[str, Any], version: str) -> Dict[str, Any]:
    target_count = int(
        report.get("capability_emergence_family_count", report["emerging_target_family_count"])
    )
    return {
        "version": version,
        "detection_year": report["detection_year"],
        "validation_years": report["validation_years"],
        "frozen_candidates": report["frozen_candidate_count"],
        "capability_emergence_families": target_count,
        "all_growth_families": report["emerging_target_family_count"],
        "title_growth_only_families": int(report.get("title_growth_only_family_count", 0)),
        "negative_families": report["negative_control_family_count"],
        "hit_at_5": round(report["coverage_at_k"]["5"] * target_count),
        "hit_at_10": round(report["coverage_at_k"]["10"] * target_count),
        "hit_at_20": round(report["coverage_at_k"]["20"] * target_count),
        "coverage_at_5": report["coverage_at_k"]["5"],
        "coverage_at_10": report["coverage_at_k"]["10"],
        "coverage_at_20": report["coverage_at_k"]["20"],
        "negative_coverage_at_5": report["negative_control_coverage_at_k"]["5"],
        "negative_coverage_at_20": report["negative_control_coverage_at_k"]["20"],
        "random_baseline_p_at_5": report["permutation_baseline"]["coverage"]["5"]["empirical_p"],
        "random_baseline_p_at_10": report["permutation_baseline"]["coverage"]["10"]["empirical_p"],
        "min_overlap": report["selection_config"]["min_overlap"],
        "min_similarity": report["selection_config"]["min_weighted_jaccard"],
    }


def pooled(rows: List[Dict[str, Any]], k: int) -> Dict[str, Any]:
    hits = sum(item[f"hit_at_{k}"] for item in rows)
    targets = sum(item["capability_emergence_families"] for item in rows)
    return {
        "hits": hits,
        "targets": targets,
        "coverage": round(hits / max(targets, 1), 4),
    }


def main() -> None:
    baseline = [
        row(load_report("multi_target_mask_2023_strict"), "改进前诊断基线"),
        row(load_report("multi_target_mask_2024_strict"), "改进前诊断基线"),
    ]
    improved = [
        row(load_report("multi_target_mask_2023_strict_v2"), "改进版"),
        row(load_report("multi_target_mask_2024_strict_v2"), "改进版"),
    ]
    report = {
        "experiment": "多时间起点、多目标、含负对照的滚动历史遮罩汇总",
        "validity_grade": "partial_temporal_generalization",
        "llm_called": False,
        "agent_targets_excluded": True,
        "primary_target": "capability_emergence",
        "baseline_note": "旧版未区分能力组合涌现与仅岗位标题增长，只作为故障诊断基线。",
        "baseline_splits": baseline,
        "improved_splits": improved,
        "pooled_improved_at_5": pooled(improved, 5),
        "pooled_improved_at_10": pooled(improved, 10),
        "pooled_improved_at_20": pooled(improved, 20),
        "conclusion": (
            "超大社区递归拆分修复了2023切分的整块丢簇问题：2023在Top10首次显著命中，"
            "2024在Top5和Top20继续显著优于随机基线；但2023的Top5仍为0，"
            "所以当前仍只能认定为部分时间泛化，不能宣称稳定的跨年岗位预测。"
        ),
        "next_validation": [
            "冻结当前代码、阈值、历史快照和候选哈希，等待2027数据进行真正前瞻验证。",
            "增加更早年度原始JD，把滚动检测起点扩展到至少三个。",
            "人工复核未来岗位族合并和能力涌现标签，建立独立金标准。",
            "继续同时报告失败目标、成熟岗位负对照和频率分层随机基线。",
        ],
    }
    OUTPUT.mkdir(parents=True, exist_ok=True)
    (OUTPUT / "滚动遮罩汇总.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    lines: List[str] = [
        "# 多目标滚动历史遮罩实验汇总",
        "",
        "> Agent/智能体岗位标题已从测试目标排除；候选先冻结，未来数据随后揭示；LLM调用为0。",
        "",
        "## 改进版严格结果",
        "",
        "| 检测→验证 | 能力涌现岗位族 | 标题增长但能力未涌现 | 候选数 | Hit@5 | Hit@10 | Hit@20 | 负对照@5 | 随机p@5 / p@10 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for item in improved:
        years = f"{item['detection_year']}→{','.join(map(str, item['validation_years']))}"
        lines.append(
            f"| {years} | {item['capability_emergence_families']} | "
            f"{item['title_growth_only_families']} | {item['frozen_candidates']} | "
            f"{item['hit_at_5']} | {item['hit_at_10']} | {item['hit_at_20']} | "
            f"{item['negative_coverage_at_5']:.2%} | "
            f"{item['random_baseline_p_at_5']:.4f} / {item['random_baseline_p_at_10']:.4f} |"
        )
    p5 = report["pooled_improved_at_5"]
    p10 = report["pooled_improved_at_10"]
    p20 = report["pooled_improved_at_20"]
    lines += [
        "",
        "严格命中定义：至少2个技能重合且历史IDF加权Jaccard≥0.15。主评测对象只包括能力组合本身也显著涌现的岗位族。",
        "",
        "## 结论",
        "",
        report["conclusion"],
        "",
        f"两个切分合计Top5命中{p5['hits']}/{p5['targets']}（{p5['coverage']:.2%}），"
        f"Top10命中{p10['hits']}/{p10['targets']}（{p10['coverage']:.2%}），"
        f"Top20命中{p20['hits']}/{p20['targets']}（{p20['coverage']:.2%}）。",
        "",
        "## 后续验证",
        "",
    ]
    lines.extend(f"- {value}" for value in report["next_validation"])
    (OUTPUT / "多目标滚动历史遮罩结论.md").write_text(
        "\n".join(lines) + "\n", encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
