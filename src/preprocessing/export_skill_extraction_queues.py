#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Export cost-capped skill extraction queues from normalized JD JSONL."""

from __future__ import annotations

import argparse
import heapq
import json
import math
from pathlib import Path
from typing import Any, Dict, Iterable, List, Tuple

try:
    from .skill_extraction_router import select_flash_task_ids
except ImportError:
    import sys

    ROOT_FOR_IMPORT = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(ROOT_FOR_IMPORT / "src"))
    from preprocessing.skill_extraction_router import select_flash_task_ids


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_INPUT = ROOT / "outputs" / "cross_year" / "normalized_jds_2020_2026.jsonl"
DEFAULT_OUTPUT_DIR = ROOT / "outputs" / "cross_year" / "skill_extraction_queues"


def capped_count(total_rows: int, rate: float, eligible_rows: int) -> int:
    """Return a strict global rate cap while allowing one task for small samples."""

    if total_rows <= 0 or eligible_rows <= 0 or rate <= 0:
        return 0
    allowance = max(1, math.floor(total_rows * rate))
    return min(allowance, eligible_rows)


def _task(record: Dict[str, Any], stage: str) -> Dict[str, Any]:
    route = record.get("skill_extraction_route") or {}
    return {
        "task_id": record.get("jd_id"),
        "stage": stage,
        "review_priority": int(route.get("review_priority") or 0),
        "routing_reasons": route.get("reasons") or [],
        "raw_job_title": record.get("raw_job_title") or "",
        "jd_text": record.get("cleaned_description") or "",
        "keyword_skills": record.get("unique_skill_names") or [],
        "keyword_matches": record.get("normalized_skills") or [],
        "candidate_only_matches": record.get("skill_candidate_only_matches") or [],
        "year": record.get("year"),
        "company": record.get("company"),
        "flash_high_risk": bool(route.get("run_flash")),
        "flash_exploration_eligible": bool(
            route.get("run_embedding") or route.get("technical_jd")
        ),
        "exploration_stratum": (
            record.get("standard_job_name")
            or record.get("job_family")
            or record.get("raw_job_title")
            or "unknown"
        ),
    }


def _push_top(
    heap: List[Tuple[int, str, Dict[str, Any]]],
    task: Dict[str, Any],
    maximum: int,
) -> None:
    if maximum <= 0:
        return
    item = (
        int(task.get("review_priority") or 0),
        str(task.get("task_id") or ""),
        task,
    )
    if len(heap) < maximum:
        heapq.heappush(heap, item)
    elif item[:2] > heap[0][:2]:
        heapq.heapreplace(heap, item)


