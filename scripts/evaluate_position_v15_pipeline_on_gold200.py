#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用主流程 PositionV14Extractor 对 v1.5 字典 × 200 条金标评测集跑岗位解析。

严格复用 jd_structured_main.py 的 PositionV14Extractor：
  - 第一层: Trie 安全强别名精确/最长匹配 (_hard_result)
  - 第二层: Dice系数 + 正负向信号候选排序 (_ranked_candidates)
  - 第三层: DeepSeek Flash LLM 语义归一 (_api_result，需显式 --execute-position-api)
  - 第四层: V1.4 边界规则校准 (_boundary_rule)
  - 缓存: V1.3 语义种子缓存 (_seed_result)

字典格式：将 v1.5 的 standards[*].aliases 内嵌数组展开为 pipeline 期望的顶层 aliases 列表。
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from pipeline.jd_structured_main import (  # noqa: E402
    PositionV14Extractor,
    clean,
    read_json,
)
from common.deepseek_client import DeepSeekConfig, DeepSeekJsonClient  # noqa: E402


# ── 路径 ──────────────────────────────────────────────────
DELIVERABLES = ROOT / "deliverables" / "dictionary_gold_alignment_review_20260804"
V15_DICT_PATH = DELIVERABLES / "02_当前字典" / "position" / "position_dictionary_v1_6_boundary_gold_aligned.json"
XLSX_PATH = DELIVERABLES / "01_评测集" / "ChallengeCup_latest_gold_200_v20260805_final_latest_gold_only.xlsx"
OUTPUT_DIR = ROOT / "outputs" / "evaluation" / "position_v1_6_clean_on_gold_200"


# ── 字典转换：v1.5 → pipeline 格式 ─────────────────────────
def convert_v15_to_pipeline_format(v15_path: Path, output_path: Path) -> Path:
    """将 v1.5 内嵌 aliases 展开为 pipeline 期望的顶层 aliases 列表。

    Pipeline (PositionV14Extractor) 期望:
      - data["standards"]: list of standard dicts (与 v1.5 相同)
      - data["aliases"]: list of {alias_name, standard_position_id, standard_position_name,
                           match_level, audit_decision, ...}
    """
    v15 = json.loads(v15_path.read_text(encoding="utf-8"))

    standards = v15.get("standards", [])
    if not standards:
        raise ValueError("v1.5 字典中未找到 standards 列表")

    # 构建顶层 aliases 列表
    alias_id_counter = 0
    aliases = []
    for std in standards:
        sid = std["standard_position_id"]
        sname = std["standard_position_name"]
        for alias_name in std.get("aliases", []):
            alias_name = str(alias_name).strip()
            if not alias_name:
                continue
            alias_id_counter += 1
            aliases.append({
                "alias_id": f"PAL_V15_{alias_id_counter:08d}",
                "alias_name": alias_name,
                "standard_position_id": sid,
                "standard_position_name": sname,
                "match_level": "HARD_ALIAS",
                "audit_decision": "KEEP_HARD_ALIAS",
                "confidence": 0.96,
                "reason": "从 v1.5 内嵌 aliases 自动展开",
                "source": "v1.5_alias_integrated_final",
                "review_status": "auto_expanded",
            })

    pipeline_dict = {
        "metadata": {
            **v15.get("metadata", {}),
            "converted_from": str(v15_path.name),
            "converted_at": "2026-08-04",
            "conversion_note": "将 standards[*].aliases 展开为顶层 aliases 列表，默认标记为 HARD_ALIAS / KEEP_HARD_ALIAS",
        },
        "standards": standards,
        "aliases": aliases,
        "families": v15.get("families", []),
    }

    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(pipeline_dict, ensure_ascii=False, indent=2), encoding="utf-8")
    return output_path


