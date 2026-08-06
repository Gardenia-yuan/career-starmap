#!/usr/bin/env python3
"""Run the restored V3.2/V3.3 skill chain on raw, gold-free JD records."""

from __future__ import annotations

import argparse
import asyncio
import csv
import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from src.pipeline.restored_skill_v33 import apply_v33_academic_background_gate as academic
from src.pipeline.restored_skill_v33 import tiered_skill_extraction_eval as tiered
from src.pipeline.restored_skill_v33 import verify_skill_predictions_v33 as verifier


DEFAULT_DICTIONARY = ROOT / "data/dictionaries/versions/main_pipeline_candidate_v1/skill"


def read_jsonl(path: Path, limit: int) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8-sig") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            rows.append({
                "test_id": str(row.get("jd_id") or row.get("测试ID") or "").strip(),
                "title": str(row.get("raw_job_title") or row.get("招聘岗位") or "").strip(),
                "description": str(row.get("jd_text") or row.get("职位描述") or "").strip(),
            })
            if limit and len(rows) >= limit:
                break
    if not rows or any(not row["test_id"] or not row["description"] for row in rows):
        raise ValueError("输入必须包含非空jd_id/测试ID与jd_text/职位描述")
    if len({row["test_id"] for row in rows}) != len(rows):
        raise ValueError("输入JD ID必须唯一")
    return rows


def write_inference_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=["测试ID", "招聘岗位", "职位描述"])
        writer.writeheader()
        for row in rows:
            writer.writerow({"测试ID": row["test_id"], "招聘岗位": row["title"], "职位描述": row["description"]})


def configure_tiered(dictionary: Path, test_csv: Path, output: Path) -> None:
    tiered.DICT = dictionary
    tiered.TEST = test_csv
    tiered.OUT = output
    tiered.CACHE = output / "cache"
    tiered.FLASH_CACHE = tiered.CACHE / "flash"
    tiered.PRO_CACHE = tiered.CACHE / "pro"
    tiered.RESCUE_CACHE = tiered.CACHE / "low_confidence_review"
    tiered.PREPARED = output / "prepared_candidates.json"
    tiered.FLASH_OUTPUT = output / "flash_predictions.json"
    tiered.PRO_OUTPUT = output / "pro_predictions.json"
    tiered.FINAL_OUTPUT = output / "tiered_predictions.json"
    tiered.RESCUE_OUTPUT = output / "low_confidence_review_predictions.json"
    tiered.RESCUED_FINAL_OUTPUT = output / "tiered_predictions_generalized_review.json"


def materialize(
    predictions_path: Path,
    dictionary: Path,
    cache_dir: Path,
    output_path: Path,
) -> dict[str, int]:
    payload = json.loads(predictions_path.read_text(encoding="utf-8"))
    pred_by_id = {item["test_id"]: [dict(skill) for skill in item.get("skills", [])] for item in payload.get("items", [])}
    tiered.DICT = dictionary
    tiered.CACHE = cache_dir
    cache_dir.mkdir(parents=True, exist_ok=True)
    _, pred_by_id = tiered.attach_standard_mappings({}, pred_by_id)
    normalized_count = open_count = 0
    with output_path.open("w", encoding="utf-8", newline="\n") as handle:
        for test_id, skills in pred_by_id.items():
            normalized: list[dict[str, Any]] = []
            open_entities: list[dict[str, Any]] = []
            for skill in skills:
                if float(skill.get("confidence") or 0) < tiered.DEFAULT_CONFIDENCE:
                    continue
                mappings = skill.get("_standard_mappings") or []
                if mappings:
                    for mapping in mappings:
                        normalized.append({
                            "skill_id": mapping["standard_id"],
                            "standard_name": mapping["standard_name"],
                            "raw_skill": skill.get("raw_span", ""),
                            "label_type": skill.get("label_type", ""),
                            "confidence": skill.get("confidence", 0),
                            "method": "restored_v3_2_v3_3_realtime",
                            "normalization_method": mapping["method"],
                            "normalization_similarity": mapping.get("similarity", 0),
                        })
                        normalized_count += 1
                else:
                    open_entities.append({
                        "raw_span": skill.get("raw_span", ""),
                        "normalized_key": skill.get("normalized_key", ""),
                        "label_type": skill.get("label_type", ""),
                        "confidence": skill.get("confidence", 0),
                        "source": skill.get("source", ""),
                        "reason": skill.get("reason", ""),
                    })
                    open_count += 1
            handle.write(json.dumps({
                "task_id": test_id,
                "normalized_skills": normalized,
                "skill_open_entities": open_entities,
                "unique_skill_ids": sorted({row["skill_id"] for row in normalized}),
            }, ensure_ascii=False, separators=(",", ":")) + "\n")
    return {"normalized_skills": normalized_count, "open_entities": open_count}


