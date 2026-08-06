#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""合并Flash与Pro的新岗位三分类；分歧项生成Pro仲裁任务。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List, Tuple


ALLOWED = {"潜在独立岗位候选", "既有岗位能力更新", "行业普遍能力趋势"}


def load_list(path: Path) -> List[Dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"{path} 必须是JSON数组")
    return [row for row in data if isinstance(row, dict)]


def valid_decision(decision: Dict[str, Any], allowed_evidence: set[str]) -> bool:
    cited = {str(value) for value in decision.get("evidence_ids") or []}
    return (
        not decision.get("error")
        and decision.get("classification") in ALLOWED
        and bool(cited)
        and cited.issubset(allowed_evidence)
    )


def prepare_merge(
    tasks: List[Dict[str, Any]],
    flash_rows: List[Dict[str, Any]],
    pro_rows: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    task_by_id = {str(row["candidate_id"]): row for row in tasks}
    flash = {str(row.get("candidate_id")): row for row in flash_rows}
    pro = {str(row.get("candidate_id")): row for row in pro_rows}
    final: List[Dict[str, Any]] = []
    arbitration: List[Dict[str, Any]] = []
    for candidate_id, task in task_by_id.items():
        evidence_ids = {str(row.get("evidence_id")) for row in task.get("evidence") or []}
        left = flash.get(candidate_id, {})
        right = pro.get(candidate_id, {})
        left_valid = valid_decision(left, evidence_ids)
        right_valid = valid_decision(right, evidence_ids)
        if left_valid and right_valid and left.get("classification") == right.get("classification"):
            merged = dict(right)
            merged["model"] = "deepseek-v4-flash+deepseek-v4-pro"
            merged["decision_basis"] = "dual_model_consensus"
            final.append(merged)
            continue
        arbitration.append({
            **task,
            "task_type": "candidate_role_semantic_arbitration",
            "flash_review": left,
            "pro_review": right,
            "arbitration_instruction": (
                "两次审核存在分歧或无效输出。重新依据算法指标和证据独立裁决；"
                "不得因自己先前的答案而忽略Flash的反方理由。"
            ),
        })
    return final, arbitration


def merge_arbitration(
    base: List[Dict[str, Any]],
    arbitration_tasks: List[Dict[str, Any]],
    arbitration_rows: List[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    rows = {str(row.get("candidate_id")): row for row in arbitration_rows}
    final = list(base)
    for task in arbitration_tasks:
        candidate_id = str(task["candidate_id"])
        decision = rows.get(candidate_id, {})
        allowed_evidence = {str(row.get("evidence_id")) for row in task.get("evidence") or []}
        if not valid_decision(decision, allowed_evidence):
            raise ValueError(f"Pro仲裁结果无效：{candidate_id}")
        merged = dict(decision)
        merged["model"] = "deepseek-v4-pro-arbiter"
        merged["decision_basis"] = "pro_arbitration_after_flash_pro_conflict"
        final.append(merged)
    return sorted(final, key=lambda row: str(row.get("candidate_id")))


def main() -> None:
    parser = argparse.ArgumentParser(description="合并新岗位Flash/Pro判定并生成仲裁任务")
    parser.add_argument("--tasks", required=True)
    parser.add_argument("--flash", required=True)
    parser.add_argument("--pro", required=True)
    parser.add_argument("--arbitration-tasks", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--arbitration-results")
    args = parser.parse_args()
    tasks = load_list(Path(args.tasks))
    base, arbitration = prepare_merge(tasks, load_list(Path(args.flash)), load_list(Path(args.pro)))
    arbitration_path = Path(args.arbitration_tasks)
    arbitration_path.write_text(json.dumps(arbitration, ensure_ascii=False, indent=2), encoding="utf-8")
    final = base
    if args.arbitration_results:
        final = merge_arbitration(base, arbitration, load_list(Path(args.arbitration_results)))
    output = Path(args.output)
    output.write_text(json.dumps(final, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({
        "dual_consensus": len(base),
        "arbitration_required": len(arbitration),
        "final_decisions": len(final),
        "output": str(output),
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
