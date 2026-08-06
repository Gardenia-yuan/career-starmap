#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用 v1.5 岗位字典对 200 条金标评测集跑岗位解析，计算 Precision / Recall / F1。

字典: position_dictionary_v1_5_alias_integrated_final.json (standards list 格式)
评测集: ChallengeCup_latest_gold_200_v20260804_v1_5_direct_overwrite.xlsx (统一评测200 sheet)
"""

from __future__ import annotations

import json
import re
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any, Dict, List, Tuple

import openpyxl

# ── 路径 ──────────────────────────────────────────────────
ROOT = Path(__file__).resolve().parents[1]
DELIVERABLES = ROOT / "deliverables" / "dictionary_gold_alignment_review_20260804"
DICT_PATH = DELIVERABLES / "02_当前字典" / "position" / "position_dictionary_v1_5_alias_integrated_final.json"
XLSX_PATH = DELIVERABLES / "01_评测集" / "ChallengeCup_latest_gold_200_v20260804_v1_5_direct_overwrite.xlsx"
OUTPUT_DIR = ROOT / "outputs" / "evaluation" / "position_v1_5_on_gold_200"


# ── 归一化 ────────────────────────────────────────────────
def normalized_key(value: str) -> str:
    """去空白标点、小写化，用于字典键匹配。"""
    return re.sub(r"[\s\-_/（）()【】\[\]·]+", "", value.lower())


# ── 加载字典 ──────────────────────────────────────────────
def load_position_dict(path: Path) -> dict:
    """加载 v1.5 岗位字典，构建别名→标准岗位的查找表。"""
    data = json.loads(path.read_text(encoding="utf-8"))
    standards_list = data.get("standards", [])
    if not standards_list:
        raise ValueError("字典中未找到 standards 列表")

    # alias_key → (standard_id, standard_name)
    exact_lookup: Dict[str, Tuple[str, str]] = {}
    # (alias_key, standard_id, standard_name) 用于子串匹配
    alias_entries: List[Tuple[str, str, str]] = []

    for std in standards_list:
        sid = std["standard_position_id"]
        sname = std["standard_position_name"]
        aliases = std.get("aliases", [])
        # 标准名本身 + 所有别名
        for alias in [sname] + list(aliases):
            key = normalized_key(str(alias))
            if key:
                # 优先保留先出现的（标准名优先于别名）
                if key not in exact_lookup:
                    exact_lookup[key] = (sid, sname)
                alias_entries.append((key, sid, sname))

    # 按长度降序排列，长匹配优先
    alias_entries.sort(key=lambda x: (-len(x[0]), x[0]))
    # 去重
    seen = set()
    unique_entries = []
    for entry in alias_entries:
        if entry[0] not in seen:
            seen.add(entry[0])
            unique_entries.append(entry)

    return {
        "exact_lookup": exact_lookup,
        "alias_entries": unique_entries,
        "standards": {std["standard_position_id"]: std for std in standards_list},
    }


# ── 岗位匹配 ──────────────────────────────────────────────
def match_position(raw_title: str, dict_data: dict) -> dict:
    """用字典匹配原始岗位名称，返回 (standard_id, standard_name, confidence, method)。"""
    exact_lookup = dict_data["exact_lookup"]
    alias_entries = dict_data["alias_entries"]

    # 1) 精确匹配
    key = normalized_key(raw_title)
    if key in exact_lookup:
        sid, sname = exact_lookup[key]
        return {"standard_id": sid, "standard_name": sname, "confidence": 0.96, "method": "exact_match"}

    # 2) 子串匹配（长优先）
    for alias_key, sid, sname in alias_entries:
        if len(alias_key) >= 3 and alias_key in key:
            return {"standard_id": sid, "standard_name": sname, "confidence": 0.82, "method": "substring_match"}

    # 3) 未匹配
    return {"standard_id": "UNMATCHED", "standard_name": raw_title, "confidence": 0.0, "method": "no_match"}


# ── 加载 XLSX 评测集 ──────────────────────────────────────
def load_gold_xlsx(path: Path) -> List[Dict[str, str]]:
    """从 XLSX 的"统一评测200" sheet 中提取评测所需字段。"""
    wb = openpyxl.load_workbook(path)
    # 第二个 sheet（索引 1）是"统一评测200"
    ws = wb.worksheets[1]

    # 读取表头
    headers = [str(ws.cell(1, c).value or "") for c in range(1, ws.max_column + 1)]
    # 找到关键列的索引
    col_map = {}
    for i, h in enumerate(headers):
        col_map[h] = i  # 0-indexed

    rows = []
    for r in range(2, ws.max_row + 1):
        test_id = str(ws.cell(r, 1).value or "")
        if not test_id:
            continue
        raw_title = str(ws.cell(r, col_map.get("原始岗位名称", 6) + 1).value or "")
        gold_id = str(ws.cell(r, col_map.get("最新金标_标准岗位ID_V3", 24) + 1).value or "")
        gold_name = str(ws.cell(r, col_map.get("最新金标_标准岗位_V3", 25) + 1).value or "")
        gold_judgment = str(ws.cell(r, col_map.get("岗位V3_判断", 26) + 1).value or "")
        gold_confidence = ws.cell(r, col_map.get("岗位V3_置信度", 27) + 1).value
        gold_second_id = str(ws.cell(r, col_map.get("岗位V3_第二合理岗位ID", 31) + 1).value or "")
        gold_second_name = str(ws.cell(r, col_map.get("岗位V3_第二合理岗位", 32) + 1).value or "")

        rows.append({
            "测试ID": test_id,
            "原始岗位名称": raw_title,
            "金标_标准岗位ID": gold_id,
            "金标_标准岗位名称": gold_name,
            "岗位V3_判断": gold_judgment,
            "岗位V3_置信度": gold_confidence,
            "岗位V3_第二合理岗位ID": gold_second_id,
            "岗位V3_第二合理岗位名称": gold_second_name,
        })
    return rows


# ── 指标计算 ──────────────────────────────────────────────
def safe_ratio(numerator: int, denominator: int) -> float:
    return numerator / denominator if denominator else 0.0


def compute_metrics(
    rows: List[Dict[str, str]],
    predictions: List[dict],
    dict_data: dict,
) -> Dict[str, Any]:
    """计算岗位匹配的全量指标。"""
    all_standard_ids = set(dict_data["standards"].keys())

    # 每个标准岗位的 TP / FP / FN
    tp_per_class: Dict[str, int] = defaultdict(int)
    fp_per_class: Dict[str, int] = defaultdict(int)
    fn_per_class: Dict[str, int] = defaultdict(int)

    exact_correct = 0
    alt_correct = 0  # 包含第二合理岗位
    unmatched = 0
    per_row_errors = []

    for row, pred in zip(rows, predictions):
        gold_id = row["金标_标准岗位ID"]
        gold_name = row["金标_标准岗位名称"]
        alt_id = row["岗位V3_第二合理岗位ID"]
        pred_id = pred["standard_id"]
        pred_name = pred["standard_name"]

        # 精确匹配
        if pred_id == gold_id:
            exact_correct += 1
            tp_per_class[gold_id] += 1
        else:
            if pred_id != "UNMATCHED":
                fp_per_class[pred_id] += 1
            fn_per_class[gold_id] += 1

        # 含第二合理岗位
        if pred_id == gold_id or (alt_id and alt_id != "None" and pred_id == alt_id):
            alt_correct += 1

        if pred["method"] == "no_match":
            unmatched += 1

        if pred_id != gold_id:
            per_row_errors.append({
                "测试ID": row["测试ID"],
                "原始岗位名称": row["原始岗位名称"],
                "预测岗位ID": pred_id,
                "预测岗位名称": pred_name,
                "金标岗位ID": gold_id,
                "金标岗位名称": gold_name,
                "匹配方法": pred["method"],
                "置信度": pred["confidence"],
            })

    # 参与评估的标准岗位（金标中出现过的）
    active_classes = {row["金标_标准岗位ID"] for row in rows}

    # Micro 指标
    micro_tp = sum(tp_per_class.values())
    micro_fp = sum(fp_per_class.values())
    micro_fn = sum(fn_per_class.values())

    micro_precision = safe_ratio(micro_tp, micro_tp + micro_fp)
    micro_recall = safe_ratio(micro_tp, micro_tp + micro_fn)
    micro_f1 = safe_ratio(2 * micro_precision * micro_recall, micro_precision + micro_recall)

    # Macro 指标（仅对金标中出现过的类）
    macro_precisions = []
    macro_recalls = []
    macro_f1s = []
    for cls in sorted(active_classes):
        tp_c = tp_per_class.get(cls, 0)
        fp_c = fp_per_class.get(cls, 0)
        fn_c = fn_per_class.get(cls, 0)
        p_c = safe_ratio(tp_c, tp_c + fp_c)
        r_c = safe_ratio(tp_c, tp_c + fn_c)
        f1_c = safe_ratio(2 * p_c * r_c, p_c + r_c)
        macro_precisions.append(p_c)
        macro_recalls.append(r_c)
        macro_f1s.append(f1_c)

    macro_precision = sum(macro_precisions) / len(macro_precisions) if macro_precisions else 0.0
    macro_recall = sum(macro_recalls) / len(macro_recalls) if macro_recalls else 0.0
    macro_f1 = sum(macro_f1s) / len(macro_f1s) if macro_f1s else 0.0

    # 各匹配方法的统计
    method_stats = defaultdict(int)
    for pred in predictions:
        method_stats[pred["method"]] += 1

    return {
        "总行数": len(rows),
        "精确匹配正确数": exact_correct,
        "精确匹配准确率 (Accuracy)": round(safe_ratio(exact_correct, len(rows)), 4),
        "含第二合理岗位正确数": alt_correct,
        "含第二合理岗位准确率": round(safe_ratio(alt_correct, len(rows)), 4),
        "未匹配数": unmatched,
        "Micro Precision": round(micro_precision, 4),
        "Micro Recall": round(micro_recall, 4),
        "Micro F1": round(micro_f1, 4),
        "Macro Precision": round(macro_precision, 4),
        "Macro Recall": round(macro_recall, 4),
        "Macro F1": round(macro_f1, 4),
        "活跃标准岗位类数": len(active_classes),
        "字典标准岗位总数": len(all_standard_ids),
        "匹配方法分布": dict(method_stats),
        "逐条错误明细数": len(per_row_errors),
    }, per_row_errors


# ── 主流程 ────────────────────────────────────────────────
def main() -> None:
    # 强制 stdout 使用 utf-8，避免 Windows GBK 编码报错
    sys.stdout.reconfigure(encoding="utf-8")

    print("=" * 70)
    print("岗位解析评测 — v1.5 字典 x 200条金标评测集")
    print("=" * 70)

    # 1. 加载字典
    print(f"\n[字典] {DICT_PATH.name}")
    dict_data = load_position_dict(DICT_PATH)
    print(f"   标准岗位数: {len(dict_data['standards'])}")
    print(f"   精确匹配键数: {len(dict_data['exact_lookup'])}")
    print(f"   别名条目数: {len(dict_data['alias_entries'])}")

    # 2. 加载评测集
    print(f"\n[评测集] {XLSX_PATH.name}")
    rows = load_gold_xlsx(XLSX_PATH)
    print(f"   评测行数: {len(rows)}")

    # 3. 逐条匹配
    print(f"\n[匹配] 正在进行岗位匹配...")
    predictions = []
    for i, row in enumerate(rows):
        pred = match_position(row["原始岗位名称"], dict_data)
        predictions.append(pred)

    # 4. 计算指标
    metrics, per_row_errors = compute_metrics(rows, predictions, dict_data)

    # 5. 输出结果
    print(f"\n{'=' * 70}")
    print("[评测结果]")
    print("=" * 70)
    print(f"  总行数:                {metrics['总行数']}")
    print(f"  精确匹配正确数:         {metrics['精确匹配正确数']}")
    print(f"  精确匹配准确率:         {metrics['精确匹配准确率 (Accuracy)']}")
    print(f"  含第二合理岗位准确率:   {metrics['含第二合理岗位准确率']}")
    print(f"  未匹配数:              {metrics['未匹配数']}")
    print(f"  ---")
    print(f"  Micro Precision:       {metrics['Micro Precision']}")
    print(f"  Micro Recall:          {metrics['Micro Recall']}")
    print(f"  Micro F1:              {metrics['Micro F1']}")
    print(f"  ---")
    print(f"  Macro Precision:       {metrics['Macro Precision']}")
    print(f"  Macro Recall:          {metrics['Macro Recall']}")
    print(f"  Macro F1:              {metrics['Macro F1']}")
    print(f"  ---")
    print(f"  活跃标准岗位类数:       {metrics['活跃标准岗位类数']}")
    print(f"  字典标准岗位总数:       {metrics['字典标准岗位总数']}")
    print(f"  匹配方法分布:           {metrics['匹配方法分布']}")

    # 6. 保存结果
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    result_path = OUTPUT_DIR / "position_evaluation_metrics.json"
    result_path.write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    print(f"\n[输出] 指标已保存至: {result_path}")

    # 逐条错误明细
    if per_row_errors:
        import csv
        err_path = OUTPUT_DIR / "position_error_details.csv"
        with err_path.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(per_row_errors[0].keys()))
            writer.writeheader()
            writer.writerows(per_row_errors)
        print(f"[输出] 逐条错误明细已保存至: {err_path} ({len(per_row_errors)} 条)")

    # 7. 打印前 10 条错误示例
    if per_row_errors:
        print(f"\n{'─' * 70}")
        print(f"[错误示例] (前 10 条):")
        for err in per_row_errors[:10]:
            print(f"  [{err['测试ID']}] 「{err['原始岗位名称']}」"
                  f" -> 预测「{err['预测岗位名称']}」, 金标「{err['金标岗位名称']}」"
                  f" [{err['匹配方法']}]")

    # 8. 总结
    print(f"\n{'=' * 70}")
    print(f"[完成] 岗位解析评测完成")
    print(f"   Micro F1 = {metrics['Micro F1']}")
    print(f"   Macro F1 = {metrics['Macro F1']}")
    print("=" * 70)


if __name__ == "__main__":
    main()
