#!/usr/bin/env python3
"""Run the opt-in English JD translation and structured parsing smoke path."""

from __future__ import annotations

import argparse
import copy
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from typing import Any, Iterable, Iterator, Mapping


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.common.deepseek_client import DeepSeekConfig, DeepSeekJsonClient, run_cached_tasks  # noqa: E402
from src.preprocessing.multilingual_jd import (  # noqa: E402
    route_with_policy,
    source_segments,
    validate_translation_result,
)


DEFAULT_CONFIG = ROOT / "config" / "english_jd_compat_v1.json"
SYSTEM_PROMPT = """你是招聘JD中英翻译器。任务提供英文岗位标题和带稳定segment_id的英文原文段落。
请忠实翻译为中文，不增加、删除或推断职责和要求。Python、PyTorch、RNA、SAR、LLM、API、产品名、
代码标识符等技术专名应保留英文，必要时可在中文后保留英文括号。只能返回JSON对象：
{"translated_title_zh":"", "translations":[{"segment_id":"SEG_001","translated_zh":""}],
"protected_terms":[""]}。必须为每个输入segment_id返回且只返回一条翻译；不得返回source_text。"""


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"JSON object required: {path}")
    return value


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_jsonl(path: Path, rows: Iterable[Mapping[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(dict(row), ensure_ascii=False, separators=(",", ":")) + "\n")


def iter_rows(path: Path) -> Iterator[dict[str, Any]]:
    if path.suffix.casefold() == ".jsonl":
        with path.open("r", encoding="utf-8-sig") as handle:
            for line in handle:
                if not line.strip():
                    continue
                raw = json.loads(line)
                candidate = raw.get("candidate") if isinstance(raw.get("candidate"), dict) else raw
                persisted = raw.get("persisted") if isinstance(raw.get("persisted"), dict) else {}
                title = str(candidate.get("title_raw") or candidate.get("raw_job_title") or candidate.get("title") or "").strip()
                description = str(candidate.get("full_text") or candidate.get("jd_text") or candidate.get("description") or "").strip()
                if not title or not description:
                    continue
                content_hash = str(candidate.get("content_hash") or "").strip() or hashlib.sha256(description.encode()).hexdigest()
                yield {
                    "jd_id": str(persisted.get("version_id") or candidate.get("jd_id") or f"EN_{content_hash[:16].upper()}"),
                    "raw_job_title": title,
                    "jd_text": description,
                    "company": str(candidate.get("company_raw") or candidate.get("company") or ""),
                    "year": int(candidate.get("year") or 0),
                    "content_hash": content_hash,
                    "source_name": str(candidate.get("source_name") or ""),
                    "source_type": str(candidate.get("source_type") or ""),
                    "source_url": str(candidate.get("source_url") or ""),
                }
        return
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    values = value if isinstance(value, list) else [value]
    for raw in values:
        if isinstance(raw, dict):
            yield raw


def read_jsonl_objects(path: Path) -> list[dict[str, Any]]:
    """Read pipeline output rows without applying input-envelope normalization."""
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8-sig") as handle:
        for line in handle:
            if not line.strip():
                continue
            value = json.loads(line)
            if isinstance(value, dict):
                rows.append(value)
    return rows


def absolute_runtime_config(asset_root: Path, destination: Path) -> Path:
    config = copy.deepcopy(read_json(asset_root / "config" / "main_pipeline_candidate_v2.json"))
    config["position"]["dictionary"] = str((asset_root / config["position"]["dictionary"]).resolve())
    config["position"]["flash_config"] = str((asset_root / config["position"]["flash_config"]).resolve())
    config["skill"]["dictionary_dir"] = str((asset_root / config["skill"]["dictionary_dir"]).resolve())
    config["responsibility"]["dictionary"] = str((asset_root / config["responsibility"]["dictionary"]).resolve())
    config["scenario"]["dictionary"] = str((asset_root / config["scenario"]["dictionary"]).resolve())
    config["batch_local_semantic"]["enabled"] = False
    write_json(destination, config)
    return destination


def main() -> None:
    parser = argparse.ArgumentParser(description="English JD compatibility smoke")
    parser.add_argument("--input", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--config", default=str(DEFAULT_CONFIG))
    parser.add_argument("--execute-translation", action="store_true")
    parser.add_argument("--run-structure", action="store_true")
    parser.add_argument("--asset-root", help="Local full runtime root containing private dictionaries")
    args = parser.parse_args()

    output = Path(args.output_dir).resolve()
    output.mkdir(parents=True, exist_ok=True)
    config = read_json(Path(args.config).resolve())
    routing_config = read_json(ROOT / config["selected_routing_policy"])
    policy = routing_config["policy"]
    translation_cfg = config["translation"]
    source_rows = list(iter_rows(Path(args.input).resolve()))[: int(translation_cfg["max_records"])]
    routed: list[dict[str, Any]] = []
    tasks: list[dict[str, Any]] = []
    task_segments: dict[str, list[dict[str, str]]] = {}
    for row in source_rows:
        decision = route_with_policy(policy, row.get("raw_job_title"), row.get("jd_text"))
        current = dict(row)
        current["source_language"] = decision.language
        current["language_routing"] = decision.as_dict()
        routed.append(current)
        if not decision.needs_translation:
            continue
        segments, truncated = source_segments(
            row.get("jd_text"),
            max_source_chars=int(translation_cfg["max_source_chars"]),
            max_segments=int(translation_cfg["max_segments"]),
        )
        current["translation_truncated"] = truncated
        task_id = str(row["jd_id"])
        task_segments[task_id] = segments
        tasks.append({
            "task_id": task_id,
            "raw_job_title": row.get("raw_job_title"),
            "segments": segments,
        })

    llm_config = DeepSeekConfig.load(ROOT / translation_cfg["llm_config"])
    translation_run = run_cached_tasks(
        DeepSeekJsonClient(llm_config),
        SYSTEM_PROMPT,
        tasks,
        output / "translation_cache.jsonl",
        execute=bool(args.execute_translation),
        max_tasks=int(translation_cfg["max_calls"]),
        budget_cny=float(translation_cfg["budget_cny"]),
        expected_output_tokens=int(translation_cfg["expected_output_tokens"]),
        concurrency=int(translation_cfg["concurrency"]),
    )
    by_id = {str(item.get("task_id") or ""): item for item in translation_run["results"]}
    prepared: list[dict[str, Any]] = []
    valid_translations = 0
    for row in routed:
        current = dict(row)
        result_row = by_id.get(str(row["jd_id"]))
        if not row["language_routing"]["needs_translation"]:
            current["translation_status"] = "not_needed"
        elif not result_row or result_row.get("error") or result_row.get("dry_run"):
            current["translation_status"] = "preflight" if result_row and result_row.get("dry_run") else "failed"
        else:
            validated = validate_translation_result(result_row["result"], task_segments[str(row["jd_id"])])
            current["analysis_title_zh"] = validated["translated_title_zh"]
            current["analysis_jd_text_zh"] = validated["translated_jd_text_zh"]
            current["translation_segments"] = validated["segments"]
            current["translation_protected_terms"] = validated["protected_terms"]
            current["translation_status"] = "validated_cache_or_api"
            valid_translations += 1
        prepared.append(current)

    prepared_path = output / "prepared_multilingual_jds.jsonl"
    write_jsonl(prepared_path, prepared)
    structure_report: dict[str, Any] = {"executed": False}
    if args.run_structure:
        if not args.asset_root:
            raise ValueError("--run-structure requires --asset-root")
        asset_root = Path(args.asset_root).resolve()
        runtime_config = absolute_runtime_config(asset_root, output / "runtime_main_pipeline_config.json")
        structure_dir = output / "structured"
        command = [
            sys.executable,
            str(ROOT / "src" / "pipeline" / "jd_structured_main.py"),
            "--input", str(prepared_path),
            "--output-dir", str(structure_dir),
            "--config", str(runtime_config),
            "--max-records", str(len(prepared)),
            "--disable-local-batch-semantic",
        ]
        subprocess.run(command, cwd=ROOT, check=True)
        structured_path = structure_dir / "structured_jds.jsonl"
        structured = read_jsonl_objects(structured_path)
        source_by_id = {str(row.get("jd_id") or ""): row for row in prepared}
        original_text_preserved = all(
            bool(source_by_id.get(str(row.get("jd_id") or "")))
            and row.get("raw_job_title") == source_by_id[str(row.get("jd_id") or "")].get("raw_job_title")
            and row.get("jd_text") == source_by_id[str(row.get("jd_id") or "")].get("jd_text")
            for row in structured
        ) and len(structured) == len(prepared)
        structure_report = {
            "executed": True,
            "structured_output": str(structured_path),
            "row_count": len(structured),
            "rows_with_standard_position": sum(
                bool(row.get("standard_job_id")) and not bool(row.get("job_is_pending"))
                for row in structured
            ),
            "normalized_skill_count": sum(len(row.get("normalized_skills") or []) for row in structured),
            "normalized_scenario_count": sum(len(row.get("normalized_scenarios") or []) for row in structured),
            "original_evidence_restored_count": sum(int(row.get("original_evidence_restored_count") or 0) for row in structured),
            "original_text_preserved": original_text_preserved,
        }

    structure_passed = (
        not args.run_structure
        or (
            structure_report.get("executed")
            and structure_report.get("row_count") == len(prepared)
            and structure_report.get("original_text_preserved") is True
        )
    )
    report = {
        "schema_version": "english_jd_compat_smoke_v1",
        "status": "passed" if valid_translations == len(tasks) and structure_passed else "preflight_or_partial",
        "routing_policy": policy,
        "input_record_count": len(source_rows),
        "translation_required_count": len(tasks),
        "valid_translation_count": valid_translations,
        "translation_run": {
            key: value for key, value in translation_run.items() if key != "results"
        },
        "structure": structure_report,
        "full_corpus_rerun": False,
        "formal_dictionary_written": False,
        "formal_graph_written": False,
        "original_input": str(Path(args.input).resolve()),
        "prepared_output": str(prepared_path),
    }
    write_json(output / "english_jd_compat_smoke_report.json", report)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
