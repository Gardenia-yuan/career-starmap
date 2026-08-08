#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""比较Flash与Pro字典审核，生成不自动批准的双模型共识表。"""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Tuple


def read_review(path: Path) -> Dict[str, Dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return {str(row["candidate_id"]): row for row in csv.DictReader(handle)}


def list_value(value: str) -> List[Any]:
    try:
        parsed = json.loads(value or "[]")
        return parsed if isinstance(parsed, list) else []
    except json.JSONDecodeError:
        return [value] if value.strip() else []


def float_value(value: str) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def classify(flash: Dict[str, str], pro: Dict[str, str]) -> Tuple[str, str]:
    flash_decision = flash.get("decision", "")
    pro_decision = pro.get("decision", "")
    flash_errors = list_value(flash.get("validation_errors", ""))
    pro_errors = list_value(pro.get("validation_errors", ""))
    same_target = (
        flash.get("suggested_standard_name", "").strip().casefold()
        == pro.get("suggested_standard_name", "").strip().casefold()
    )
    same_taxonomy = True
    if flash.get("candidate_type") == "skill" and flash_decision == pro_decision == "add":
        same_taxonomy = (
            flash.get("category", "") == pro.get("category", "")
            and flash.get("layer", "") == pro.get("layer", "")
        )
    if flash_errors or pro_errors:
        return "validation_attention", "存在程序验证提示，必须人工检查"
    if flash_decision != pro_decision:
        return "decision_conflict", "两模型结论不同，必须人工判断"
    if flash_decision in {"add", "merge_alias"}:
        if not same_target or not same_taxonomy:
            return "target_conflict", "动作一致但标准名或类别不同，必须人工判断"
        if min(float_value(flash.get("confidence", "")), float_value(pro.get("confidence", ""))) >= 0.85:
            return "strong_action_consensus", "双模型高置信一致，可优先人工复核"
        return "action_consensus", "双模型动作一致，仍需人工复核"
    if flash_decision == "reject":
        return "reject_consensus", "双模型一致拒绝"
    if flash_decision == "observe":
        return "observe_consensus", "双模型一致继续观察"
    return "manual_review", "无法自动归类"


def compare(flash_path: Path, pro_path: Path, output_dir: Path) -> Dict[str, Any]:
    flash_rows = read_review(flash_path)
    pro_rows = read_review(pro_path)
    if set(flash_rows) != set(pro_rows):
        raise ValueError("Flash与Pro候选ID集合不一致，不能直接比较")
    rows = []
    status_counts: Counter[str] = Counter()
    type_counts: Counter[str] = Counter()
    for candidate_id in sorted(flash_rows):
        flash = flash_rows[candidate_id]
        pro = pro_rows[candidate_id]
        status, recommendation = classify(flash, pro)
        status_counts[status] += 1
        type_counts[str(flash.get("candidate_type"))] += 1
        rows.append({
            "candidate_id": candidate_id,
            "candidate_type": flash.get("candidate_type"),
            "raw_term": flash.get("raw_term"),
            "frequency": flash.get("frequency"),
            "company_count": flash.get("company_count"),
            "years": flash.get("years"),
            "evidence_summary": flash.get("evidence_summary"),
            "flash_decision": flash.get("decision"),
            "flash_standard_name": flash.get("suggested_standard_name"),
            "flash_category": flash.get("category"),
            "flash_layer": flash.get("layer"),
            "flash_confidence": flash.get("confidence"),
            "flash_reason": flash.get("reason"),
            "flash_aliases": flash.get("aliases"),
            "flash_definition": flash.get("definition"),
            "flash_evidence_ids": flash.get("evidence_ids"),
            "flash_validation_errors": flash.get("validation_errors"),
            "pro_decision": pro.get("decision"),
            "pro_standard_name": pro.get("suggested_standard_name"),
            "pro_category": pro.get("category"),
            "pro_layer": pro.get("layer"),
            "pro_confidence": pro.get("confidence"),
            "pro_reason": pro.get("reason"),
            "pro_aliases": pro.get("aliases"),
            "pro_definition": pro.get("definition"),
            "pro_evidence_ids": pro.get("evidence_ids"),
            "pro_validation_errors": pro.get("validation_errors"),
            "consensus_status": status,
            "consensus_recommendation": recommendation,
            "human_decision": "",
            "human_comment": "",
        })
    order = {
        "strong_action_consensus": 0, "action_consensus": 1,
        "decision_conflict": 2, "target_conflict": 3,
        "validation_attention": 4, "observe_consensus": 5,
        "reject_consensus": 6, "manual_review": 7,
    }
    rows.sort(key=lambda row: (
        order.get(str(row["consensus_status"]), 99),
        -int(float(row.get("company_count") or 0)),
        -int(float(row.get("frequency") or 0)),
        str(row.get("raw_term")),
    ))
    output_dir.mkdir(parents=True, exist_ok=True)
    output_csv = output_dir / "dictionary_dual_model_consensus.csv"
    with output_csv.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    report = {
        "candidate_count": len(rows),
        "type_counts": dict(type_counts),
        "status_counts": dict(status_counts),
        "decision_agreement_count": sum(
            flash_rows[key].get("decision") == pro_rows[key].get("decision") for key in flash_rows
        ),
        "decision_agreement_rate": round(sum(
            flash_rows[key].get("decision") == pro_rows[key].get("decision") for key in flash_rows
        ) / len(rows), 6),
        "automatic_publication": False,
        "output_csv": str(output_csv.resolve()),
    }
    (output_dir / "dual_model_consensus_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="比较DeepSeek V4 Flash与V4 Pro字典审核")
    parser.add_argument("--flash", required=True)
    parser.add_argument("--pro", required=True)
    parser.add_argument("--output-dir", required=True)
    args = parser.parse_args()
    report = compare(Path(args.flash), Path(args.pro), Path(args.output_dir))
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
