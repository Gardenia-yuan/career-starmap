#!/usr/bin/env python3
"""技能评测 — 直接调用 tiered 模块，无记录数限制。"""

from __future__ import annotations
import asyncio, csv, json, sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from pipeline.restored_skill_v33 import tiered_skill_extraction_eval as T
from common.deepseek_client import DeepSeekConfig

SKILL_DIR = ROOT / "outputs" / "evaluation" / "skill_v33_on_gold_200" / "skill_dict"
XLSX = ROOT / "deliverables" / "dictionary_gold_alignment_review_20260804" / "01_评测集" / "ChallengeCup_latest_gold_200_v20260805_final_latest_gold_only.xlsx"
OUT = ROOT / "outputs" / "evaluation" / "skill_v33_on_gold_200"

# ── 准备 CSV ─────────────────────────────────────────────
import openpyxl
CSV_IN = OUT / "csv" / "skill_input.csv"
CSV_IN.parent.mkdir(parents=True, exist_ok=True)
wb = openpyxl.load_workbook(XLSX)
ws = wb.worksheets[1]
with CSV_IN.open("w", encoding="utf-8-sig", newline="") as f:
    w = csv.DictWriter(f, fieldnames=["测试ID", "招聘岗位", "职位描述"])
    w.writeheader()
    for r in range(2, ws.max_row + 1):
        tid = str(ws.cell(r, 1).value or "")
        if not tid: continue
        w.writerow({"测试ID": tid, "招聘岗位": str(ws.cell(r, 7).value or ""), "职位描述": str(ws.cell(r, 18).value or "")})

# ── 配置 tiered ──────────────────────────────────────────
T.DICT = SKILL_DIR
T.TEST = CSV_IN
T.OUT = OUT
T.CACHE = OUT / "cache"
T.FLASH_CACHE = T.CACHE / "flash"
T.PRO_CACHE = T.CACHE / "pro"
T.RESCUE_CACHE = T.CACHE / "low_confidence_review"
T.PREPARED = OUT / "prepared_candidates.json"
T.FLASH_OUTPUT = OUT / "flash_predictions.json"
T.PRO_OUTPUT = OUT / "pro_predictions.json"
T.FINAL_OUTPUT = OUT / "tiered_predictions.json"
T.RESCUE_OUTPUT = OUT / "low_confidence_review_predictions.json"
T.RESCUED_FINAL_OUTPUT = OUT / "tiered_predictions_generalized_review.json"
for d in [OUT, T.CACHE, T.FLASH_CACHE, T.PRO_CACHE, T.RESCUE_CACHE]:
    d.mkdir(parents=True, exist_ok=True)

# ── 主流程 ───────────────────────────────────────────────
async def run():
    sys.stdout.reconfigure(encoding="utf-8")
    print(f"字典: {SKILL_DIR}")
    print(f"测试: {CSV_IN}")

    # 1. Prepare candidates
    print("\n[1] 准备候选 (keyword + BGE)...")
    T.prepare()
    prep_data = json.loads(T.PREPARED.read_text(encoding="utf-8"))
    print(f"  items: {prep_data.get('test_count', 0)}")
    print(f"  keyword: {prep_data.get('keyword_candidates', 0)}, vector: {prep_data.get('vector_candidates', 0)}")

    # 2. Flash extraction
    print("\n[2] Flash 开放抽取...")
    fc = DeepSeekConfig.load(ROOT / "config" / "llm.deepseek.json")
    await T.run_flash()
    flash = json.loads(T.FLASH_OUTPUT.read_text(encoding="utf-8"))
    print(f"  {len(flash.get('items',[]))} items")

    # 3. Low confidence review
    print("\n[3] Pro 复核低置信度...")
    pc = DeepSeekConfig.load(ROOT / "config" / "llm.deepseek.pro.json")
    await T.run_low_confidence_review()
    reviewed = json.loads(T.RESCUED_FINAL_OUTPUT.read_text(encoding="utf-8"))
    print(f"  {len(reviewed.get('items',[]))} items")

    # 4. Normalization
    print("\n[4] 归一化...")
    pred_by_id = {it["test_id"]: it.get("skills",[]) for it in reviewed.get("items",[])}
    _, pred_by_id = T.attach_standard_mappings({}, pred_by_id)

    # 5. Load gold
    print("\n[5] 加载金标...")
    gold = {}
    wb2 = openpyxl.load_workbook(XLSX)
    ws2 = wb2.worksheets[1]
    for r in range(2, ws2.max_row + 1):
        tid = str(ws2.cell(r, 1).value or "")
        if not tid: continue
        ids = str(ws2.cell(r, 22).value or "")
        gold[tid] = {s.strip() for s in ids.split("|") if s.strip()}

    # 6. Evaluate
    print("[6] 评测...")
    tp = fp = fn = 0
    perr = []
    for tid in gold:
        g = gold[tid]
        p = set()
        for skill in pred_by_id.get(tid, []):
            if float(skill.get("confidence") or 0) < 0.85:
                continue
            for m in (skill.get("_standard_mappings") or []):
                p.add(m["standard_id"])
        tp += len(g & p)
        fp += len(p - g)
        fn += len(g - p)
        if g != p:
            perr.append({"test_id": tid, "gold": sorted(g), "pred": sorted(p),
                         "tp": sorted(g&p), "fp": sorted(p-g), "fn": sorted(g-p)})

    pr = tp / (tp + fp) if tp + fp else 0
    rc = tp / (tp + fn) if tp + fn else 0
    f1 = 2 * pr * rc / (pr + rc) if pr + rc else 0
    tg = sum(len(v) for v in gold.values())

    print(f"\n{'='*60}")
    print(f"TP={tp} FP={fp} FN={fn}")
    print(f"Precision={pr:.4f}  Recall={rc:.4f}  F1={f1:.4f}")
    print(f"金标技能总次数={tg}  错误行={len(perr)}")

    metrics = {"dictionary": str(SKILL_DIR), "test": str(XLSX), "tp": tp, "fp": fp, "fn": fn,
               "precision": round(pr, 4), "recall": round(rc, 4), "f1": round(f1, 4),
               "gold_total": tg, "error_rows": len(perr)}
    (OUT / "skill_eval_metrics.json").write_text(json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8")

    with (OUT / "skill_error_details.csv").open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["test_id", "gold", "pred", "tp", "fp", "fn"])
        w.writeheader()
        for e in perr:
            w.writerow({k: "|".join(v) if isinstance(v, list) else v for k, v in e.items()})

    # Cost summary
    usage_files = list(T.FLASH_CACHE.glob("*.json")) + list(T.PRO_CACHE.glob("*.json")) + list(T.RESCUE_CACHE.glob("*.json"))
    total_cost = 0
    for uf in usage_files:
        try:
            u = json.loads(uf.read_text(encoding="utf-8"))
            total_cost += float(u.get("usage", {}).get("estimated_cost_cny", 0) or 0)
        except: pass
    print(f"\n估算 API 费用: ¥{total_cost:.4f}")

asyncio.run(run())
