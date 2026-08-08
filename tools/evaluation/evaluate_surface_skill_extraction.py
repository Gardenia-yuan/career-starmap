#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Evaluate skill mention extraction against dictionary-blind surface gold."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Dict, Iterable, Mapping, Sequence


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from tools.evaluation.build_independent_skill_gold_v4 import (  # noqa: E402
    best_by_surface,
    load_annotations,
)
from preprocessing.open_skill_recall import compact_norm  # noqa: E402
from preprocessing.prepare_cross_year_data import SkillMatcher  # noqa: E402


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--dictionary-dir", action="append", required=True)
    parser.add_argument("--flash-dir")
    parser.add_argument("--pro-dir")
    parser.add_argument("--output", required=True)
    return parser.parse_args()


def similar(left: str, right: str, *, strict: bool) -> float:
    a, b = compact_norm(left), compact_norm(right)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    if strict:
        return 0.0
    shorter, longer = sorted((a, b), key=len)
    containment = (
        len(shorter) / len(longer)
        if shorter in longer and len(shorter) >= 2
        else 0.0
    )
    sequence = SequenceMatcher(None, a, b).ratio()
    score = max(containment, sequence)
    return score if score >= 0.72 else 0.0


def match_row(
    gold: Sequence[str],
    predicted: Sequence[str],
    *,
    strict: bool,
) -> tuple[int, int, int, list[str], list[str]]:
    candidates = []
    for gold_index, gold_value in enumerate(gold):
        for prediction_index, prediction_value in enumerate(predicted):
            score = similar(gold_value, prediction_value, strict=strict)
            if score:
                candidates.append((score, gold_index, prediction_index))
    used_gold = set()
    used_prediction = set()
    for _, gold_index, prediction_index in sorted(candidates, reverse=True):
        if gold_index in used_gold or prediction_index in used_prediction:
            continue
        used_gold.add(gold_index)
        used_prediction.add(prediction_index)
    tp = len(used_gold)
    fp_values = [
        value for index, value in enumerate(predicted)
        if index not in used_prediction
    ]
    fn_values = [
        value for index, value in enumerate(gold)
        if index not in used_gold
    ]
    return tp, len(fp_values), len(fn_values), fp_values, fn_values


def evaluate(
    rows: Sequence[Mapping[str, str]],
    predictions: Sequence[Sequence[str]],
    *,
    strict: bool,
) -> Dict[str, Any]:
    tp = fp = fn = 0
    fp_counter: Counter[str] = Counter()
    fn_counter: Counter[str] = Counter()
    errors = []
    for index, (row, predicted_values) in enumerate(zip(rows, predictions)):
        gold_items = json.loads(row.get("独立技能实体金标JSON") or "[]")
        gold = [str(item["raw_span"]) for item in gold_items]
        predicted = list(dict.fromkeys(
            value for value in predicted_values if str(value).strip()
        ))
        row_tp, row_fp, row_fn, fp_values, fn_values = match_row(
            gold, predicted, strict=strict
        )
        tp += row_tp
        fp += row_fp
        fn += row_fn
        fp_counter.update(fp_values)
        fn_counter.update(fn_values)
        if fp_values or fn_values:
            errors.append({
                "row_index": index,
                "招聘岗位": row.get("招聘岗位", ""),
                "false_positive": fp_values,
                "false_negative": fn_values,
            })
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = (
        2 * precision * recall / (precision + recall)
        if precision + recall else 0.0
    )
    return {
        "rows": len(rows),
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "top_false_positive": fp_counter.most_common(30),
        "top_false_negative": fn_counter.most_common(30),
        "errors": errors,
    }


def annotation_predictions(
    annotations: Mapping[str, Sequence[Mapping[str, Any]]],
    task_ids: Sequence[str],
) -> list[list[str]]:
    return [
        [
            str(item["raw_span"])
            for item in best_by_surface(annotations.get(task_id, [])).values()
        ]
        for task_id in task_ids
    ]


def main() -> None:
    args = parse_args()
    with Path(args.input).open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    report: Dict[str, Any] = {
        "rows": len(rows),
        "gold_scope": "dictionary-blind literal skill entities",
        "overlap_rule": (
            "one-to-one exact compact match, or containment/SequenceMatcher "
            "similarity >= 0.72"
        ),
        "dictionary_versions": {},
        "model_consistency_diagnostics": {},
    }
    for directory_value in args.dictionary_dir:
        directory = Path(directory_value)
        skill_data = json.loads(
            (directory / "skill_dict.reviewed.json").read_text(encoding="utf-8")
        )
        matcher = SkillMatcher(skill_data)
        all_predictions = []
        core_predictions = []
        for row in rows:
            matched = matcher.match(row.get("职位描述", ""))
            all_predictions.append([
                str(item["raw_skill"]) for item in matched
                if item.get("source_type") != "inferred"
            ])
            core_predictions.append([
                str(item["raw_skill"]) for item in matched
                if (
                    item.get("source_type") != "inferred"
                    and item.get("include_in_core_evaluation", True)
                )
            ])
        report["dictionary_versions"][directory.name] = {
            "standard_skill_count": len(skill_data.get("skills", {})),
            "alias_count": sum(
                len(values)
                for values in skill_data.get("skill_synonyms", {}).values()
            ),
            "all_literal_aliases": {
                "strict": evaluate(rows, all_predictions, strict=True),
                "overlap": evaluate(rows, all_predictions, strict=False),
            },
            "core_only": {
                "strict": evaluate(rows, core_predictions, strict=True),
                "overlap": evaluate(rows, core_predictions, strict=False),
            },
        }

    if args.flash_dir and args.pro_dir:
        flash_dir = Path(args.flash_dir)
        pro_dir = Path(args.pro_dir)
        flash_tasks = json.loads(
            (flash_dir / "open_extraction_tasks.json").read_text(encoding="utf-8")
        )
        task_ids = [str(item["task_id"]) for item in flash_tasks]
        flash_predictions = annotation_predictions(
            load_annotations(flash_dir), task_ids
        )
        pro_predictions = annotation_predictions(
            load_annotations(pro_dir), task_ids
        )
        report["model_consistency_diagnostics"] = {
            "warning": (
                "Flash and Pro participated in gold construction; these are "
                "consistency diagnostics, not independent generalization metrics"
            ),
            "flash": {
                "strict": evaluate(rows, flash_predictions, strict=True),
                "overlap": evaluate(rows, flash_predictions, strict=False),
            },
            "pro": {
                "strict": evaluate(rows, pro_predictions, strict=True),
                "overlap": evaluate(rows, pro_predictions, strict=False),
            },
        }

    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    summary = {
        name: {
            scope: {
                metric: round(
                    100 * values[scope]["overlap"][metric], 2
                )
                for metric in ("precision", "recall", "f1")
            }
            for scope in ("all_literal_aliases", "core_only")
        }
        for name, values in report["dictionary_versions"].items()
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