# ── 加载 XLSX 评测集 ──────────────────────────────────────
def load_gold_xlsx(path: Path) -> List[Dict[str, str]]:
    """从 XLSX 的"统一评测200" sheet 中提取评测所需字段。"""
    import openpyxl
    wb = openpyxl.load_workbook(path)
    ws = wb.worksheets[1]  # 第二个 sheet

    headers = [str(ws.cell(1, c).value or "") for c in range(1, ws.max_column + 1)]
    col_map = {h: i for i, h in enumerate(headers)}  # 0-indexed

    rows = []
    for r in range(2, ws.max_row + 1):
        test_id = str(ws.cell(r, 1).value or "")
        if not test_id:
            continue

        def cell(name: str) -> str:
            idx = col_map.get(name)
            return str(ws.cell(r, (idx + 1) if idx is not None else 1).value or "") if idx is not None else ""

        rows.append({
            "测试ID": test_id,
            "原始岗位名称": cell("原始岗位名称"),
            "JD全文": cell("JD全文"),
            "金标_标准岗位ID": cell("最新金标_标准岗位ID"),
            "金标_标准岗位名称": cell("最新金标_标准岗位"),
            "岗位V3_判断": "",
            "岗位V3_第二合理岗位ID": "",
            "岗位V3_第二合理岗位名称": "",
        })
    return rows


# ── 指标计算 ──────────────────────────────────────────────
def safe_ratio(numerator: int, denominator: int) -> float:
    return numerator / denominator if denominator else 0.0


def compute_metrics(rows: list, predictions: list, standards: list) -> dict:
    tp_per_class: Dict[str, int] = defaultdict(int)
    fp_per_class: Dict[str, int] = defaultdict(int)
    fn_per_class: Dict[str, int] = defaultdict(int)

    exact_correct = 0
    alt_correct = 0
    unmatched = 0
    pending_count = 0
    per_row_errors = []

    for row, pred in zip(rows, predictions):
        gold_id = row["金标_标准岗位ID"]
        gold_name = row["金标_标准岗位名称"]
        alt_id = row["岗位V3_第二合理岗位ID"]
        pred_id = pred.get("standard_job_id", "")
        pred_name = pred.get("standard_job_name", "")
        is_pending = pred.get("job_is_pending", False)
        method = pred.get("job_normalization_method", "")
        rule = pred.get("job_normalization_rule", "")
        confidence = pred.get("job_normalization_confidence", 0)

        if is_pending:
            pending_count += 1

        if pred_id == gold_id:
            exact_correct += 1
            tp_per_class[gold_id] += 1
        else:
            if pred_id and pred_id != "UNMATCHED":
                fp_per_class[pred_id] += 1
            elif not pred_id or is_pending:
                unmatched += 1
            fn_per_class[gold_id] += 1

        if pred_id == gold_id or (alt_id and alt_id != "None" and pred_id == alt_id):
            alt_correct += 1

        if pred_id != gold_id:
            per_row_errors.append({
                "测试ID": row["测试ID"],
                "原始岗位名称": row["原始岗位名称"],
                "预测岗位ID": pred_id,
                "预测岗位名称": pred_name,
                "金标岗位ID": gold_id,
                "金标岗位名称": gold_name,
                "归一化方法": method,
                "归一化规则": rule,
                "置信度": confidence,
                "待审核": is_pending,
            })

    active_classes = {row["金标_标准岗位ID"] for row in rows}

    micro_tp = sum(tp_per_class.values())
    micro_fp = sum(fp_per_class.values())
    micro_fn = sum(fn_per_class.values())

    micro_precision = safe_ratio(micro_tp, micro_tp + micro_fp)
    micro_recall = safe_ratio(micro_tp, micro_tp + micro_fn)
    micro_f1 = safe_ratio(2 * micro_precision * micro_recall, micro_precision + micro_recall)

    macro_precisions, macro_recalls, macro_f1s = [], [], []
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

    method_stats = Counter(
        p.get("job_normalization_method", "UNKNOWN") for p in predictions
    )

    return {
        "总行数": len(rows),
        "精确匹配正确数": exact_correct,
        "精确匹配准确率 (Accuracy)": round(safe_ratio(exact_correct, len(rows)), 4),
        "含第二合理岗位正确数": alt_correct,
        "含第二合理岗位准确率": round(safe_ratio(alt_correct, len(rows)), 4),
        "未匹配/待审核数": unmatched,
        "待审核 (pending) 数": pending_count,
        "Micro Precision": round(micro_precision, 4),
        "Micro Recall": round(micro_recall, 4),
        "Micro F1": round(micro_f1, 4),
        "Macro Precision": round(macro_precision, 4),
        "Macro Recall": round(macro_recall, 4),
        "Macro F1": round(macro_f1, 4),
        "活跃标准岗位类数": len(active_classes),
        "字典标准岗位总数": len(standards),
        "归一化方法分布": dict(method_stats),
        "逐条错误明细数": len(per_row_errors),
    }, per_row_errors


