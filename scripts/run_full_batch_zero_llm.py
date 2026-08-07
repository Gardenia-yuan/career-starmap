#!/usr/bin/env python3
"""Run the complete 2022-2026 batch pipeline without any external API."""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from pathlib import Path
import subprocess
import sys
from typing import Any, Iterable


ROOT = Path(__file__).resolve().parents[1]
PYTHON = ROOT / ".venv" / "Scripts" / "python.exe"
PIPELINE = ROOT / "src" / "pipeline" / "jd_structured_main.py"
CONFIG = ROOT / "config" / "main_pipeline_candidate_v2.json"
POSITION_DICTIONARY = (
    ROOT
    / "data"
    / "dictionaries"
    / "versions"
    / "main_pipeline_candidate_v2"
    / "position"
    / "position_dictionary_v1_6_boundary_gold_aligned.json"
)
NEW_JOB_REVIEW_CONFIG = ROOT / "config" / "new_job_internal_reviews_v1.json"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json_atomic(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def raw_files(raw_dir: Path, years: Iterable[int]) -> list[Path]:
    files = [raw_dir / f"人工智能招聘大数据{year}.csv" for year in years]
    missing = [str(path) for path in files if not path.exists()]
    if missing:
        raise FileNotFoundError("缺少全量年份文件：" + "；".join(missing))
    return files


def prepare_input(files: list[Path], output_dir: Path) -> dict[str, Any]:
    prepared_dir = output_dir / "prepared_input"
    output_path = prepared_dir / "main_pipeline_input_2022_2026.jsonl"
    manifest_path = prepared_dir / "acquisition_manifest.json"
    source_hashes = {str(path.relative_to(ROOT)).replace("\\", "/"): sha256(path) for path in files}
    if manifest_path.exists() and output_path.exists():
        previous = read_json(manifest_path)
        if previous.get("status") == "complete" and previous.get("source_sha256") == source_hashes:
            return previous

    prepared_dir.mkdir(parents=True, exist_ok=True)
    temporary = output_path.with_suffix(".jsonl.tmp")
    seen: set[bytes] = set()
    total_rows = valid_rows = duplicate_rows = output_rows = 0
    per_year: dict[str, dict[str, int]] = {}
    with temporary.open("w", encoding="utf-8", newline="\n") as target:
        for source_path in files:
            year = int(source_path.stem[-4:])
            counts = {"source_rows": 0, "valid_rows": 0, "exact_duplicates_removed": 0, "output_rows": 0}
            with source_path.open("r", encoding="utf-8-sig", newline="") as source:
                for source_index, raw in enumerate(csv.DictReader(source), start=1):
                    total_rows += 1
                    counts["source_rows"] += 1
                    title = str(raw.get("招聘岗位") or "").strip()
                    description = str(raw.get("职位描述") or "").strip()
                    if not title or len(description) < 20:
                        continue
                    valid_rows += 1
                    counts["valid_rows"] += 1
                    key = hashlib.blake2b(
                        f"{year}\x1f{title}\x1f{description}".encode("utf-8"), digest_size=16
                    ).digest()
                    if key in seen:
                        duplicate_rows += 1
                        counts["exact_duplicates_removed"] += 1
                        continue
                    seen.add(key)
                    content_hash = hashlib.sha256(
                        f"{year}\x1f{title}\x1f{description}".encode("utf-8")
                    ).hexdigest()
                    company = str(raw.get("企业名称") or "").strip()
                    row = {
                        "jd_id": f"FULL_{year}_{content_hash[:16].upper()}",
                        "year": year,
                        "company": company,
                        "company_name": company,
                        "raw_job_title": title,
                        "title": title,
                        "jd_text": description,
                        "description": description,
                        "city": str(raw.get("工作城市") or "").strip(),
                        "work_city": str(raw.get("工作城市") or "").strip(),
                        "region": str(raw.get("工作区域") or "").strip(),
                        "salary_min": raw.get("最低月薪"),
                        "salary_max": raw.get("最高月薪"),
                        "education_requirement": raw.get("学历要求"),
                        "experience_requirement": raw.get("要求经验"),
                        "publish_time": raw.get("招聘发布日期"),
                        "content_hash": content_hash,
                        "identity_hash": hashlib.sha256(
                            f"{year}\x1f{company}\x1f{title}\x1f{source_index}".encode("utf-8")
                        ).hexdigest(),
                        "source_name": source_path.stem,
                        "source_type": "offline_csv_full",
                        "source_raw_job_id": f"RAW_{year}_{source_index}",
                        "source_version_id": f"FULL_{year}_{content_hash[:16].upper()}",
                        "source_version_number": 1,
                        "source_count": 1,
                        "source_provenance": [{
                            "source_name": source_path.stem,
                            "source_type": "offline_csv_full",
                            "source_job_id": f"{year}-{source_index}",
                            "raw_payload_uri": str(source_path),
                        }],
                        "collection_quality": {
                            "fetch_status": "success",
                            "semantic_trust_scored": False,
                            "external_request_made": False,
                        },
                    }
                    target.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
                    output_rows += 1
                    counts["output_rows"] += 1
            per_year[str(year)] = counts
    temporary.replace(output_path)
    report = {
        "status": "complete",
        "contract": "offline_cross_year_csv_to_main_pipeline_v1",
        "external_requests_made": False,
        "semantic_cleaning_performed": False,
        "deduplication": "exact_within_year_by_title_and_description",
        "source_sha256": source_hashes,
        "source_rows": total_rows,
        "valid_rows": valid_rows,
        "exact_duplicates_removed": duplicate_rows,
        "output_rows": output_rows,
        "per_year": per_year,
        "output": str(output_path),
        "output_sha256": sha256(output_path),
    }
    write_json_atomic(manifest_path, report)
    return report


def run(command: list[str]) -> None:
    subprocess.run(command, cwd=ROOT, check=True)


def build_slim(structured: Path, destination: Path, expected_rows: int) -> dict[str, Any]:
    temporary = destination.with_suffix(".jsonl.tmp")
    count = 0
    with structured.open("r", encoding="utf-8") as source, temporary.open("w", encoding="utf-8", newline="\n") as target:
        for line in source:
            if not line.strip():
                continue
            row = json.loads(line)
            slim = {
                key: row.get(key)
                for key in (
                    "jd_id", "year", "company", "company_name", "city", "work_city", "region",
                    "raw_job_title", "standard_job_id", "standard_job_name", "job_is_pending",
                    "normalized_skills", "unique_skill_ids", "normalized_responsibilities",
                    "unique_responsibility_ids", "normalized_scenarios", "unique_scenario_ids",
                    "source_name", "source_url", "source_version_id", "source_provenance",
                )
            }
            target.write(json.dumps(slim, ensure_ascii=False, separators=(",", ":")) + "\n")
            count += 1
    if count != expected_rows:
        temporary.unlink(missing_ok=True)
        raise ValueError(f"轻量下游文件行数{count}与预期{expected_rows}不一致")
    temporary.replace(destination)
    return {"rows": count, "path": str(destination), "sha256": sha256(destination)}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="2022-2026全量零LLM端到端编排")
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--raw-dir", default=str(ROOT / "data" / "raw"))
    parser.add_argument("--years", nargs="+", type=int, default=[2022, 2023, 2024, 2025, 2026])
    parser.add_argument("--prepare-only", action="store_true")
    parser.add_argument("--resume", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = output_dir / "full_run_manifest.json"
    manifest = read_json(manifest_path) if manifest_path.exists() else {
        "status": "in_progress",
        "profile": "batch-local-full-2022-2026",
        "external_api_called": False,
        "responsibility_enabled": False,
        "stages": {},
    }
    files = raw_files(Path(args.raw_dir).resolve(), args.years)
    acquisition = prepare_input(files, output_dir)
    manifest["stages"]["acquisition"] = acquisition
    write_json_atomic(manifest_path, manifest)
    if args.prepare_only:
        print(json.dumps(acquisition, ensure_ascii=False, indent=2))
        return

    expected_rows = int(acquisition["output_rows"])
    structured = output_dir / "structured_jds.jsonl"
    checkpoint = output_dir / "batch_checkpoint.json"
    extraction_complete = checkpoint.exists() and read_json(checkpoint).get("status") == "complete"
    if not extraction_complete:
        command = [
            str(PYTHON), str(PIPELINE), "--input", acquisition["output"],
            "--output-dir", str(output_dir), "--config", str(CONFIG),
            "--max-records", str(expected_rows), "--allow-large-run", "--force-streaming",
        ]
        if (args.resume or checkpoint.exists()) and structured.exists():
            command.append("--resume")
        run(command)
    extraction_report = read_json(output_dir / "run_manifest.json")
    if extraction_report.get("api_called") or int(extraction_report.get("rows_processed") or 0) != expected_rows:
        raise ValueError("全量抽取审计失败：API调用或输出行数不符")
    manifest["stages"]["extraction"] = {
        "status": "complete", "rows": expected_rows, "api_called": False,
        "structured": str(structured), "checkpoint": str(checkpoint),
    }
    write_json_atomic(manifest_path, manifest)

    slim_path = output_dir / "structured_jds_downstream_slim.jsonl"
    slim_report = build_slim(structured, slim_path, expected_rows)
    manifest["stages"]["downstream_slim"] = {"status": "complete", **slim_report}
    write_json_atomic(manifest_path, manifest)

    downstream = [
        ("skill_trends", [str(PYTHON), str(ROOT / "src" / "analytics" / "skill_trend_metrics.py"), "--normalized-file", str(slim_path), "--out-dir", str(output_dir / "skill_trends")]),
        ("job_heat", [str(PYTHON), str(ROOT / "src" / "analytics" / "job_heat_metrics.py"), "--input", str(slim_path), "--output-dir", str(output_dir / "job_heat"), "--partial-years", "2026"]),
        ("new_job_discovery", [str(PYTHON), str(ROOT / "src" / "discovery" / "new_job_discovery.py"), "--input", str(slim_path), "--output-dir", str(output_dir / "new_job_discovery"), "--target-year", "2026", "--position-dictionary", str(POSITION_DICTIONARY)]),
        ("new_job_governance", [str(PYTHON), str(ROOT / "src" / "discovery" / "job_governance_main.py"), "--structured-input", str(slim_path), "--discovery-dir", str(output_dir / "new_job_discovery"), "--output-dir", str(output_dir / "new_job_governance"), "--position-dictionary", str(POSITION_DICTIONARY), "--target-year", "2026"]),
        ("new_job_internal_review", [str(PYTHON), str(ROOT / "src" / "discovery" / "finalize_internal_role_reviews.py"), "--discovery-dir", str(output_dir / "new_job_discovery"), "--output-dir", str(output_dir / "new_job_internal_review"), "--review-config", str(NEW_JOB_REVIEW_CONFIG), "--position-dictionary", str(POSITION_DICTIONARY)]),
        ("job_ability_evolution", [str(PYTHON), str(ROOT / "src" / "analytics" / "job_ability_evolution.py"), "--input", str(slim_path), "--output-dir", str(output_dir / "job_ability_evolution"), "--target-year", "2026", "--partial-years", "2026"]),
        ("job_ability_evolution_complete_year", [str(PYTHON), str(ROOT / "src" / "analytics" / "job_ability_evolution.py"), "--input", str(slim_path), "--output-dir", str(output_dir / "job_ability_evolution_2025_complete"), "--target-year", "2025"]),
    ]
    for name, command in downstream:
        if (manifest.get("stages", {}).get(name) or {}).get("status") == "complete":
            continue
        run(command)
        manifest["stages"][name] = {"status": "complete"}
        write_json_atomic(manifest_path, manifest)

    manifest["status"] = "complete"
    manifest["rows_processed"] = expected_rows
    manifest["external_api_called"] = False
    write_json_atomic(manifest_path, manifest)
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
