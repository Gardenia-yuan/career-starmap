#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Evaluate the frozen large-scale routed skill strategy on surface gold."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Mapping, Sequence, Tuple


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from tools.evaluation.build_independent_skill_gold_v4 import (  # noqa: E402
    best_by_surface,
    load_annotations,
)
from tools.evaluation.evaluate_full_semantic_pipeline_surface import (  # noqa: E402
    load_normalized_chain,
)
from tools.evaluation.evaluate_surface_skill_extraction import (  # noqa: E402
    evaluate,
    similar,
)
from preprocessing.open_skill_recall import (  # noqa: E402
    compact_norm,
    exact_skill_lookup,
    is_output_skill,
)
from preprocessing.prepare_cross_year_data import SkillMatcher  # noqa: E402
from preprocessing.skill_extraction_router import (  # noqa: E402
    route_skill_extraction,
    select_flash_task_ids,
)


def dedupe_pairs(rows: Sequence[Mapping[str, Any]]) -> List[Dict[str, str]]:
    result: List[Dict[str, str]] = []
    seen = set()
    for row in rows:
        raw = str(row.get("raw_span") or row.get("raw_skill") or "").strip()
        standard = str(row.get("standard_name") or "").strip()
        key = (compact_norm(raw), standard)
        if raw and standard and key not in seen:
            seen.add(key)
            result.append({"raw_span": raw, "standard_name": standard})
    return result


def gold_items(row: Mapping[str, str]) -> List[str]:
    return [
        str(item["raw_span"])
        for item in json.loads(row.get("独立技能实体金标JSON") or "[]")
    ]


