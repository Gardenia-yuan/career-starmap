#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用带缓存、预算和证据校验的 DeepSeek 客户端运行新岗位语义任务。"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from common.deepseek_client import DeepSeekConfig, DeepSeekJsonClient, run_cached_tasks  # noqa: E402
from discovery.llm_workflow import SYSTEM_PROMPT  # noqa: E402


ALLOWED_CLASSIFICATIONS = {
    "既有岗位能力更新",
    "潜在独立岗位候选",
    "行业普遍能力趋势",
}


def load_tasks(path: Path) -> List[Dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError("任务文件必须是JSON数组")
    tasks = []
    for row in data:
        if not isinstance(row, dict) or not row.get("candidate_id"):
            raise ValueError("每个任务必须包含candidate_id")
        task = dict(row)
        task["task_id"] = str(row["candidate_id"])
        tasks.append(task)
    return tasks


def validate_adjudication(task: Dict[str, Any], result: Dict[str, Any]) -> Dict[str, Any]:
    candidate_id = str(task["candidate_id"])
    value = dict(result)
    value["candidate_id"] = candidate_id
    if value.get("classification") not in ALLOWED_CLASSIFICATIONS:
        raise ValueError(f"{candidate_id} classification非法")
    allowed = {
        str(row.get("evidence_id"))
        for row in task.get("evidence") or []
        if row.get("evidence_id")
    }
    cited = {str(item) for item in value.get("evidence_ids") or []}
    if not cited or not cited.issubset(allowed):
        raise ValueError(f"{candidate_id} evidence_ids为空或越界")
    try:
        confidence = float(value.get("confidence"))
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{candidate_id} confidence非法") from exc
    if not 0 <= confidence <= 1:
        raise ValueError(f"{candidate_id} confidence必须在0到1之间")
    value["confidence"] = round(confidence, 6)
    value["reason"] = str(value.get("reason") or "").strip()
    if not value["reason"]:
        raise ValueError(f"{candidate_id} reason为空")
    value["evidence_ids"] = sorted(cited)
    return value


def validate_result(task: Dict[str, Any], result: Dict[str, Any]) -> Dict[str, Any]:
    if task.get("task_type") in {
        "candidate_role_semantic_adjudication",
        "candidate_role_semantic_arbitration",
    }:
        return validate_adjudication(task, result)
    value = dict(result)
    value["candidate_id"] = str(task["candidate_id"])
    return value


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="受预算保护地运行新岗位LLM任务")
    parser.add_argument("--tasks", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--cache", required=True)
    parser.add_argument("--report", required=True)
    parser.add_argument("--config", required=True)
    parser.add_argument("--budget-yuan", type=float, default=1.0)
    parser.add_argument("--expected-output-tokens", type=int, default=500)
    parser.add_argument("--concurrency", type=int, default=4)
    parser.add_argument("--execute", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    tasks = load_tasks(Path(args.tasks))
    config = DeepSeekConfig.load(Path(args.config))
    client = DeepSeekJsonClient(config)
    batch = run_cached_tasks(
        client,
        SYSTEM_PROMPT,
        tasks,
        Path(args.cache),
        execute=args.execute,
        max_tasks=len(tasks),
        budget_cny=args.budget_yuan,
        expected_output_tokens=args.expected_output_tokens,
        concurrency=args.concurrency,
    )
    task_by_id = {str(task["task_id"]): task for task in tasks}
    validated = []
    errors = []
    for row in batch["results"]:
        if row.get("dry_run"):
            continue
        task_id = str(row.get("task_id") or (row.get("result") or {}).get("candidate_id") or "")
        if row.get("error"):
            errors.append({"task_id": task_id, "error": row["error"]})
            continue
        if task_id not in task_by_id:
            errors.append({"task_id": task_id, "error": "结果无法关联原任务"})
            continue
        try:
            value = validate_result(task_by_id[task_id], dict(row.get("result") or {}))
            value["model"] = config.model
            validated.append(value)
        except ValueError as exc:
            errors.append({"task_id": task_id, "error": str(exc)})

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(sorted(validated, key=lambda row: row["candidate_id"]), ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    report = {
        **{key: value for key, value in batch.items() if key != "results"},
        "model": config.model,
        "task_count": len(tasks),
        "validated_count": len(validated),
        "validation_errors": errors,
        "complete": bool(args.execute and len(validated) == len(tasks) and not errors),
        "output": str(output.resolve()),
        "cache": str(Path(args.cache).resolve()),
    }
    report_path = Path(args.report)
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if args.execute and not report["complete"]:
        raise SystemExit("LLM任务未全部通过校验")


if __name__ == "__main__":
    main()
