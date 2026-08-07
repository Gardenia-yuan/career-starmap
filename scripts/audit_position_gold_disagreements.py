#!/usr/bin/env python3
"""Dual-model A/B audit of position-label disagreements.

This script is a label-quality audit, not an inference stage.  Option order is
hash-randomized and the models are not told which option is the current gold.
It only produces recommendations; applying them requires a separate reviewed
step.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from common.deepseek_client import DeepSeekConfig, DeepSeekJsonClient, run_cached_tasks  # noqa: E402


SYSTEM = """你是岗位金标质量仲裁员。请只依据岗位标题、完整JD职责和两个匿名标准岗位定义，判断唯一主要岗位。

要求：
1. 先判断核心职责、主要交付物和职责占比；标题、行业、工具和职级不能单独决定答案。
2. 选项A/B的顺序是随机的，你不知道哪个是现有标注或模型预测。
3. 若A或B明显更符合主要职责，选择它；若两者都不合理，选择NEITHER。
4. 只有证据充分时confidence才可达到0.90以上。
5. evidence_quote必须摘录JD中的短证据，禁止提及“金标”“预测”或选项来源。

严格输出JSON：{"choice":"A|B|NEITHER","confidence":0.0,"rationale":"","evidence_quote":""}。"""


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open("r", encoding="utf-8-sig") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def stable_swap(task_id: str) -> bool:
    return int(hashlib.sha256(task_id.encode("utf-8")).hexdigest()[:2], 16) % 2 == 1


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--gold", type=Path, required=True)
    parser.add_argument("--predictions", type=Path, required=True)
    parser.add_argument("--position-dictionary", type=Path, required=True)
    parser.add_argument("--flash-config", type=Path, default=ROOT / "config" / "llm.deepseek.json")
    parser.add_argument("--pro-config", type=Path, default=ROOT / "config" / "llm.deepseek.pro.json")
    parser.add_argument("--cache-dir", type=Path, required=True)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--budget-cny", type=float, default=2.0)
    parser.add_argument("--concurrency", type=int, default=6)
    args = parser.parse_args()

    gold_rows = load_jsonl(args.gold)
    predictions = load_jsonl(args.predictions)
    dictionary = json.loads(args.position_dictionary.read_text(encoding="utf-8"))
    by_id = {str(row["standard_position_id"]): row for row in dictionary["standards"]}
    gold_by_id = {str(row["测试ID"]): row for row in gold_rows}

    tasks: list[dict[str, Any]] = []
    option_maps: dict[str, dict[str, str]] = {}
    for pred in predictions:
        task_id = str(pred.get("jd_id") or "")
        gold = gold_by_id[task_id]
        gold_id = str(gold.get("最新金标_标准岗位ID") or "")
        pred_id = str(pred.get("standard_job_id") or "")
        if not gold_id or not pred_id or gold_id == pred_id:
            continue
        pair = [("gold", gold_id), ("alternative", pred_id)]
        if stable_swap(task_id):
            pair.reverse()
        option_map = {"A": pair[0][1], "B": pair[1][1]}
        option_maps[task_id] = option_map

        def option(label: str) -> dict[str, Any]:
            row = by_id[option_map[label]]
            return {
                "standard_position_id": row["standard_position_id"],
                "standard_position_name": row["standard_position_name"],
                "position_family": row.get("position_family_name", ""),
                "core_definition": row.get("core_definition", ""),
                "positive_signals": row.get("positive_signals", ""),
                "negative_signals": row.get("negative_signals", ""),
                "boundary_type": row.get("fallback_or_specialized", ""),
            }

        tasks.append({
            "task_id": task_id,
            "title": str(pred.get("raw_job_title") or ""),
            "description": str(pred.get("jd_text") or "")[:3000],
            "option_A": option("A"),
            "option_B": option("B"),
        })

    runs: dict[str, dict[str, Any]] = {}
    per_model_budget = args.budget_cny / 2
    for model_name, config_path in (("flash", args.flash_config), ("pro", args.pro_config)):
        client = DeepSeekJsonClient(DeepSeekConfig.load(config_path))
        runs[model_name] = run_cached_tasks(
            client=client,
            system_prompt=SYSTEM,
            tasks=tasks,
            cache_path=args.cache_dir / f"{model_name}.jsonl",
            execute=args.execute,
            max_tasks=len(tasks),
            budget_cny=per_model_budget,
            expected_output_tokens=420,
            concurrency=args.concurrency,
        )

    model_decisions: dict[str, dict[str, dict[str, Any]]] = {}
    for model_name, run in runs.items():
        for item in run["results"]:
            if item.get("error") or item.get("dry_run"):
                continue
            result = item.get("result") or {}
            choice = str(result.get("choice") or "").upper()
            task_id = str(item.get("task_id") or "")
            if choice not in {"A", "B", "NEITHER"}:
                continue
            model_decisions.setdefault(task_id, {})[model_name] = {
                "choice": choice,
                "chosen_id": option_maps[task_id].get(choice, ""),
                "confidence": float(result.get("confidence") or 0),
                "rationale": str(result.get("rationale") or ""),
                "evidence_quote": str(result.get("evidence_quote") or ""),
            }

    recommendations: list[dict[str, Any]] = []
    for task in tasks:
        task_id = task["task_id"]
        decisions = model_decisions.get(task_id, {})
        gold_id = str(gold_by_id[task_id]["最新金标_标准岗位ID"])
        consensus_id = ""
        if len(decisions) == 2:
            chosen = {row["chosen_id"] for row in decisions.values()}
            high_confidence = all(row["confidence"] >= 0.90 for row in decisions.values())
            if len(chosen) == 1 and "" not in chosen and high_confidence:
                consensus_id = next(iter(chosen))
        recommendations.append({
            "task_id": task_id,
            "title": task["title"],
            "current_gold_id": gold_id,
            "current_gold_name": by_id[gold_id]["standard_position_name"],
            "alternative_id": next(value for value in option_maps[task_id].values() if value != gold_id),
            "alternative_name": by_id[next(value for value in option_maps[task_id].values() if value != gold_id)]["standard_position_name"],
            "option_order": option_maps[task_id],
            "flash": decisions.get("flash"),
            "pro": decisions.get("pro"),
            "high_confidence_consensus_id": consensus_id,
            "recommend_gold_change": bool(consensus_id and consensus_id != gold_id),
        })

    report = {
        "status": "executed" if args.execute else "preflight_only_no_api_called",
        "audit_scope": "all non-empty position disagreements",
        "anonymous_option_order": True,
        "automatic_gold_write": False,
        "disagreement_count": len(tasks),
        "recommended_change_count": sum(row["recommend_gold_change"] for row in recommendations),
        "api": {
            name: {key: value for key, value in run.items() if key != "results"}
            for name, run in runs.items()
        },
        "recommendations": recommendations,
    }
    args.report.parent.mkdir(parents=True, exist_ok=True)
    args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({key: value for key, value in report.items() if key != "recommendations"}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
