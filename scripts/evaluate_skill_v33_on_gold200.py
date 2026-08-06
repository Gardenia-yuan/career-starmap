#!/usr/bin/env python3
"""技能抽取评测 — 全量 restored_v3_2_v3_3 (keyword + BGE + Flash + Pro + normalization)

字典: skill_dictionary_human_editable_final_no_redirects_review_applied.json
评测集: ChallengeCup_latest_gold_200_v20260805_final_latest_gold_only.xlsx
"""

from __future__ import annotations

import csv
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import openpyxl

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from pipeline.restored_skill_v33 import tiered_skill_extraction_eval as tiered
from common.deepseek_client import DeepSeekConfig

# ── 路径 ──────────────────────────────────────────────────
DELIVERABLES = ROOT / "deliverables" / "dictionary_gold_alignment_review_20260804"
SKILL_DICT = ROOT / "技能字典审核" / "02_第一轮结果" / "skill_dictionary_human_editable_final_no_redirects_review_applied.json"
XLSX = DELIVERABLES / "01_评测集" / "ChallengeCup_latest_gold_200_v20260805_final_latest_gold_only.xlsx"
OUTPUT = ROOT / "outputs" / "evaluation" / "skill_v33_on_gold_200"
CSV_DIR = OUTPUT / "csv"

# ── XLSX → CSV（tiered 模块期望 CSV 输入）──────────────────
def xlsx_to_skill_csv() -> Path:
    CSV_DIR.mkdir(parents=True, exist_ok=True)
    csv_path = CSV_DIR / "gold_200_skill_input.csv"
    wb = openpyxl.load_workbook(XLSX)
    ws = wb.worksheets[1]
    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=["测试ID", "招聘岗位", "职位描述"])
        writer.writeheader()
        for r in range(2, ws.max_row + 1):
            tid = str(ws.cell(r, 1).value or "")
            if not tid:
                continue
            writer.writerow({
                "测试ID": tid,
                "招聘岗位": str(ws.cell(r, 7).value or ""),
                "职位描述": str(ws.cell(r, 18).value or ""),
            })
    return csv_path


# ── 加载金标 ──────────────────────────────────────────────
def load_gold_skills() -> dict[str, set[str]]:
    """返回 {test_id: {standard_skill_id, ...}}"""
    wb = openpyxl.load_workbook(XLSX)
    ws = wb.worksheets[1]
    gold = {}
    for r in range(2, ws.max_row + 1):
        tid = str(ws.cell(r, 1).value or "")
        if not tid:
            continue
        ids = str(ws.cell(r, 22).value or "")
        gold[tid] = {sid.strip() for sid in ids.split("|") if sid.strip()}
    return gold


def safe_ratio(n, d):
    return n / d if d else 0.0


