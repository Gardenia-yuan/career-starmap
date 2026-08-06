#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Run the routed Flash -> BGE -> Pro open-skill pipeline.

This is intentionally separate from full-corpus preprocessing. API calls occur
only for records already selected into the capped Flash queue and only when the
caller supplies explicit execute flags.
"""

from __future__ import annotations

import argparse
import json
import math
from collections import Counter
from pathlib import Path
from typing import Any, Dict, Iterable, List

try:
    from ..common.deepseek_client import (
        DeepSeekConfig,
        DeepSeekJsonClient,
        run_cached_tasks,
    )
    from ..common.dictionary_paths import dictionary_dir
    from .hybrid_skill_output import assemble_hybrid_skill_output
    from .open_skill_recall import (
        OPEN_SKILL_EXTRACTION_PROMPT,
        SKILL_NORMALIZATION_PROMPT,
        build_extraction_task,
        build_normalization_task,
        compact_norm,
        exact_skill_lookup,
        is_output_skill,
        validate_normalization,
        validate_open_spans,
    )
    from .tiered_semantic_extraction import (
        LocalEmbeddingBackend,
        SemanticIndex,
        skill_documents,
    )
except ImportError:
    import sys

    ROOT_FOR_IMPORT = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(ROOT_FOR_IMPORT / "src"))
    from common.deepseek_client import (  # type: ignore
        DeepSeekConfig,
        DeepSeekJsonClient,
        run_cached_tasks,
    )
    from common.dictionary_paths import dictionary_dir  # type: ignore
    from preprocessing.hybrid_skill_output import (  # type: ignore
        assemble_hybrid_skill_output,
    )
    from preprocessing.open_skill_recall import (  # type: ignore
        OPEN_SKILL_EXTRACTION_PROMPT,
        SKILL_NORMALIZATION_PROMPT,
        build_extraction_task,
        build_normalization_task,
        compact_norm,
        exact_skill_lookup,
        is_output_skill,
        validate_normalization,
        validate_open_spans,
    )
    from preprocessing.tiered_semantic_extraction import (  # type: ignore
        LocalEmbeddingBackend,
        SemanticIndex,
        skill_documents,
    )


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_QUEUE = (
    ROOT / "outputs" / "cross_year" / "skill_extraction_queues" / "flash_queue.jsonl"
)
DEFAULT_OUTPUT_DIR = ROOT / "outputs" / "cross_year" / "routed_open_skill"
DEFAULT_FLASH_CONFIG = ROOT / "config" / "llm.deepseek.json"
DEFAULT_PRO_CONFIG = ROOT / "config" / "llm.deepseek.pro.json"


def read_jsonl(path: Path) -> Iterable[Dict[str, Any]]:
    with path.open("r", encoding="utf-8-sig") as handle:
        for line in handle:
            if line.strip():
                row = json.loads(line)
                if isinstance(row, dict):
                    yield row


def _validated_results(
    batch: Dict[str, Any],
    task_lookup: Dict[str, Dict[str, Any]],
) -> Dict[str, List[Dict[str, Any]]]:
    result: Dict[str, List[Dict[str, Any]]] = {}
    for row in batch.get("results") or []:
        task_id = str(row.get("task_id") or "")
        model_result = row.get("result")
        task = task_lookup.get(task_id)
        if task and isinstance(model_result, dict):
            result[task_id] = validate_open_spans(task, model_result)
    return result


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="执行分级Flash开放抽取、BGE召回和Pro归一化"
    )
    parser.add_argument("--queue", default=str(DEFAULT_QUEUE))
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR))
    parser.add_argument("--dictionary-version", default="candidate")
    parser.add_argument("--dictionary-dir")
    parser.add_argument("--flash-config", default=str(DEFAULT_FLASH_CONFIG))
    parser.add_argument("--pro-config", default=str(DEFAULT_PRO_CONFIG))
    parser.add_argument(
        "--queue-report",
        help="默认读取Flash队列同目录的queue_report.json以执行全局Pro比例上限",
    )
    parser.add_argument("--model-cache", default=str(ROOT / ".cache" / "fastembed"))
    parser.add_argument("--embedding-top-k", type=int, default=5)
    parser.add_argument("--extraction-min", type=float, default=0.9)
    parser.add_argument("--normalization-min", type=float, default=0.9)
    parser.add_argument("--pro-max-global-jd-rate", type=float, default=0.02)
    parser.add_argument("--budget-cny", type=float, default=20.0)
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--extraction-output-tokens", type=int, default=4096)
    parser.add_argument("--max-records", type=int, default=0)
    parser.add_argument("--execute-extraction", action="store_true")
    parser.add_argument("--execute-normalization", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if not 0 <= args.pro_max_global_jd_rate <= 1:
        raise ValueError("--pro-max-global-jd-rate必须在0到1之间")
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    selected_dictionary_dir = (
        Path(args.dictionary_dir)
        if args.dictionary_dir
        else dictionary_dir(args.dictionary_version)
    )
    skill_data = json.loads(
        (selected_dictionary_dir / "skill_dict.reviewed.json").read_text(
            encoding="utf-8"
        )
    )
    queue_rows = list(read_jsonl(Path(args.queue)))
    if args.max_records:
        queue_rows = queue_rows[: args.max_records]
    open_tasks = [
        build_extraction_task(
            task_id=str(row["task_id"]),
            raw_title=str(row.get("raw_job_title") or ""),
            jd_text=str(row.get("jd_text") or ""),
        )
        for row in queue_rows
    ]
    (output_dir / "open_extraction_tasks.json").write_text(
        json.dumps(open_tasks, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    flash_config = DeepSeekConfig.load(Path(args.flash_config))
    flash_batch = run_cached_tasks(
        client=DeepSeekJsonClient(flash_config),
        system_prompt=OPEN_SKILL_EXTRACTION_PROMPT,
        tasks=open_tasks,
        cache_path=output_dir / "flash_open_cache.jsonl",
        execute=args.execute_extraction,
        max_tasks=len(open_tasks),
        budget_cny=args.budget_cny,
        expected_output_tokens=args.extraction_output_tokens,
        concurrency=args.concurrency,
    )
    open_task_lookup = {str(row["task_id"]): row for row in open_tasks}
    open_by_task = _validated_results(flash_batch, open_task_lookup)
    with (output_dir / "validated_open_spans.jsonl").open(
        "w", encoding="utf-8", newline="\n"
    ) as handle:
        for task_id, spans in open_by_task.items():
            handle.write(
                json.dumps(
                    {"task_id": task_id, "spans": spans},
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
                + "\n"
            )

    normalization_tasks_all: List[Dict[str, Any]] = []
    local_exact_by_source: Dict[str, List[Dict[str, Any]]] = {}
    documents = skill_documents(skill_data)
    if open_by_task:
        backend = LocalEmbeddingBackend(
            cache_dir=Path(args.model_cache),
        )
        index = SemanticIndex("skill", documents, backend)
        exact = exact_skill_lookup(skill_data)
        for source_task_id, spans in open_by_task.items():
            for span in spans:
                if not is_output_skill(span, args.extraction_min):
                    continue
                candidates: Dict[str, Dict[str, Any]] = {}
                exact_name = exact.get(compact_norm(str(span["raw_span"])))
                if exact_name:
                    local_exact_by_source.setdefault(source_task_id, []).append({
                        "normalization_task_id": "",
                        "source_task_id": source_task_id,
                        "raw_span": str(span["raw_span"]),
                        "evidence": str(span["evidence"]),
                        "label_type": str(span["label_type"]),
                        "requirement_status": str(span["requirement_status"]),
                        "extraction_confidence": float(
                            span["extraction_confidence"]
                        ),
                        "decision": "map",
                        "standard_name": exact_name,
                        "normalization_confidence": 0.98,
                        "reason": "validated_open_span_and_exact_dictionary_alias",
                    })
                    continue
                for item in index.search(
                    [str(span["raw_span"])],
                    top_k_per_clause=max(1, args.embedding_top_k),
                    min_score=-1.0,
                    max_results=max(1, args.embedding_top_k),
                ):
                    candidates.setdefault(item.standard_name, {
                        "standard_name": item.standard_name,
                        "embedding_score": item.score,
                        "dictionary_text": documents.get(item.standard_name, ""),
                    })
                normalization_tasks_all.append(build_normalization_task(
                    extraction_id=source_task_id,
                    span=span,
                    candidates=list(candidates.values())[: args.embedding_top_k],
                ))
    queue_report_path = (
        Path(args.queue_report)
        if args.queue_report
        else Path(args.queue).parent / "queue_report.json"
    )
    if queue_report_path.exists():
        queue_report = json.loads(queue_report_path.read_text(encoding="utf-8"))
        total_corpus_rows = int(queue_report.get("input_rows") or len(queue_rows))
    else:
        queue_report = {}
        total_corpus_rows = len(queue_rows)
    pro_eligible_source_ids = {
        str(task["source_task_id"]) for task in normalization_tasks_all
    }
    pro_jd_limit = min(
        len(pro_eligible_source_ids),
        max(
            1 if pro_eligible_source_ids else 0,
            math.floor(total_corpus_rows * args.pro_max_global_jd_rate),
        ),
    )
    queue_priority = {
        str(row["task_id"]): int(row.get("review_priority") or 0)
        for row in queue_rows
    }
    selected_pro_source_ids = set(sorted(
        pro_eligible_source_ids,
        key=lambda task_id: (-queue_priority.get(task_id, 0), task_id),
    )[:pro_jd_limit])
    normalization_tasks = [
        task
        for task in normalization_tasks_all
        if str(task["source_task_id"]) in selected_pro_source_ids
    ]
    (output_dir / "normalization_tasks.json").write_text(
        json.dumps(normalization_tasks, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )

    if args.execute_normalization and not args.execute_extraction and not open_by_task:
        raise SystemExit(
            "没有可归一化的已缓存开放抽取结果；请先执行--execute-extraction"
        )
    pro_config = DeepSeekConfig.load(Path(args.pro_config))
    remaining_budget = max(
        0.0,
        args.budget_cny
        - float(flash_batch.get("estimated_or_actual_spent_cny") or 0),
    )
    pro_batch = run_cached_tasks(
        client=DeepSeekJsonClient(pro_config),
        system_prompt=SKILL_NORMALIZATION_PROMPT,
        tasks=normalization_tasks,
        cache_path=output_dir / "pro_normalization_cache.jsonl",
        execute=args.execute_normalization,
        max_tasks=len(normalization_tasks),
        budget_cny=remaining_budget,
        expected_output_tokens=180,
        concurrency=args.concurrency,
    )
    normalization_task_lookup = {
        str(row["normalization_task_id"]): row for row in normalization_tasks
    }
    normalized_by_source: Dict[str, List[Dict[str, Any]]] = {
        task_id: list(rows)
        for task_id, rows in local_exact_by_source.items()
    }
    for row in pro_batch.get("results") or []:
        task_id = str(row.get("task_id") or "")
        task = normalization_task_lookup.get(task_id)
        model_result = row.get("result")
        if not task or not isinstance(model_result, dict):
            continue
        validated = validate_normalization(task, model_result)
        normalized_by_source.setdefault(
            str(validated["source_task_id"]), []
        ).append(validated)

    totals: Counter[str] = Counter()
    materialized_path = output_dir / "hybrid_skill_outputs.jsonl"
    with materialized_path.open("w", encoding="utf-8", newline="\n") as handle:
        for queue_row in queue_rows:
            task_id = str(queue_row["task_id"])
            assembled = assemble_hybrid_skill_output(
                open_spans=open_by_task.get(task_id, []),
                normalized_rows=normalized_by_source.get(task_id, []),
                keyword_rows=queue_row.get("keyword_matches") or [],
                extraction_min=args.extraction_min,
                normalization_min=args.normalization_min,
            )
            totals.update(assembled["counts"])
            handle.write(
                json.dumps(
                    {"task_id": task_id, **assembled},
                    ensure_ascii=False,
                    separators=(",", ":"),
                )
                + "\n"
            )

    report = {
        "queue_rows": len(queue_rows),
        "dictionary_version_or_dir": (
            args.dictionary_dir or args.dictionary_version
        ),
        "dictionary_dir": str(selected_dictionary_dir.resolve()),
        "architecture": (
            "capped Flash open literal extraction -> local BGE top-k -> "
            "Pro evidence normalization -> mapped and OOV outputs"
        ),
        "flash_model": flash_config.model,
        "pro_model": pro_config.model,
        "flash_output_token_limit": args.extraction_output_tokens,
        "api_called": bool(
            args.execute_extraction or args.execute_normalization
        ),
        "flash_api_called": bool(args.execute_extraction),
        "pro_api_called": bool(args.execute_normalization),
        "validated_open_rows": len(open_by_task),
        "normalization_task_count": len(normalization_tasks),
        "normalization_task_eligible_before_global_cap": len(
            normalization_tasks_all
        ),
        "local_exact_normalization_count": sum(
            len(rows) for rows in local_exact_by_source.values()
        ),
        "pro_global_jd_cap": {
            "source_total_rows": total_corpus_rows,
            "maximum_rate": args.pro_max_global_jd_rate,
            "eligible_jds": len(pro_eligible_source_ids),
            "selected_jds": len(selected_pro_source_ids),
            "actual_rate": (
                round(len(selected_pro_source_ids) / total_corpus_rows, 6)
                if total_corpus_rows
                else 0.0
            ),
        },
        "materialized_counts": dict(totals),
        "flash_run": {
            key: value
            for key, value in flash_batch.items()
            if key != "results"
        },
        "pro_run": {
            key: value for key, value in pro_batch.items() if key != "results"
        },
        "outputs": {
            "materialized": str(materialized_path.resolve()),
            "open_spans": str(
                (output_dir / "validated_open_spans.jsonl").resolve()
            ),
            "normalization_tasks": str(
                (output_dir / "normalization_tasks.json").resolve()
            ),
        },
    }
    (output_dir / "run_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
