#!/usr/bin/env python3
"""Blind Pro adjudication for uncertain position-normalization results.

The refinement stage never reads evaluation labels.  It rechecks semantic and
pending results against the current position dictionary, and it must choose an
existing standard position.  New-position discovery remains a separate,
review-gated downstream stage.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from common.deepseek_client import DeepSeekConfig, DeepSeekJsonClient, run_cached_tasks  # noqa: E402
from pipeline.jd_structured_main import PositionV14Extractor  # noqa: E402


POSITION_PRO_SYSTEM = """你是岗位标准化的高精度复核器。请依据岗位标题、完整JD职责和候选岗位定义，从现有岗位字典中选择唯一主要岗位。

规则：
1. 先判断占比最高的核心职责和主要交付物，标题只是证据之一。
2. 必须从candidate_details或all_allowed_positions里的standard_position_id选择，不得创建新岗位；若没有完全同名的专业岗位，选择职责边界最接近的现有宽口径岗位。
3. 专业岗位只有在JD核心职责明确满足其定义时才优先；不得仅凭行业、工具、职级或标题中的一个短词过度细分。
4. candidate_details.score仅用于召回，不是最终答案；必须核对core_definition、positive_signals和negative_signals。
5. 输出一个岗位；信息存在歧义时仍选择证据最强的现有岗位，并降低confidence。

严格输出JSON：{"target_standard_position_id":"","confidence":0.0,"rationale":""}。"""


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open("r", encoding="utf-8-sig") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def write_jsonl(path: Path, rows: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")


def should_review(row: dict[str, Any]) -> bool:
    method = str(row.get("job_normalization_method") or "")
    return (
        method.startswith("V13_SEMANTIC")
        or method == "TIERED_FLASH_PRO"
        or bool(row.get("job_is_pending"))
    )


def build_tasks(
    rows: list[dict[str, Any]], normalizer: PositionV14Extractor
) -> list[dict[str, Any]]:
    tasks: list[dict[str, Any]] = []
    for row in rows:
        if not should_review(row):
            continue
        title = str(row.get("raw_job_title") or "")
        description = str(row.get("jd_text") or "")
        candidates = normalizer._ranked_candidates(title, description)[:20]
        tasks.append(
            {
                "task_id": str(row.get("jd_id") or ""),
                "title": title,
                "description": description[:2400],
                "current_flash_result": {
                    "standard_position_id": str(row.get("standard_job_id") or ""),
                    "standard_position_name": str(row.get("standard_job_name") or ""),
                    "confidence": float(row.get("job_normalization_confidence") or 0),
                    "rationale": str(row.get("job_normalization_reason") or "")[:800],
                },
                "candidate_details": [
                    {
                        "standard_position_id": item["id"],
                        "standard_position_name": item["name"],
                        "position_family": item["family"],
                        "retrieval_score": item["score"],
                        "core_definition": item["core_definition"],
                        "positive_signals": item["positive_signals"],
                        "negative_signals": item["negative_signals"],
                        "boundary_type": item["boundary_type"],
                    }
                    for item in candidates
                ],
                "all_allowed_positions": [
                    {
                        "standard_position_id": item["standard_position_id"],
                        "standard_position_name": item["standard_position_name"],
                        "position_family": item.get("position_family_name", ""),
                        "boundary_type": item.get("fallback_or_specialized", ""),
                    }
                    for item in normalizer.standards
                ],
            }
        )
    return tasks


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--predictions", type=Path, required=True)
    parser.add_argument("--position-dictionary", type=Path, required=True)
    parser.add_argument("--pro-config", type=Path, default=ROOT / "config" / "llm.deepseek.pro.json")
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--budget-cny", type=float, default=5.0)
    parser.add_argument("--max-tasks", type=int, default=200)
    parser.add_argument("--concurrency", type=int, default=6)
    args = parser.parse_args()

    rows = load_jsonl(args.predictions)
    normalizer = PositionV14Extractor(args.position_dictionary)
    tasks = build_tasks(rows, normalizer)
    client = DeepSeekJsonClient(DeepSeekConfig.load(args.pro_config))
    run = run_cached_tasks(
        client=client,
        system_prompt=POSITION_PRO_SYSTEM,
        tasks=tasks,
        cache_path=args.cache,
        execute=args.execute,
        max_tasks=min(args.max_tasks, len(tasks)),
        budget_cny=args.budget_cny,
        expected_output_tokens=400,
        concurrency=args.concurrency,
    )

    accepted: dict[str, dict[str, Any]] = {}
    invalid = 0
    for item in run["results"]:
        if item.get("error") or item.get("dry_run"):
            continue
        result = item.get("result") or {}
        target_id = str(result.get("target_standard_position_id") or "")
        if target_id not in normalizer.by_id:
            invalid += 1
            continue
        accepted[str(item.get("task_id") or "")] = {
            "target_id": target_id,
            "confidence": max(0.0, min(1.0, float(result.get("confidence") or 0))),
            "rationale": str(result.get("rationale") or ""),
        }

    changed = 0
    if args.execute:
        for row in rows:
            decision = accepted.get(str(row.get("jd_id") or ""))
            if not decision:
                continue
            target = normalizer.by_id[decision["target_id"]]
            if str(row.get("standard_job_id") or "") != decision["target_id"]:
                changed += 1
            row["standard_job_id"] = decision["target_id"]
            row["standard_job_name"] = target["standard_position_name"]
            row["job_normalization_confidence"] = decision["confidence"]
            row["job_normalization_method"] = "TIERED_FLASH_PRO"
            row["job_normalization_rule"] = "BLIND_PRO_EXISTING_DICTIONARY_ADJUDICATION"
            row["job_normalization_reason"] = decision["rationale"]
            row["job_is_pending"] = False
        write_jsonl(args.output, rows)

    report = {
        "status": "executed" if args.execute else "preflight_only_no_api_called",
        "gold_labels_read": False,
        "selection_policy": "all V13 semantic, prior tiered-Pro, or pending position results",
        "new_position_policy": "candidate discovery stays downstream; structured parsing selects an existing standard",
        "input_rows": len(rows),
        "review_tasks": len(tasks),
        "accepted_results": len(accepted),
        "invalid_results": invalid,
        "changed_predictions": changed,
        "api": {key: value for key, value in run.items() if key != "results"},
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
