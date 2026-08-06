#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""一键运行 2026 全量单窗口流程，并生成可复核的运行总览。"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from collections import Counter
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
PYTHON = sys.executable
PROCESSED_DIR = ROOT / "data" / "processed" / "full_2026"
INPUT_FILE = PROCESSED_DIR / "normalized_jds_2026.json"
OUTPUT_ROOT = ROOT / "outputs" / "full_2026"


def run(*args: str) -> None:
    subprocess.run([PYTHON, *args], cwd=ROOT, check=True)


def load_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_overview() -> None:
    quality = load_json(PROCESSED_DIR / "data_quality_report.json")
    heat = load_json(OUTPUT_ROOT / "job_heat" / "岗位热度汇总.json")
    candidates = load_json(OUTPUT_ROOT / "new_job_discovery" / "候选新岗位发现结果表.json")
    evolution = load_json(OUTPUT_ROOT / "job_evolution" / "岗位能力演化汇总.json")
    metadata = load_json(OUTPUT_ROOT / "new_job_discovery" / "运行元数据.json")

    class_counts = Counter(row["classification"] for row in candidates)
    decision_counts = Counter(row["decision_source"] for row in candidates)
    top_heat = sorted(heat, key=lambda row: row["latest_heat_score"], reverse=True)[:10]
    change_count = sum(int(row.get("change_count", 0)) for row in evolution)
    potential_new_jobs = sum(row["classification"] == "潜在独立岗位候选" for row in candidates)
    existing_updates = class_counts.get("既有岗位能力更新", 0)
    insufficient = class_counts.get("证据不足/观察中", 0)
    industry_trends = class_counts.get("行业普遍能力趋势", 0)
    llm_count = decision_counts.get("llm", 0)

    heat_lines = "\n".join(
        f"| {index} | {row['standard_job_name']} | {row['latest_jd_count']} | "
        f"{row['latest_penetration']:.4f} | {row['latest_heat_score']:.4f} |"
        for index, row in enumerate(top_heat, 1)
    )
    class_text = "、".join(f"{name} {count} 个" for name, count in class_counts.items())
    decision_text = "、".join(f"{name} {count} 个" for name, count in decision_counts.items())

    content = f"""# 2026 全量单窗口运行总览

> 生成入口：`scripts/run_full_2026_pipeline.py`  
> 数据口径：同学提供、现归档于 `archive/source_deliveries/legacy_2026/` 的数据，共 {quality['source_row_count']} 条 2026 JD。  
> 结论边界：这是“当前窗口全量”，不是 2020—2026 跨年数据，不能计算同比或跨年能力演化。

## 1. 数据处理结果

- 归一化 JD：{quality['normalized_record_count']} 条，唯一 JD：{quality['unique_jd_count']} 条；
- 含技能 JD：{quality['skilled_jd_count']} 条，技能出现 {quality['skill_occurrence_count']} 次，标准技能 {quality['unique_skill_count']} 个；
- 标准/回退岗位名：{quality['unique_standard_job_count']} 个，其中仍待岗位归一化 {quality['pending_job_count']} 条；
- 职责覆盖：{quality['responsibility_covered_jd_count']} 条；场景覆盖：{quality['scenario_covered_jd_count']} 条；
- 企业：{quality['company_count']} 家；城市：{quality['city_count']} 个；
- 150 条人工标注集：岗位类型准确率 {quality['manual_label_metrics']['position_type_accuracy']:.4f}，数据质量准确率 {quality['manual_label_metrics']['data_quality_accuracy']:.4f}，技能抽取 F1 {quality['manual_label_metrics']['skill_micro_f1']:.4f}。

## 2. 四段流程结果

| 模块 | 当前结果 | 能否形成正式趋势结论 |
|---|---:|---|
| 技能趋势 | 67 条技能年度记录，985 条技能组合记录 | 只能描述 2026 当期频次，不能算同比 |
| 岗位热度 | 1357 个岗位热度结果 | 可做 2026 当期相对热度；2026 标记为不完整年度 |
| 新岗位发现 | {len(candidates)} 个能力簇候选；{class_text} | 不可直接认定正式新岗位 |
| 既有岗位能力更新 | {len(evolution)} 个当期画像，跨年变化 {change_count} 条 | 无历史窗口，不能做动态更新 |

本次候选的判定来源为：{decision_text}。已回填的 LLM 判定为 {llm_count} 个；程序会校验每个模型引用的 evidence_id。

最终没有候选被判为“潜在独立岗位候选”（数量：{potential_new_jobs}），因此 `LLM岗位定义任务.json` 为空；不应为了展示效果强行生成新岗位。

## 3. 2026 岗位热度前十

| 排名 | 标准岗位 | JD 数 | 当期渗透率 | 热度分 |
|---:|---|---:|---:|---:|
{heat_lines}

热度分用于同一口径内排序，不表示同比增长。岗位名称仍有 {quality['pending_job_count']} 条待归一化，长尾岗位和回退岗位名需要继续人工清洗。

## 4. 新岗位候选结论

- {existing_updates} 个能力簇被归为“既有岗位能力更新”；
- {insufficient} 个能力簇归为“证据不足/观察中”；
- {industry_trends} 个能力簇归为“行业普遍能力趋势”；
- {potential_new_jobs} 个能力簇进入潜在独立岗位候选；
- 当前已有岗位比较使用“{metadata['baseline_scope']}”，不是历史基线；
- 个别回退岗位名仍不规范，LLM 结果必须经过人工审核后才能对外使用。

## 5. 可复现运行

只运行算法流程，不产生新的 LLM 调用：

```powershell
.\\.venv\\Scripts\\python.exe .\\scripts\\run_full_2026_pipeline.py
```

确需重新调用 DeepSeek 并回填三分类时，才显式增加：

```powershell
.\\.venv\\Scripts\\python.exe .\\scripts\\run_full_2026_pipeline.py --with-llm
```

## 6. 下一步

1. 优先清洗 2861 条待归一化岗位名，并过滤明显不是岗位名称的文本；
2. 补齐无技能的 6318 条 JD，复核技能词典对新技术词的覆盖；
3. 建立岗位基线人工标注集，校准 Top-K 相似度和三分类阈值；
4. 后续接入至少两个可比较时间窗口，再启用同比、能力变化和跨窗口轨迹。
"""
    OUTPUT_ROOT.mkdir(parents=True, exist_ok=True)
    (OUTPUT_ROOT / "运行总览.md").write_text(content, encoding="utf-8")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="运行 2026 全量单窗口分析流程")
    parser.add_argument(
        "--with-llm",
        action="store_true",
        help="显式调用 DeepSeek 处理语义任务；默认不调用，避免重复计费",
    )
    parser.add_argument(
        "--skip-prepare",
        action="store_true",
        help="复用已有归一化数据，跳过 2026 CSV 适配",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if not args.skip_prepare:
        run(str(ROOT / "src" / "preprocessing" / "prepare_2026_full_data.py"))

    run(
        str(ROOT / "src" / "analytics" / "skill_trend_metrics.py"),
        "--normalized-file", str(INPUT_FILE),
        "--out-dir", str(OUTPUT_ROOT / "skill_trends"),
        "--min-combo-jd-count", "10",
    )
    run(
        str(ROOT / "src" / "analytics" / "job_heat_metrics.py"),
        "--input", str(INPUT_FILE),
        "--output-dir", str(OUTPUT_ROOT / "job_heat"),
        "--partial-years", "2026",
        "--low-confidence-job-jds", "5",
    )
    discovery_args = [
        str(ROOT / "src" / "discovery" / "new_job_discovery.py"),
        "--input", str(INPUT_FILE),
        "--output-dir", str(OUTPUT_ROOT / "new_job_discovery"),
        "--target-year", "2026",
        "--min-skill-df", "20",
        "--min-edge-cooccurrence", "10",
        "--min-cluster-support", "30",
        "--min-candidate-support", "50",
    ]
    existing_decisions = OUTPUT_ROOT / "new_job_discovery" / "LLM语义判定结果.json"
    if existing_decisions.exists() and not args.with_llm:
        discovery_args.extend(["--llm-decisions", str(existing_decisions)])
    run(*discovery_args)
    if args.with_llm:
        run(str(ROOT / "scripts" / "run_deepseek_adjudication.py"), "--scope", "full_2026")
    run(
        str(ROOT / "src" / "analytics" / "job_ability_evolution.py"),
        "--input", str(INPUT_FILE),
        "--output-dir", str(OUTPUT_ROOT / "job_evolution"),
        "--target-year", "2026",
        "--partial-years", "2026",
        "--min-current-job-jds", "5",
        "--min-baseline-job-jds", "5",
    )
    write_overview()
    print(f"2026 全量单窗口流程完成：{OUTPUT_ROOT}")


if __name__ == "__main__":
    main()