def main() -> None:
    parser = argparse.ArgumentParser(description="恢复版V3.2/V3.3实时技能抽取")
    parser.add_argument("--input", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--dictionary-dir", default=str(DEFAULT_DICTIONARY))
    parser.add_argument("--max-records", type=int, default=3)
    parser.add_argument("--budget-cny", type=float, default=1.0)
    parser.add_argument("--execute-api", action="store_true")
    args = parser.parse_args()
    if args.max_records < 1 or args.max_records > 3:
        raise ValueError("实时恢复链路当前只允许1至3条跑通测试")
    if args.budget_cny <= 0 or args.budget_cny > 3:
        raise ValueError("跑通测试预算必须在0至3元之间")

    output = Path(args.output_dir).resolve()
    output.mkdir(parents=True, exist_ok=True)
    rows = read_jsonl(Path(args.input).resolve(), args.max_records)
    test_csv = output / "inference_input.csv"
    write_inference_csv(test_csv, rows)
    tiered_output = output / "tiered"
    tiered_output.mkdir(parents=True, exist_ok=True)
    dictionary = Path(args.dictionary_dir).resolve()
    configure_tiered(dictionary, test_csv, tiered_output)
    tiered.prepare()
    prepared = json.loads(tiered.PREPARED.read_text(encoding="utf-8"))
    preflight = {
        "rows": len(rows),
        "gold_fields": [],
        "keyword_candidates": sum(len(item["keyword_candidates"]) for item in prepared["items"]),
        "vector_candidates": sum(len(item["vector_candidates"]) for item in prepared["items"]),
        "budget_cny": args.budget_cny,
        "execute_api": bool(args.execute_api),
    }
    (output / "preflight.json").write_text(json.dumps(preflight, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if not args.execute_api:
        print(json.dumps(preflight, ensure_ascii=False, indent=2))
        return

    asyncio.run(tiered.run_flash())
    asyncio.run(tiered.run_low_confidence_review())
    source_predictions = tiered.RESCUED_FINAL_OUTPUT
    verify_output = output / "entity_verifier"
    jobs, source_payload = verifier.build_jobs(test_csv, source_predictions)
    flash_report = asyncio.run(verifier.run_stage(jobs, verify_output, "flash", 3))
    verifier.finalize(jobs, source_payload, verify_output)
    gate_output = output / "academic_gate"
    gate_report = academic.run(
        test_csv,
        verify_output / "flash_accept" / "tiered_predictions.json",
        gate_output,
    )
    flash_payload = json.loads(tiered.FLASH_OUTPUT.read_text(encoding="utf-8"))
    review_payload = json.loads(tiered.RESCUE_OUTPUT.read_text(encoding="utf-8"))
    total_cost = (
        float(flash_payload.get("estimated_cost_cny") or 0)
        + float(review_payload.get("estimated_cost_cny") or 0)
        + float(flash_report.get("estimated_cost_cny") or 0)
    )
    if total_cost > args.budget_cny:
        raise RuntimeError(f"实际估算费用{total_cost:.4f}元超过预算{args.budget_cny:.4f}元")
    materialized = materialize(
        gate_output / "tiered_predictions.json",
        dictionary,
        output / "normalization_cache",
        output / "skill_predictions.jsonl",
    )
    report = {
        **preflight,
        "pipeline": "keyword+bge+flash+low_confidence_pro+flash_entity_verifier+academic_gate+normalization",
        "cost_cny": round(total_cost, 6),
        "flash_extraction_cost_cny": flash_payload.get("estimated_cost_cny", 0),
        "pro_review_cost_cny": review_payload.get("estimated_cost_cny", 0),
        "flash_verifier_cost_cny": flash_report.get("estimated_cost_cny", 0),
        "academic_gate": gate_report,
        "outputs": {"skill_predictions": str(output / "skill_predictions.jsonl")},
        **materialized,
    }
    (output / "run_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
