#!/usr/bin/env python3
"""Prepare and evaluate the frozen 200-row candidate main-pipeline run.

The gold file is never passed to the inference process. ``preflight`` writes a
strict input-only JSONL, computes routing and cost estimates, and records the
frozen asset hashes. ``evaluate`` joins predictions back by test ID and reports
position, skill entity, mappable skill-ID, responsibility recall, and scenario
metrics without changing any dictionary or threshold.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from collections import Counter, defaultdict
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any, Iterable, Mapping


ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.common.deepseek_client import DeepSeekConfig, DeepSeekJsonClient  # noqa: E402
from src.pipeline.jd_structured_main import (  # noqa: E402
    DEFAULT_CONFIG,
    MainPipeline,
    read_json,
    select_flash_task_ids,
)
from src.preprocessing.open_skill_recall import (  # noqa: E402
    OPEN_SKILL_EXTRACTION_PROMPT,
    build_extraction_task,
)


DEFAULT_GOLD = (
    ROOT
    / "outputs"
    / "019fc022-272b-7ab1-8343-93a3a0265e58"
    / "latest_gold_200_v20260802_freeze2"
    / "ChallengeCup_latest_gold_200_v20260802_freeze2.jsonl"
)


def load_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open("r", encoding="utf-8-sig") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def write_jsonl(path: Path, rows: Iterable[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def input_only(row: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "测试ID": row["测试ID"],
        "年份": row["年份"],
        "公司名称": row.get("企业名称", ""),
        "招聘岗位": row.get("原始岗位名称", ""),
        "职位描述": row.get("JD全文", ""),
    }


def parse_json_list(value: Any) -> list[dict[str, Any]]:
    try:
        parsed = json.loads(str(value or "[]"))
    except json.JSONDecodeError:
        return []
    return [dict(item) for item in parsed if isinstance(item, dict)] if isinstance(parsed, list) else []


def surface_key(value: Any) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return re.sub(r"[\s_·—–-]+", "", text)


def dictionary_surface_key(value: Any) -> str:
    """Use the V3.2 dictionary normalizer for standard-ID evaluation."""
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return "".join(
        char
        for char in text
        if char in "+#./-" or unicodedata.category(char).startswith(("L", "N"))
    )


def metric(tp: int, fp: int, fn: int) -> dict[str, Any]:
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": round(precision, 6),
        "recall": round(recall, 6),
        "f1": round(f1, 6),
    }


def preflight(args: argparse.Namespace) -> None:
    gold_path = Path(args.gold).resolve()
    config_path = Path(args.config).resolve()
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    gold_rows = load_jsonl(gold_path)
    if len(gold_rows) != 200 or len({row.get("测试ID") for row in gold_rows}) != 200:
        raise ValueError("冻结评测集必须恰好包含200个唯一测试ID")
    inference_rows = [input_only(row) for row in gold_rows]
    input_path = output_dir / "inference_input_200.jsonl"
    write_jsonl(input_path, inference_rows)

    pipeline = MainPipeline(config_path)
    transformed = [pipeline.transform(row, index) for index, row in enumerate(inference_rows, 1)]
    candidates = [
        {
            "task_id": row["jd_id"],
            "raw_job_title": row["raw_job_title"],
            "jd_text": row["jd_text"],
            "keyword_matches": row["normalized_skills"],
            **row["skill_extraction_route"],
            "flash_high_risk": bool(row["skill_extraction_route"]["run_flash"]),
            "flash_exploration_eligible": bool(row["skill_extraction_route"]["run_embedding"]),
            "exploration_stratum": row["standard_job_name"],
        }
        for row in transformed
    ]
    selection = select_flash_task_ids(
        candidates,
        total_rows=len(candidates),
        global_max_rate=float(pipeline.config["skill"]["flash_global_max_rate"]),
        high_risk_max_rate=float(pipeline.config["skill"]["flash_high_risk_max_rate"]),
    )
    selected_ids = set(selection["selected_task_ids"])
    selected = [row for row in candidates if row["task_id"] in selected_ids]
    flash_config_path = ROOT / "config" / "llm.deepseek.json"
    pro_config_path = ROOT / "config" / "llm.deepseek.pro.json"
    flash_config = DeepSeekConfig.load(flash_config_path)
    pro_config = DeepSeekConfig.load(pro_config_path)
    flash_client = DeepSeekJsonClient(flash_config)
    open_tasks = [
        build_extraction_task(
            task_id=str(row["task_id"]),
            raw_title=str(row["raw_job_title"]),
            jd_text=str(row["jd_text"]),
        )
        for row in selected
    ]
    flash_estimate = sum(
        flash_client.estimate_request_cost_cny(
            OPEN_SKILL_EXTRACTION_PROMPT, task, flash_config.max_tokens
        )
        for task in open_tasks
    )
    report = {
        "status": "preflight_only_no_api_called",
        "gold_path": str(gold_path),
        "gold_sha256": sha256(gold_path),
        "input_only_path": str(input_path),
        "input_only_sha256": sha256(input_path),
        "row_count": len(inference_rows),
        "gold_fields_removed_before_inference": True,
        "pipeline_config": str(config_path),
        "asset_sha256": pipeline.asset_hashes(),
        "local_counts": {
            "published_skills": sum(len(row["normalized_skills"]) for row in transformed),
            "review_only_skill_candidates": sum(len(row["skill_candidate_only_matches"]) for row in transformed),
            "position_pending": sum(bool(row["job_is_pending"]) for row in transformed),
        },
        "routing": selection,
        "flash_model": flash_config.model,
        "pro_model": pro_config.model,
        "flash_task_count": len(open_tasks),
        "flash_output_token_limit": flash_config.max_tokens,
        "flash_estimated_cost_cny": round(flash_estimate, 6),
        "pro_jd_hard_limit": int(len(inference_rows) * float(pipeline.config["skill"]["pro_global_max_rate"])),
        "total_hard_budget_cny": float(args.budget_cny),
        "api_key_available": bool(flash_config.api_key() and pro_config.api_key()),
    }
    (output_dir / "preflight.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


def skill_alias_map(skill_dir: Path) -> tuple[dict[str, set[str]], dict[str, str], dict[str, str]]:
    standards: dict[str, str] = {}
    lookup: dict[str, set[str]] = defaultdict(set)
    redirects: dict[str, str] = {}
    with (skill_dir / "standard_skills.csv").open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            standard_id = str(row["standard_id"])
            standards[standard_id] = str(row["standard_name"])
            lookup[dictionary_surface_key(row["standard_name"])].add(standard_id)
    with (skill_dir / "skill_aliases.csv").open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            if row.get("status") == "active" and row.get("standard_id") in standards:
                lookup[dictionary_surface_key(row["alias_name"])].add(str(row["standard_id"]))
    mappings_path = skill_dir / "skill_mappings.csv"
    if mappings_path.exists():
        with mappings_path.open("r", encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                if row.get("standard_id") in standards:
                    lookup[dictionary_surface_key(row.get("raw_skill_name"))].add(str(row["standard_id"]))
    redirects_path = skill_dir / "standard_redirects.csv"
    if redirects_path.exists():
        with redirects_path.open("r", encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                if row.get("status", "active") == "active":
                    redirects[str(row.get("old_standard_id"))] = str(row.get("new_standard_id"))
    def resolve(value: str) -> str:
        seen: set[str] = set()
        while value in redirects and value not in seen:
            seen.add(value)
            value = redirects[value]
        return value
    lookup = {key: {resolve(value) for value in values} for key, values in lookup.items() if key}
    return lookup, standards, redirects


def enhanced_skill_normalization_metrics(
    gold_by_id: Mapping[str, Mapping[str, Any]],
    prediction_by_id: Mapping[str, Mapping[str, Any]],
    skill_dir: Path,
    cache_dir: Path,
) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    """Apply the audited V3.2 normalizer symmetrically after prediction."""
    from src.pipeline.restored_skill_v33 import tiered_skill_extraction_eval as tiered

    tiered.DICT = skill_dir
    tiered.CACHE = cache_dir
    cache_dir.mkdir(parents=True, exist_ok=True)
    gold_rows = {
        test_id: [dict(item) for item in parse_json_list(row.get("最新金标_技能实体V6_JSON"))]
        for test_id, row in gold_by_id.items()
    }
    pred_rows: dict[str, list[dict[str, Any]]] = {}
    for test_id, row in prediction_by_id.items():
        items = [
            {
                "raw_span": item.get("raw_skill", ""),
                "label_type": item.get("label_type", ""),
                "confidence": item.get("confidence", 0),
            }
            for item in row.get("normalized_skills") or []
        ]
        items.extend(
            {
                "raw_span": item.get("raw_span", ""),
                "label_type": item.get("label_type", ""),
                "confidence": item.get("confidence", 0),
            }
            for item in row.get("skill_open_entities") or []
        )
        pred_rows[test_id] = items
    gold_rows, pred_rows = tiered.attach_standard_mappings(gold_rows, pred_rows)
    standard = tiered.standard_metric(gold_rows, pred_rows, 0.85)
    canonical = tiered.canonical_end_to_end_metric(gold_rows, pred_rows, 0.85)
    provenance = {
        "policy": "symmetric_post_inference_v3_2_normalization",
        "gold_used_during_inference": False,
        "stages": [
            "explicit_canonical_id_if_present",
            "standard_alias_historical_mapping",
            "standard_redirect",
            "expression_decomposition",
            "bge_fallback_0.90_or_0.82_with_margin_0.02",
        ],
        "gold_mapping_methods": dict(Counter(
            mapping.get("method", "")
            for rows in gold_rows.values()
            for item in rows
            for mapping in item.get("_standard_mappings", [])
        )),
        "prediction_mapping_methods": dict(Counter(
            mapping.get("method", "")
            for rows in pred_rows.values()
            for item in rows
            if float(item.get("confidence") or 0) >= 0.85
            for mapping in item.get("_standard_mappings", [])
        )),
    }
    return standard, canonical, provenance


def evaluate(args: argparse.Namespace) -> None:
    gold_path = Path(args.gold).resolve()
    predictions_path = Path(args.predictions).resolve()
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    gold_rows = load_jsonl(gold_path)
    prediction_rows = load_jsonl(predictions_path)
    gold_by_id = {str(row["测试ID"]): row for row in gold_rows}
    prediction_by_id = {str(row["jd_id"]): row for row in prediction_rows}
    if set(gold_by_id) != set(prediction_by_id):
        raise ValueError("预测结果与冻结200条的测试ID集合不一致")

    config = read_json(Path(args.config).resolve())
    skill_dir = ROOT / config["skill"]["dictionary_dir"]
    aliases, standards, redirects = skill_alias_map(skill_dir)
    def resolve_skill_id(value: str) -> str:
        seen: set[str] = set()
        while value in redirects and value not in seen:
            seen.add(value)
            value = redirects[value]
        return value
    position_primary = position_with_alt = position_pending = 0
    skill_entity_tp = skill_entity_fp = skill_entity_fn = 0
    skill_id_tp = skill_id_fp = skill_id_fn = 0
    skill_gold_entities = skill_gold_mappable = skill_gold_unmappable = 0
    scenario_tp = scenario_fp = scenario_fn = 0
    responsibility_gold = responsibility_hit = 0
    per_row: list[dict[str, Any]] = []

    for test_id in sorted(gold_by_id):
        gold = gold_by_id[test_id]
        pred = prediction_by_id[test_id]
        gold_position = str(gold.get("最新金标_标准岗位ID_V3") or "")
        alternate_position = str(gold.get("岗位V3_第二合理岗位ID") or "")
        pred_position = str(pred.get("standard_job_id") or "")
        primary_ok = bool(gold_position and pred_position == gold_position)
        alt_ok = bool(primary_ok or (alternate_position and pred_position == alternate_position))
        position_primary += int(primary_ok)
        position_with_alt += int(alt_ok)
        position_pending += int(bool(pred.get("job_is_pending")))

        gold_skill_items = parse_json_list(gold.get("最新金标_技能实体V6_JSON"))
        gold_entities = {surface_key(item.get("raw_span")) for item in gold_skill_items if surface_key(item.get("raw_span"))}
        pred_entities = {
            surface_key(item.get("raw_skill"))
            for item in pred.get("normalized_skills") or []
            if surface_key(item.get("raw_skill"))
        }
        pred_entities.update(
            surface_key(item.get("raw_span"))
            for item in pred.get("skill_open_entities") or []
            if surface_key(item.get("raw_span"))
        )
        entity_tp = len(gold_entities & pred_entities)
        skill_entity_tp += entity_tp
        skill_entity_fp += len(pred_entities - gold_entities)
        skill_entity_fn += len(gold_entities - pred_entities)

        gold_dictionary_keys = {
            dictionary_surface_key(item.get("raw_span"))
            for item in gold_skill_items
            if dictionary_surface_key(item.get("raw_span"))
        }
        gold_ids = {value for key in gold_dictionary_keys for value in aliases.get(key, set())}
        pred_ids = {
            resolve_skill_id(str(value))
            for value in pred.get("unique_skill_ids") or []
            if resolve_skill_id(str(value)) in standards
        }
        id_tp = len(gold_ids & pred_ids)
        skill_id_tp += id_tp
        skill_id_fp += len(pred_ids - gold_ids)
        skill_id_fn += len(gold_ids - pred_ids)
        skill_gold_entities += len(gold_entities)
        skill_gold_mappable += len([key for key in gold_dictionary_keys if key in aliases])
        skill_gold_unmappable += len([key for key in gold_dictionary_keys if key not in aliases])

        gold_scenarios = {
            str(item.get("scenario_id"))
            for item in parse_json_list(gold.get("最新金标_场景标准V2_JSON"))
            if item.get("scenario_id")
        }
        pred_scenarios = {str(value) for value in pred.get("unique_scenario_ids") or [] if value}
        scenario_tp += len(gold_scenarios & pred_scenarios)
        scenario_fp += len(pred_scenarios - gold_scenarios)
        scenario_fn += len(gold_scenarios - pred_scenarios)

        gold_responsibilities = {
            str(item.get("id"))
            for item in parse_json_list(gold.get("职责_标准映射建议JSON"))
            if item.get("id")
        }
        pred_responsibilities = {str(value) for value in pred.get("unique_responsibility_ids") or [] if value}
        responsibility_gold += len(gold_responsibilities)
        responsibility_hit += len(gold_responsibilities & pred_responsibilities)
        per_row.append({
            "test_id": test_id,
            "position_primary_ok": primary_ok,
            "position_primary_or_secondary_ok": alt_ok,
            "position_gold_id": gold_position,
            "position_pred_id": pred_position,
            "skill_entity_gold_count": len(gold_entities),
            "skill_entity_pred_count": len(pred_entities),
            "skill_entity_tp": entity_tp,
            "skill_id_gold_count": len(gold_ids),
            "skill_id_pred_count": len(pred_ids),
            "skill_id_tp": id_tp,
            "skill_gold_unmappable": sorted(key for key in gold_entities if key not in aliases),
        })

    enhanced_standard, canonical_end_to_end, normalization_provenance = (
        enhanced_skill_normalization_metrics(
            gold_by_id,
            prediction_by_id,
            skill_dir,
            output_dir / "normalization_cache",
        )
    )

    summary = {
        "group": args.group,
        "dataset": "latest_gold_200_v20260802_freeze_2",
        "dataset_partition": "frozen_regression_acceptance_not_unseen_blind",
        "row_count": len(gold_rows),
        "gold_sha256": sha256(gold_path),
        "predictions_sha256": sha256(predictions_path),
        "position": {
            "primary_exact_accuracy": round(position_primary / len(gold_rows), 6),
            "primary_or_reviewed_secondary_accuracy": round(position_with_alt / len(gold_rows), 6),
            "primary_correct": position_primary,
            "primary_or_secondary_correct": position_with_alt,
            "pending_rows": position_pending,
        },
        "skill_exact_entity_surface": metric(skill_entity_tp, skill_entity_fp, skill_entity_fn),
        "skill_standard_id_on_mappable_gold": {
            **metric(skill_id_tp, skill_id_fp, skill_id_fn),
            "gold_entity_occurrences": skill_gold_entities,
            "mappable_gold_occurrences": skill_gold_mappable,
            "unmappable_gold_occurrences": skill_gold_unmappable,
            "gold_mapping_coverage": round(skill_gold_mappable / skill_gold_entities, 6) if skill_gold_entities else 0.0,
            "policy": "simple_dictionary_lookup_legacy_compatibility",
        },
        "skill_standard_id_enhanced_symmetric": enhanced_standard,
        "skill_canonical_end_to_end": canonical_end_to_end,
        "skill_normalization_provenance": normalization_provenance,
        "scenario_standard_id": metric(scenario_tp, scenario_fp, scenario_fn),
        "responsibility_gold_mapping_recall_only": {
            "gold_occurrences": responsibility_gold,
            "matched_occurrences": responsibility_hit,
            "recall": round(responsibility_hit / responsibility_gold, 6) if responsibility_gold else 0.0,
            "warning": "职责金标仅有已标准映射建议，不是穷尽标注，因此不报告Precision/F1。",
        },
    }
    (output_dir / f"metrics_{args.group}.json").write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    write_jsonl(output_dir / f"per_row_{args.group}.jsonl", per_row)
    print(json.dumps(summary, ensure_ascii=False, indent=2))


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    subparsers = parser.add_subparsers(dest="command", required=True)
    pre = subparsers.add_parser("preflight")
    pre.add_argument("--gold", default=str(DEFAULT_GOLD))
    pre.add_argument("--config", default=str(DEFAULT_CONFIG))
    pre.add_argument("--output-dir", required=True)
    pre.add_argument("--budget-cny", type=float, default=20.0)
    ev = subparsers.add_parser("evaluate")
    ev.add_argument("--gold", default=str(DEFAULT_GOLD))
    ev.add_argument("--config", default=str(DEFAULT_CONFIG))
    ev.add_argument("--predictions", required=True)
    ev.add_argument("--output-dir", required=True)
    ev.add_argument("--group", required=True, choices=["no_api", "with_api"])
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.command == "preflight":
        preflight(args)
    else:
        evaluate(args)


if __name__ == "__main__":
    main()
