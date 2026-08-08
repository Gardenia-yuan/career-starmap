#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Evaluate keyword, open LLM, embedding+LLM normalization, and fusion layers."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, Mapping


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from tools.evaluation.build_independent_skill_gold_v4 import (  # noqa: E402
    best_by_surface,
    load_annotations,
)
from tools.evaluation.evaluate_surface_skill_extraction import evaluate  # noqa: E402
from preprocessing.open_skill_recall import validate_normalization  # noqa: E402
from preprocessing.prepare_cross_year_data import SkillMatcher  # noqa: E402


def load_normalized_chain(
    directory: Path,
    *,
    extraction_min: float,
    normalization_min: float,
) -> tuple[
    Dict[str, list[Dict[str, Any]]],
    Dict[str, list[Dict[str, Any]]],
    Counter[str],
]:
    tasks = {
        str(item["task_id"]): item
        for item in json.loads(
            (directory / "normalization_tasks.json").read_text(encoding="utf-8")
        )
    }
    accepted: Dict[str, list[Dict[str, Any]]] = defaultdict(list)
    non_output: Dict[str, list[Dict[str, Any]]] = defaultdict(list)
    decisions: Counter[str] = Counter()
    with (directory / "normalization_cache.jsonl").open(
        "r", encoding="utf-8"
    ) as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            task = tasks.get(str(row.get("task_id") or ""))
            if task is None or not isinstance(row.get("result"), Mapping):
                continue
            checked = validate_normalization(task, row["result"])
            decisions[checked["decision"]] += 1
            source = checked["source_task_id"]
            if (
                checked["decision"] == "map"
                and checked["extraction_confidence"] >= extraction_min
                and checked["normalization_confidence"] >= normalization_min
            ):
                accepted[source].append(checked)
            else:
                non_output[source].append(checked)
    return accepted, non_output, decisions


def dedupe_spans(values):
    result = []
    seen = set()
    for value in values:
        key = str(value).strip().casefold()
        if key and key not in seen:
            seen.add(key)
            result.append(str(value))
    return result


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--dictionary-dir", required=True)
    parser.add_argument("--flash-pro-dir", required=True)
    parser.add_argument("--pro-flash-dir", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--extraction-min", type=float, default=0.9)
    parser.add_argument("--normalization-min", type=float, default=0.9)
    args = parser.parse_args()

    with Path(args.input).open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    skill_data = json.loads(
        (Path(args.dictionary_dir) / "skill_dict.reviewed.json").read_text(
            encoding="utf-8"
        )
    )
    matcher = SkillMatcher(skill_data)
    keyword = [
        [
            str(item["raw_skill"])
            for item in matcher.match(row.get("职位描述", ""))
            if item.get("source_type") != "inferred"
        ]
        for row in rows
    ]

    flash_pro_dir = Path(args.flash_pro_dir)
    pro_flash_dir = Path(args.pro_flash_dir)
    tasks_a = json.loads(
        (flash_pro_dir / "open_extraction_tasks.json").read_text(encoding="utf-8")
    )
    tasks_b = json.loads(
        (pro_flash_dir / "open_extraction_tasks.json").read_text(encoding="utf-8")
    )
    if tasks_a != tasks_b or len(tasks_a) != len(rows):
        raise ValueError("Model task payloads are not aligned with evaluation rows")
    task_ids = [str(item["task_id"]) for item in tasks_a]
    flash_annotations = load_annotations(flash_pro_dir)
    pro_annotations = load_annotations(pro_flash_dir)
    flash_open = [
        [
            str(item["raw_span"])
            for item in best_by_surface(
                flash_annotations.get(task_id, [])
            ).values()
            if float(item.get("extraction_confidence") or 0)
            >= args.extraction_min
        ]
        for task_id in task_ids
    ]
    pro_open = [
        [
            str(item["raw_span"])
            for item in best_by_surface(
                pro_annotations.get(task_id, [])
            ).values()
            if float(item.get("extraction_confidence") or 0)
            >= args.extraction_min
        ]
        for task_id in task_ids
    ]

    mapped_a, non_output_a, decisions_a = load_normalized_chain(
        flash_pro_dir,
        extraction_min=args.extraction_min,
        normalization_min=args.normalization_min,
    )
    mapped_b, non_output_b, decisions_b = load_normalized_chain(
        pro_flash_dir,
        extraction_min=args.extraction_min,
        normalization_min=args.normalization_min,
    )
    final_a = []
    final_b = []
    dual = []
    for row_index, task_id in enumerate(task_ids):
        spans_a = [
            str(item["raw_span"]) for item in mapped_a.get(task_id, [])
        ]
        spans_b = [
            str(item["raw_span"]) for item in mapped_b.get(task_id, [])
        ]
        standards_a = {
            str(item["standard_name"]): item
            for item in mapped_a.get(task_id, [])
        }
        standards_b = {
            str(item["standard_name"]): item
            for item in mapped_b.get(task_id, [])
        }
        consensus_spans = [
            str(standards_a[standard]["raw_span"])
            for standard in sorted(set(standards_a) & set(standards_b))
        ]
        final_a.append(dedupe_spans([*keyword[row_index], *spans_a]))
        final_b.append(dedupe_spans([*keyword[row_index], *spans_b]))
        dual.append(dedupe_spans([
            *keyword[row_index], *consensus_spans
        ]))

    def both_modes(predictions):
        return {
            "strict": evaluate(rows, predictions, strict=True),
            "overlap": evaluate(rows, predictions, strict=False),
        }

    report = {
        "rows": len(rows),
        "dictionary_dir": str(Path(args.dictionary_dir).resolve()),
        "embedding_model": "BAAI/bge-small-zh-v1.5",
        "embedding_top_k": 5,
        "extraction_min": args.extraction_min,
        "normalization_min": args.normalization_min,
        "layers": {
            "keyword_only": both_modes(keyword),
            "flash_open_before_dictionary": both_modes(flash_open),
            "pro_open_before_dictionary": both_modes(pro_open),
            "keyword_plus_flash_embedding_pro": both_modes(final_a),
            "keyword_plus_pro_embedding_flash": both_modes(final_b),
            "keyword_plus_dual_normalized_consensus": both_modes(dual),
        },
        "normalization_diagnostics": {
            "flash_embedding_pro": {
                "accepted_mapped_span_count": sum(map(len, mapped_a.values())),
                "non_output_span_count": sum(map(len, non_output_a.values())),
                "raw_decisions": dict(decisions_a),
            },
            "pro_embedding_flash": {
                "accepted_mapped_span_count": sum(map(len, mapped_b.values())),
                "non_output_span_count": sum(map(len, non_output_b.values())),
                "raw_decisions": dict(decisions_b),
            },
        },
        "warning": (
            "Flash and Pro participated in V4 construction. Model-layer scores "
            "are consistency diagnostics; keyword and normalization-loss "
            "comparisons remain useful for pipeline attribution."
        ),
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps({
        name: {
            metric: round(100 * values["overlap"][metric], 2)
            for metric in ("precision", "recall", "f1")
        }
        for name, values in report["layers"].items()
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