# ── 主流程 ────────────────────────────────────────────────
def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")

    parser = argparse.ArgumentParser(description="用主流程 PositionV14Extractor 评测 v1.5 字典")
    parser.add_argument("--execute-position-api", action="store_true",
                        help="启用 DeepSeek Flash LLM 语义归一（需 API Key，会产生费用）")
    parser.add_argument("--position-api-budget-cny", type=float, default=2.0,
                        help="岗位 API 预算上限 (CNY)")
    parser.add_argument("--position-api-max-calls", type=int, default=10,
                        help="岗位 API 最大调用次数")
    parser.add_argument("--lift-broad-fallback", action="store_true",
                        help="放开 BROAD_FALLBACK 限制，允许硬别名匹配宽泛岗位（模拟无LLM时的上限）")
    parser.add_argument("--use-seed-cache", action="store_true",
                        help="使用 v1.3 语义种子缓存 (position_v13_semantic_seed_200.json)")
    args = parser.parse_args()

    print("=" * 70)
    print("岗位解析评测 — 主流程 PositionV14Extractor × v1.5 字典 × 200条金标")
    print("=" * 70)

    # 1. 转换 v1.5 字典为 pipeline 格式
    converted_dict_path = OUTPUT_DIR / "position_dictionary_v1_5_pipeline_format.json"
    print(f"\n[字典转换] v1.5 -> pipeline 格式")
    converted = convert_v15_to_pipeline_format(V15_DICT_PATH, converted_dict_path)
    print(f"   输出: {converted}")
    data = read_json(converted)
    print(f"   标准岗位: {len(data['standards'])}")
    print(f"   别名(HARD_ALIAS): {len(data['aliases'])}")

    # 2. 加载评测集
    print(f"\n[评测集] {XLSX_PATH.name}")
    rows = load_gold_xlsx(XLSX_PATH)
    print(f"   评测行数: {len(rows)}")

    # 3. 初始化 PositionV14Extractor (主流程！)
    print(f"\n[初始化] PositionV14Extractor (主流程岗位提取器)")
    api_client = None
    api_cache_path = None
    if args.execute_position_api:
        flash_config_path = ROOT / "config" / "llm.deepseek.json"
        flash_config = DeepSeekConfig.load(flash_config_path)
        api_key = flash_config.api_key()
        if not api_key:
            print("   [警告] 未找到 DeepSeek API Key，回退到纯字典模式")
        else:
            api_client = DeepSeekJsonClient(flash_config)
            api_cache_path = OUTPUT_DIR / "position_semantic_cache.jsonl"
            print(f"   API 已启用: model={flash_config.model}, budget={args.position_api_budget_cny} CNY, max_calls={args.position_api_max_calls}")
    else:
        print("   API 未启用 (纯字典模式: 强别名 + 边界规则)")

    # ── 种子缓存 ──────────────────────────────────────────
    seed_cache_path = None
    if args.use_seed_cache:
        seed_cache_path = ROOT / "data" / "dictionaries" / "versions" / "main_pipeline_candidate_v1" / "provenance" / "position_v13_semantic_seed_200.json"
        if seed_cache_path.exists():
            print(f"   [配置] 已启用 v1.3 语义种子缓存")
        else:
            print(f"   [警告] 种子缓存文件不存在: {seed_cache_path}")
            seed_cache_path = None

    extractor = PositionV14Extractor(
        converted,
        semantic_seed_path=seed_cache_path,
        semantic_client=api_client,
        api_cache_path=api_cache_path,
        api_budget_cny=args.position_api_budget_cny,
        api_max_calls=args.position_api_max_calls,
    )

    # ── 可选：放开 BROAD_FALLBACK 限制 ──────────────────────
    if args.lift_broad_fallback:
        print(f"   [配置] 已放开 BROAD_FALLBACK 限制")
        _orig_hard_result = extractor._hard_result

        def _relaxed_hard_result(title: str):
            """放宽版 _hard_result：不拒绝 BROAD_FALLBACK，多候选时选最长/最高分。"""
            title_key = position_key(extractor._title_variant(title))
            exact = []    # (standard_id, alias_name)
            contained = []  # (len, standard_id, alias_name)

            for standard_id, aliases in extractor.aliases_by_id.items():
                for alias in aliases:
                    if alias.get("match_level") != "HARD_ALIAS":
                        continue
                    alias_key = position_key(alias["alias_name"])
                    if title_key == alias_key:
                        exact.append((standard_id, alias["alias_name"]))
                    if len(alias_key) >= 4 and alias_key in title_key:
                        contained.append((len(alias_key), standard_id, alias["alias_name"]))

            # 1) 优先精确匹配（放宽：不拒绝 BROAD_FALLBACK，多候选选第一个）
            exact_ids = {item[0] for item in exact}
            if len(exact_ids) >= 1:
                # 多候选时优先非 BROAD_FALLBACK，否则取第一个
                non_broad = [sid for sid in exact_ids
                            if extractor.by_id[sid].get("fallback_or_specialized") != "BROAD_FALLBACK"]
                pick = non_broad[0] if non_broad else list(exact_ids)[0]
                name = extractor.by_id[pick]["standard_position_name"]
                matched_alias = next(item[1] for item in exact if item[0] == pick)
                return extractor._position(name, "V13_HARD_EXACT_RELAXED",
                                           f"放宽安全强别名命中：{matched_alias}", 1.0)

            # 2) 子串包含匹配（放宽：不拒绝 BROAD_FALLBACK，多候选选最长）
            if contained:
                max_len = max(item[0] for item in contained)
                top = [item for item in contained if item[0] == max_len]
                ids = {item[1] for item in top}
                non_broad = [sid for sid in ids
                            if extractor.by_id[sid].get("fallback_or_specialized") != "BROAD_FALLBACK"]
                pick = non_broad[0] if non_broad else list(ids)[0]
                name = extractor.by_id[pick]["standard_position_name"]
                matched_alias = next(item[2] for item in top if item[1] == pick)
                return extractor._position(name, "V13_LONGEST_HARD_ALIAS_RELAXED",
                                           f"放宽最长强别名命中：{matched_alias}", 1.0)
            return None

        extractor._hard_result = _relaxed_hard_result  # type: ignore[method-assign]

    # 4. 逐条提取（边界规则中的标准名可能在 v1.5 中不存在，做安全包装）
    print(f"\n[提取] 正在进行岗位解析...")
    predictions = []
    boundary_missing: Dict[str, int] = Counter()
    for i, row in enumerate(rows):
        try:
            pred = extractor.extract(
                title=row["原始岗位名称"],
                description=row["JD全文"],
                record_id=row["测试ID"],
            )
        except KeyError as e:
            # _boundary_rule 或 _position 引用了 v1.5 中不存在的标准岗位名
            missing_name = str(e).strip("'\"")
            boundary_missing[missing_name] += 1
            # 回退：尝试只用 _hard_result（不经过 _boundary_rule）
            hard = extractor._hard_result(row["原始岗位名称"])
            if hard:
                pred = hard
            else:
                pred = {
                    "standard_job_id": "",
                    "standard_job_name": f"边界规则缺失/回退:{missing_name}",
                    "job_normalization_confidence": 0.0,
                    "job_normalization_method": "BOUNDARY_RULE_KEYERROR_FALLBACK",
                    "job_normalization_rule": "BOUNDARY_KEYERROR",
                    "job_normalization_reason": f"边界规则引用了v1.5字典中不存在的标准名: {missing_name}",
                    "job_is_pending": True,
                }
        predictions.append(pred)

    if boundary_missing:
        print(f"   [警告] 边界规则引用了 v1.5 中缺失的标准名: {dict(boundary_missing)}")

    # 5. 计算指标
    metrics, per_row_errors = compute_metrics(rows, predictions, data["standards"])

    # 6. 输出结果
    print(f"\n{'=' * 70}")
    print("[评测结果]")
    print("=" * 70)
    print(f"  总行数:                  {metrics['总行数']}")
    print(f"  精确匹配正确数:           {metrics['精确匹配正确数']}")
    print(f"  精确匹配准确率:           {metrics['精确匹配准确率 (Accuracy)']}")
    print(f"  含第二合理岗位准确率:     {metrics['含第二合理岗位准确率']}")
    print(f"  未匹配/待审核数:          {metrics['未匹配/待审核数']}")
    print(f"  待审核 (pending) 数:      {metrics['待审核 (pending) 数']}")
    print(f"  ---")
    print(f"  Micro Precision:         {metrics['Micro Precision']}")
    print(f"  Micro Recall:            {metrics['Micro Recall']}")
    print(f"  Micro F1:                {metrics['Micro F1']}")
    print(f"  ---")
    print(f"  Macro Precision:         {metrics['Macro Precision']}")
    print(f"  Macro Recall:            {metrics['Macro Recall']}")
    print(f"  Macro F1:                {metrics['Macro F1']}")
    print(f"  ---")
    print(f"  活跃标准岗位类数:         {metrics['活跃标准岗位类数']}")
    print(f"  归一化方法分布:           {metrics['归一化方法分布']}")

    # API 用量
    api_report = extractor.api_report()
    if api_report["called"] > 0 or api_report["cache_hits"] > 0:
        print(f"  ---")
        print(f"  API 调用次数:             {api_report['called']}")
        print(f"  API 缓存命中:             {api_report['cache_hits']}")
        print(f"  API 估算费用 (CNY):       {api_report['estimated_cost_cny']}")

    # 7. 保存结果
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    result_path = OUTPUT_DIR / "position_evaluation_metrics.json"
    result_path.write_text(
        json.dumps({**metrics, "api_report": api_report}, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(f"\n[输出] 指标已保存至: {result_path}")

    if per_row_errors:
        err_path = OUTPUT_DIR / "position_error_details.csv"
        with err_path.open("w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=list(per_row_errors[0].keys()))
            writer.writeheader()
            writer.writerows(per_row_errors)
        print(f"[输出] 逐条错误明细已保存至: {err_path} ({len(per_row_errors)} 条)")

    # 8. 打印前 15 条错误
    if per_row_errors:
        print(f"\n{'─' * 70}")
        print(f"[错误示例] (前 15 条):")
        for err in per_row_errors[:15]:
            print(f"  [{err['测试ID']}] 「{err['原始岗位名称']}」"
                  f" -> 预测「{err['预测岗位名称']}」(pending={err['待审核']})"
                  f", 金标「{err['金标岗位名称']}」"
                  f" [{err['归一化规则']}]")

    # 9. 总结
    print(f"\n{'=' * 70}")
    print("[完成] 主流程岗位解析评测")
    print(f"   Micro F1 = {metrics['Micro F1']}")
    print(f"   Macro F1 = {metrics['Macro F1']}")
    if not args.execute_position_api:
        print(f"   (纯字典模式，未启用 LLM。加 --execute-position-api 启用 DeepSeek Flash)")
    print("=" * 70)


if __name__ == "__main__":
    main()