def export_queues(
    records: Iterable[Dict[str, Any]],
    output_dir: Path,
    *,
    flash_max_rate: float = 0.10,
    flash_high_risk_max_rate: float = 0.08,
    pro_max_rate: float = 0.02,
) -> Dict[str, Any]:
    """Write local embedding and globally capped LLM queues.

    The input is streamed. Only eligible Flash/Pro task metadata is retained
    until the global row count is known; the full JD corpus is never loaded.
    """

    output_dir.mkdir(parents=True, exist_ok=True)
    embedding_path = output_dir / "embedding_queue.jsonl"
    flash_spool_path = output_dir / ".flash_candidates.tmp.jsonl"
    pro_spool_path = output_dir / ".pro_candidates.tmp.jsonl"
    total_rows = 0
    embedding_rows = 0
    flash_high_risk_eligible = 0
    flash_pool_eligible = 0
    pro_eligible = 0

    with (
        embedding_path.open("w", encoding="utf-8", newline="\n") as embedding,
        flash_spool_path.open("w", encoding="utf-8", newline="\n") as flash_spool,
        pro_spool_path.open("w", encoding="utf-8", newline="\n") as pro_spool,
    ):
        for record in records:
            total_rows += 1
            route = record.get("skill_extraction_route") or {}
            if route.get("run_embedding"):
                embedding.write(
                    json.dumps(
                        _task(record, "local_embedding_review"),
                        ensure_ascii=False,
                        separators=(",", ":"),
                    )
                    + "\n"
                )
                embedding_rows += 1
            if route.get("run_flash") or route.get("run_embedding"):
                flash_spool.write(
                    json.dumps(
                        _task(record, "flash_open_extraction"),
                        ensure_ascii=False,
                        separators=(",", ":"),
                    )
                    + "\n"
                )
                flash_pool_eligible += 1
                flash_high_risk_eligible += bool(route.get("run_flash"))
            if route.get("run_pro"):
                pro_spool.write(
                    json.dumps(
                        _task(record, "pro_adjudication"),
                        ensure_ascii=False,
                        separators=(",", ":"),
                    )
                    + "\n"
                )
                pro_eligible += 1

    pro_limit = capped_count(total_rows, pro_max_rate, pro_eligible)
    pro_heap: List[Tuple[int, str, Dict[str, Any]]] = []
    flash_metadata = []
    for task in read_jsonl(flash_spool_path):
        flash_metadata.append({
            key: task.get(key)
            for key in (
                "task_id",
                "review_priority",
                "flash_high_risk",
                "flash_exploration_eligible",
                "exploration_stratum",
                "raw_job_title",
            )
        })
    flash_selection = select_flash_task_ids(
        flash_metadata,
        total_rows=total_rows,
        global_max_rate=flash_max_rate,
        high_risk_max_rate=flash_high_risk_max_rate,
    )
    selected_flash_ids = set(flash_selection["selected_task_ids"])
    selected_flash_tasks = {}
    for task in read_jsonl(flash_spool_path):
        task_id = str(task.get("task_id") or "")
        if task_id in selected_flash_ids:
            selected_flash_tasks[task_id] = task
    for task in read_jsonl(pro_spool_path):
        _push_top(pro_heap, task, pro_limit)

    selected = {
        "flash": [
            selected_flash_tasks[task_id]
            for task_id in flash_selection["selected_task_ids"]
            if task_id in selected_flash_tasks
        ],
        "pro": [
            item[2]
            for item in sorted(pro_heap, key=lambda row: (-row[0], row[1]))
        ],
    }
    paths = {
        "flash": output_dir / "flash_queue.jsonl",
        "pro": output_dir / "pro_queue.jsonl",
    }
    for name, path in paths.items():
        with path.open("w", encoding="utf-8", newline="\n") as handle:
            for task in selected[name]:
                handle.write(
                    json.dumps(task, ensure_ascii=False, separators=(",", ":"))
                    + "\n"
                )

    report = {
        "input_rows": total_rows,
        "embedding": {
            "eligible_and_selected": embedding_rows,
            "rate": round(embedding_rows / total_rows, 6) if total_rows else 0.0,
            "api_cost": 0,
            "queue": str(embedding_path.resolve()),
        },
        "flash": {
            "high_risk_eligible": flash_high_risk_eligible,
            "exploration_pool_eligible": flash_pool_eligible,
            "selected": len(selected["flash"]),
            "global_max_rate": flash_max_rate,
            "high_risk_max_rate": flash_high_risk_max_rate,
            "selected_high_risk": len(
                flash_selection["selected_high_risk_task_ids"]
            ),
            "selected_exploration": len(
                flash_selection["selected_exploration_task_ids"]
            ),
            "actual_rate": (
                round(len(selected["flash"]) / total_rows, 6)
                if total_rows
                else 0.0
            ),
            "deferred_pool": flash_pool_eligible - len(selected["flash"]),
            "queue": str(paths["flash"].resolve()),
        },
        "pro": {
            "eligible": pro_eligible,
            "selected": len(selected["pro"]),
            "global_max_rate": pro_max_rate,
            "actual_rate": (
                round(len(selected["pro"]) / total_rows, 6)
                if total_rows
                else 0.0
            ),
            "deferred": pro_eligible - len(selected["pro"]),
            "queue": str(paths["pro"].resolve()),
        },
        "policy": (
            "all_keyword; all eligible local embedding; "
            "Flash/Pro selected by priority under strict global caps"
        ),
    }
    (output_dir / "queue_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    flash_spool_path.unlink(missing_ok=True)
    pro_spool_path.unlink(missing_ok=True)
    return report


def read_jsonl(path: Path) -> Iterable[Dict[str, Any]]:
    with path.open("r", encoding="utf-8-sig") as handle:
        for line in handle:
            if line.strip():
                yield json.loads(line)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="导出受预算约束的技能抽取任务队列")
    parser.add_argument("--input", default=str(DEFAULT_INPUT))
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR))
    parser.add_argument("--flash-max-rate", type=float, default=0.10)
    parser.add_argument(
        "--flash-high-risk-max-rate", type=float, default=0.08
    )
    parser.add_argument("--pro-max-rate", type=float, default=0.02)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if not 0 <= args.flash_max_rate <= 1:
        raise ValueError("--flash-max-rate必须在0到1之间")
    if not 0 <= args.flash_high_risk_max_rate <= args.flash_max_rate:
        raise ValueError(
            "--flash-high-risk-max-rate必须在0到--flash-max-rate之间"
        )
    if not 0 <= args.pro_max_rate <= 1:
        raise ValueError("--pro-max-rate必须在0到1之间")
    report = export_queues(
        read_jsonl(Path(args.input)),
        Path(args.output_dir),
        flash_max_rate=args.flash_max_rate,
        flash_high_risk_max_rate=args.flash_high_risk_max_rate,
        pro_max_rate=args.pro_max_rate,
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