# ── 主流程 ────────────────────────────────────────────────
def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")

    print("=" * 70)
    print("技能抽取评测 — restored_v3_2_v3_3 (keyword+BGE+Flash+Pro)")
    print("=" * 70)

    # 1. 准备输入 CSV
    print(f"\n[1/5] 准备输入 CSV...")
    csv_path = xlsx_to_skill_csv()
    print(f"   {csv_path}")

    # 2. 加载金标
    print(f"[2/5] 加载金标技能...")
    gold = load_gold_skills()
    print(f"   {len(gold)} 条")
    total_gold = sum(len(v) for v in gold.values())
    print(f"   金标技能出现总次数: {total_gold}")

    # 3. 配置 tiered 模块（用自定义字典路径）
    print(f"[3/5] 配置 tiered 模块...")
    tiered.DICT = SKILL_DICT
    tiered.TEST = csv_path
    tiered.OUT = OUTPUT
    tiered.CACHE = OUTPUT / "cache"
    tiered.FLASH_CACHE = tiered.CACHE / "flash"
    tiered.PRO_CACHE = tiered.CACHE / "pro"
    tiered.RESCUE_CACHE = tiered.CACHE / "low_confidence_review"
    tiered.PREPARED = OUTPUT / "prepared_candidates.json"
    tiered.FLASH_OUTPUT = OUTPUT / "flash_predictions.json"
    tiered.PRO_OUTPUT = OUTPUT / "pro_predictions.json"
    tiered.FINAL_OUTPUT = OUTPUT / "tiered_predictions.json"
    tiered.RESCUE_OUTPUT = OUTPUT / "low_confidence_review_predictions.json"
    tiered.RESCUED_FINAL_OUTPUT = OUTPUT / "tiered_predictions_generalized_review.json"
    OUTPUT.mkdir(parents=True, exist_ok=True)
    tiered.CACHE.mkdir(parents=True, exist_ok=True)
    tiered.FLASH_CACHE.mkdir(parents=True, exist_ok=True)
    tiered.PRO_CACHE.mkdir(parents=True, exist_ok=True)
    tiered.RESCUE_CACHE.mkdir(parents=True, exist_ok=True)

    # 4. 运行抽取
    print(f"[4/5] 运行技能抽取 (keyword → BGE → Flash → Pro → norm)...")
    print(f"   字典: {SKILL_DICT.name}")
    print(f"   测试集: {csv_path.name}")

    # Step A: prepare (keyword + BGE candidates)
    print(f"   A. 准备候选...")
    prepared = tiered.prepare_extraction(csv_path, SKILL_DICT)
    kw_total = sum(len(item["keyword_candidates"]) for item in prepared)
    vec_total = sum(len(item["vector_candidates"]) for item in prepared)
    print(f"      关键词候选: {kw_total}, 向量候选: {vec_total}")
    tiered.PREPARED.write_text(json.dumps(prepared, ensure_ascii=False, indent=2), encoding="utf-8")

    # Step B: Flash extraction
    print(f"   B. Flash 开放抽取...")
    flash_config = DeepSeekConfig.load(ROOT / "config" / "llm.deepseek.json")
    flash_items = tiered.run_flash_extraction(prepared, flash_config)
    preds_by_id = {item["test_id"]: item.get("skills", []) for item in flash_items}
    tiered.FLASH_OUTPUT.write_text(json.dumps({"items": flash_items}, ensure_ascii=False, indent=2), encoding="utf-8")

    # Step C: Pro review for low confidence
    print(f"   C. Pro 复核低置信度...")
    pro_config_path = ROOT / "config" / "llm.deepseek.pro.json"
    pro_config = DeepSeekConfig.load(pro_config_path) if pro_config_path.exists() else flash_config
    reviewed = tiered.run_low_confidence_review(flash_items, prepared, pro_config)
    tiered.RESCUE_OUTPUT.write_text(json.dumps({"items": reviewed}, ensure_ascii=False, indent=2), encoding="utf-8")

    # Step D: Normalization
    print(f"   D. 归一化...")
    pred_by_id = {item["test_id"]: item.get("skills", []) for item in reviewed}
    _, pred_by_id = tiered.attach_standard_mappings({}, pred_by_id)

    # Step E: 物化输出
    final_skills = {}
    for test_id, skills in pred_by_id.items():
        norm = []
        for skill in skills:
            if float(skill.get("confidence") or 0) < tiered.DEFAULT_CONFIDENCE:
                continue
            for m in (skill.get("_standard_mappings") or []):
                norm.append(m["standard_id"])
        final_skills[test_id] = set(norm)

    # 5. 评测
    print(f"\n[5/5] 评测...")
    tp = fp = fn = 0
    per_row = []
    for tid in gold:
        g = gold[tid]
        p = final_skills.get(tid, set())
        tp += len(g & p)
        fp += len(p - g)
        fn += len(g - p)
        if g != p:
            per_row.append({
                "测试ID": tid,
                "金标技能": "|".join(sorted(g)),
                "预测技能": "|".join(sorted(p)),
                "正确命中": "|".join(sorted(g & p)),
                "假阳性": "|".join(sorted(p - g)),
                "假阴性": "|".join(sorted(g - p)),
            })

    precision = safe_ratio(tp, tp + fp)
    recall = safe_ratio(tp, tp + fn)
    f1 = safe_ratio(2 * precision * recall, precision + recall)

    print(f"\n{'=' * 70}")
    print("[评测结果]")
    print(f"  TP: {tp}  FP: {fp}  FN: {fn}")
    print(f"  Precision: {precision:.4f}")
    print(f"  Recall:    {recall:.4f}")
    print(f"  F1:        {f1:.4f}")
    print(f"  金标技能总数: {total_gold}")
    print(f"  预测技能总数: {tp + fp}")
    print(f"  错误行数: {len(per_row)}")

    # 保存
    metrics = {
        "dictionary": str(SKILL_DICT),
        "test_set": str(XLSX),
        "tp": tp, "fp": fp, "fn": fn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "gold_skill_occurrences": total_gold,
        "predicted_skill_occurrences": tp + fp,
        "error_rows": len(per_row),
    }
    (OUTPUT / "skill_evaluation_metrics.json").write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    if per_row:
        with (OUTPUT / "skill_error_details.csv").open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(per_row[0].keys()))
            w.writeheader()
            w.writerows(per_row)

    print(f"\n[输出] {OUTPUT}")
    print(f"{'=' * 70}")


if __name__ == "__main__":
    main()