def normalization_metrics(
    rows: Sequence[Mapping[str, str]],
    predicted_pairs: Sequence[Sequence[Mapping[str, str]]],
    exact_lookup: Mapping[str, str],
) -> Dict[str, Any]:
    addressable_gold = 0
    matched_addressable = 0
    correct = 0
    wrong = 0
    oov_gold = 0
    wrong_pairs: Counter[Tuple[str, str, str]] = Counter()
    missing: Counter[str] = Counter()

    gold_standard_sets: List[set[str]] = []
    predicted_standard_sets: List[set[str]] = []
    for row, pairs in zip(rows, predicted_pairs):
        gold = gold_items(row)
        references = [exact_lookup.get(compact_norm(value)) for value in gold]
        addressable_gold += sum(bool(value) for value in references)
        oov_gold += sum(not value for value in references)
        gold_standard_sets.append({value for value in references if value})
        predicted_standard_sets.append({
            str(pair["standard_name"])
            for pair in pairs
            if pair.get("standard_name")
        })

        candidates = []
        for gold_index, gold_value in enumerate(gold):
            for prediction_index, pair in enumerate(pairs):
                score = similar(
                    gold_value,
                    str(pair.get("raw_span") or ""),
                    strict=False,
                )
                if score:
                    candidates.append((score, gold_index, prediction_index))
        used_gold = set()
        used_prediction = set()
        for _, gold_index, prediction_index in sorted(
            candidates, reverse=True
        ):
            if (
                gold_index in used_gold
                or prediction_index in used_prediction
            ):
                continue
            used_gold.add(gold_index)
            used_prediction.add(prediction_index)
            reference = references[gold_index]
            if not reference:
                continue
            matched_addressable += 1
            predicted_standard = str(
                pairs[prediction_index].get("standard_name") or ""
            )
            if predicted_standard == reference:
                correct += 1
            else:
                wrong += 1
                wrong_pairs[(
                    gold[gold_index],
                    reference,
                    predicted_standard,
                )] += 1
        for gold_index, reference in enumerate(references):
            if reference and gold_index not in used_gold:
                missing[gold[gold_index]] += 1

    standard_tp = standard_fp = standard_fn = 0
    for gold_set, predicted_set in zip(
        gold_standard_sets, predicted_standard_sets
    ):
        standard_tp += len(gold_set & predicted_set)
        standard_fp += len(predicted_set - gold_set)
        standard_fn += len(gold_set - predicted_set)
    standard_precision = (
        standard_tp / (standard_tp + standard_fp)
        if standard_tp + standard_fp
        else 0.0
    )
    standard_recall = (
        standard_tp / (standard_tp + standard_fn)
        if standard_tp + standard_fn
        else 0.0
    )
    standard_f1 = (
        2 * standard_precision * standard_recall
        / (standard_precision + standard_recall)
        if standard_precision + standard_recall
        else 0.0
    )
    return {
        "gold_surface_entities": addressable_gold + oov_gold,
        "dictionary_addressable_gold_entities": addressable_gold,
        "dictionary_oov_gold_entities": oov_gold,
        "dictionary_addressable_rate": (
            addressable_gold / (addressable_gold + oov_gold)
            if addressable_gold + oov_gold
            else 0.0
        ),
        "matched_addressable_mapping_attempts": matched_addressable,
        "correct_standard_mappings": correct,
        "wrong_standard_mappings": wrong,
        "conditional_normalization_accuracy": (
            correct / (correct + wrong) if correct + wrong else 0.0
        ),
        "normalization_coverage_on_addressable_gold": (
            matched_addressable / addressable_gold
            if addressable_gold
            else 0.0
        ),
        "correct_normalization_recall_on_addressable_gold": (
            correct / addressable_gold if addressable_gold else 0.0
        ),
        "addressable_standard_end_to_end": {
            "tp": standard_tp,
            "fp": standard_fp,
            "fn": standard_fn,
            "precision": standard_precision,
            "recall": standard_recall,
            "f1": standard_f1,
        },
        "top_wrong_mappings": [
            {
                "gold_surface": gold_surface,
                "reference_standard": reference,
                "predicted_standard": predicted,
                "count": count,
            }
            for (gold_surface, reference, predicted), count
            in wrong_pairs.most_common(30)
        ],
        "top_missing_addressable_gold": missing.most_common(30),
        "scope_warning": (
            "Accuracy is scored only where an independent gold surface has "
            "an exact V5.3 standard/alias reference. OOV gold entities are "
            "reported separately and never force-mapped."
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--dictionary-dir", required=True)
    parser.add_argument("--flash-pro-dir", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--extraction-min", type=float, default=0.9)
    parser.add_argument("--normalization-min", type=float, default=0.9)
    parser.add_argument("--flash-max-rate", type=float, default=0.10)
    parser.add_argument(
        "--flash-high-risk-max-rate", type=float, default=0.08
    )
    parser.add_argument("--pro-max-rate", type=float, default=0.02)
    args = parser.parse_args()

    with Path(args.input).open(
        "r", encoding="utf-8-sig", newline=""
    ) as handle:
        rows = list(csv.DictReader(handle))
    skill_data = json.loads(
        (Path(args.dictionary_dir) / "skill_dict.reviewed.json").read_text(
            encoding="utf-8"
        )
    )
    matcher = SkillMatcher(skill_data)
    tasks = json.loads(
        (Path(args.flash_pro_dir) / "open_extraction_tasks.json").read_text(
            encoding="utf-8"
        )
    )
    if len(tasks) != len(rows):
        raise ValueError("Evaluation rows and cached tasks are not aligned")
    task_ids = [str(task["task_id"]) for task in tasks]
    annotations = load_annotations(Path(args.flash_pro_dir))
    mapped, non_output, decisions = load_normalized_chain(
        Path(args.flash_pro_dir),
        extraction_min=args.extraction_min,
        normalization_min=args.normalization_min,
    )

    keyword_rows: List[List[Dict[str, Any]]] = []
    candidate_only_rows: List[List[Dict[str, Any]]] = []
    routes: List[Dict[str, Any]] = []
    for row in rows:
        description = str(row.get("职位描述") or "")
        keyword = [
            item
            for item in matcher.match(description)
            if item.get("source_type") != "inferred"
        ]
        candidates = matcher.match_candidate_only(description)
        keyword_rows.append(keyword)
        candidate_only_rows.append(candidates)
        routes.append(route_skill_extraction(
            raw_title=str(row.get("招聘岗位") or ""),
            jd_text=description,
            keyword_count=len(keyword),
            candidate_only_count=len(candidates),
        ))

    flash_selection = select_flash_task_ids(
        [
            {
                "task_id": task_id,
                "review_priority": route["review_priority"],
                "flash_high_risk": route["run_flash"],
                "flash_exploration_eligible": (
                    route["run_embedding"] or route["technical_jd"]
                ),
                "exploration_stratum": (
                    row.get("标注岗位类型")
                    or row.get("招聘岗位")
                    or "unknown"
                ),
                "raw_job_title": row.get("招聘岗位") or "",
            }
            for row, route, task_id in zip(rows, routes, task_ids)
        ],
        total_rows=len(rows),
        global_max_rate=args.flash_max_rate,
        high_risk_max_rate=args.flash_high_risk_max_rate,
    )
    selected_flash = set(flash_selection["selected_task_ids"])
    pro_eligible = [
        task_id
        for task_id in selected_flash
        if mapped.get(task_id) or non_output.get(task_id)
    ]
    pro_allowance = (
        max(1, int(len(rows) * args.pro_max_rate))
        if pro_eligible and args.pro_max_rate > 0
        else 0
    )
    selected_pro = set(sorted(
        pro_eligible,
        key=lambda task_id: (
            -int(
                routes[task_ids.index(task_id)].get("review_priority") or 0
            ),
            task_id,
        ),
    )[:pro_allowance])

    entity_predictions: List[List[str]] = []
    mapping_predictions: List[List[Dict[str, str]]] = []
    flash_open_added = 0
    pro_mapped_added = 0
    local_exact_added = 0
    exact_lookup = exact_skill_lookup(skill_data)
    for index, task_id in enumerate(task_ids):
        keyword_pairs = dedupe_pairs(keyword_rows[index])
        entity_values = [
            str(item["raw_skill"]) for item in keyword_rows[index]
        ]
        final_pairs = list(keyword_pairs)
        if task_id in selected_flash:
            open_spans = [
                item
                for item in best_by_surface(
                    annotations.get(task_id, [])
                ).values()
                if is_output_skill(item, args.extraction_min)
            ]
            before = len({
                compact_norm(value) for value in entity_values
            })
            entity_values.extend(
                str(item["raw_span"]) for item in open_spans
            )
            entity_values = list(dict.fromkeys(entity_values))
            flash_open_added += max(
                0,
                len({compact_norm(value) for value in entity_values}) - before,
            )
            exact_pairs = []
            for item in open_spans:
                raw_span = str(item["raw_span"])
                exact_standard = exact_lookup.get(compact_norm(raw_span))
                if exact_standard:
                    exact_pairs.append({
                        "raw_span": raw_span,
                        "standard_name": exact_standard,
                    })
            before_pairs = len(dedupe_pairs(final_pairs))
            final_pairs = dedupe_pairs([*final_pairs, *exact_pairs])
            local_exact_added += max(0, len(final_pairs) - before_pairs)
        if task_id in selected_pro:
            semantic_pairs = [
                {
                    "raw_span": str(item["raw_span"]),
                    "standard_name": str(item["standard_name"]),
                }
                for item in mapped.get(task_id, [])
            ]
            before_pairs = len(dedupe_pairs(final_pairs))
            final_pairs = dedupe_pairs([*final_pairs, *semantic_pairs])
            pro_mapped_added += max(0, len(final_pairs) - before_pairs)
        entity_predictions.append(entity_values)
        mapping_predictions.append(final_pairs)

    strict = evaluate(rows, entity_predictions, strict=True)
    overlap = evaluate(rows, entity_predictions, strict=False)
    normalization = normalization_metrics(
        rows,
        mapping_predictions,
        exact_lookup,
    )
    route_counts = Counter(route["stage"] for route in routes)
    report = {
        "protocol": {
            "dictionary": str(Path(args.dictionary_dir).resolve()),
            "strategy": (
                "all JD keyword direct output; local embedding candidate queue; "
                "Flash only routed high-priority JD under global cap; Pro only "
                "routed normalization under global cap; OOV open entities retained"
            ),
            "flash_max_rate": args.flash_max_rate,
            "flash_high_risk_max_rate": args.flash_high_risk_max_rate,
            "pro_max_rate": args.pro_max_rate,
            "embedding_direct_additions": 0,
            "thresholds_frozen_before_this_evaluation": True,
            "new_api_calls": 0,
            "cache_compatibility": (
                "current model/prompt/task hashes matched before evaluation"
            ),
        },
        "rows": len(rows),
        "routing": {
            "stage_counts": dict(route_counts),
            "embedding_eligible_rows": sum(
                bool(route["run_embedding"]) for route in routes
            ),
            "candidate_only_occurrences": sum(
                len(values) for values in candidate_only_rows
            ),
            "candidate_only_rows": sum(
                bool(values) for values in candidate_only_rows
            ),
            "flash_eligible_rows": sum(
                bool(route["run_flash"]) for route in routes
            ),
            "flash_selected_rows": len(selected_flash),
            "flash_selected_high_risk_rows": len(
                flash_selection["selected_high_risk_task_ids"]
            ),
            "flash_selected_exploration_rows": len(
                flash_selection["selected_exploration_task_ids"]
            ),
            "pro_selected_rows": len(selected_pro),
            "flash_open_entities_added": flash_open_added,
            "local_exact_standards_added": local_exact_added,
            "pro_mapped_standards_added": pro_mapped_added,
        },
        "original_surface_entity_extraction": {
            "strict": strict,
            "overlap": overlap,
        },
        "standard_normalization": normalization,
        "normalization_cache_diagnostics_full_200_not_all_published": {
            "raw_decisions": dict(decisions),
            "accepted_mapped_span_count": sum(map(len, mapped.values())),
            "non_output_span_count": sum(map(len, non_output.values())),
        },
        "warnings": [
            (
                "The embedding queue is candidate-only in the frozen scalable "
                "policy and therefore contributes zero direct final additions."
            ),
            (
                "Flash/Pro participated in construction of the independent V4 "
                "gold; the two routed LLM rows are consistency evidence, not a "
                "fully independent model-generalization estimate."
            ),
            (
                "NEWTEST is retained as quasi-independent acceptance data; no "
                "OOV term, alias, rule, or threshold was changed in this run."
            ),
        ],
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    summary = {
        "entity_overlap": {
            metric: round(100 * overlap[metric], 2)
            for metric in ("precision", "recall", "f1")
        },
        "normalization": {
            key: round(100 * normalization[key], 2)
            for key in (
                "dictionary_addressable_rate",
                "conditional_normalization_accuracy",
                "normalization_coverage_on_addressable_gold",
                "correct_normalization_recall_on_addressable_gold",
            )
        },
        "routing": report["routing"],
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
