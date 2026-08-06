#!/usr/bin/env python3
"""Convert jd-source-hub normalization exports into stable main-pipeline JSONL."""

from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Iterable, Iterator


YEAR_RE = re.compile(r"(?<!\d)(20(?:1\d|2\d))(?!\d)")


def iter_export(path: Path) -> Iterator[dict[str, Any]]:
    if path.suffix.casefold() == ".jsonl":
        with path.open("r", encoding="utf-8-sig") as handle:
            for line in handle:
                if line.strip():
                    row = json.loads(line)
                    if isinstance(row, dict):
                        yield row
        return
    if path.suffix.casefold() == ".json":
        value = json.loads(path.read_text(encoding="utf-8-sig"))
        if isinstance(value, dict) and isinstance(value.get("items"), list):
            value = value["items"]
        elif isinstance(value, dict):
            value = [value]
        if not isinstance(value, list):
            raise ValueError("career export JSON 必须是对象、对象数组或包含 items 数组")
        for row in value:
            if isinstance(row, dict):
                yield row
        return
    raise ValueError("career export 只支持 JSON/JSONL")


def parse_time(value: Any) -> datetime | None:
    text = str(value or "").strip()
    if not text:
        return None
    try:
        return datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        return None


def record_year(publish_time: Any, fetched_at: Any) -> int:
    match = YEAR_RE.search(str(publish_time or ""))
    if match:
        return int(match.group(1))
    fetched = parse_time(fetched_at)
    return fetched.year if fetched else 0


def section_text(sections: Any) -> str:
    if not isinstance(sections, list):
        return ""
    return "\n".join(
        str(item.get("text") or "").strip()
        for item in sections if isinstance(item, dict) and str(item.get("text") or "").strip()
    )


def provenance(candidate: dict[str, Any], persisted: dict[str, Any]) -> dict[str, Any]:
    return {
        "source_name": str(candidate.get("source_name") or ""),
        "source_type": str(candidate.get("source_type") or ""),
        "source_job_id": str(candidate.get("source_job_id") or ""),
        "source_url": str(candidate.get("source_url") or ""),
        "raw_job_id": str(persisted.get("raw_job_id") or ""),
        "version_id": str(persisted.get("version_id") or ""),
        "version_number": persisted.get("version_number"),
        "adapter_version": str(candidate.get("adapter_version") or ""),
        "fetch_batch_id": str(candidate.get("fetch_batch_id") or ""),
        "fetched_at": str(candidate.get("fetched_at") or ""),
        "publish_time_raw": str(candidate.get("publish_time_raw") or ""),
        "raw_payload_uri": str(candidate.get("raw_payload_uri") or ""),
    }


def flatten_export(row: dict[str, Any], source_index: int) -> tuple[dict[str, Any] | None, str | None]:
    candidate = row.get("candidate") if isinstance(row.get("candidate"), dict) else row
    persisted = row.get("persisted") if isinstance(row.get("persisted"), dict) else {}
    fetch_status = str(candidate.get("fetch_status") or "")
    title = str(candidate.get("title_raw") or "").strip()
    description = str(candidate.get("full_text") or "").strip() or section_text(candidate.get("sections"))
    content_hash = str(candidate.get("content_hash") or "").strip()
    identity_hash = str(candidate.get("identity_hash") or "").strip()
    if fetch_status not in {"success", "partial"}:
        return None, f"fetch_status:{fetch_status or 'missing'}"
    if not title:
        return None, "missing_title"
    if len(description) < 20:
        return None, "description_too_short"
    if not content_hash or not identity_hash:
        return None, "missing_identity_or_content_hash"
    source_info = provenance(candidate, persisted)
    version_id = source_info["version_id"]
    stable_id = version_id or "ACQ_" + hashlib.sha256(
        f"{candidate.get('source_name')}\x1f{candidate.get('source_job_id')}\x1f{content_hash}".encode()
    ).hexdigest()[:16].upper()
    fetched = parse_time(candidate.get("fetched_at"))
    published = parse_time(candidate.get("publish_time_raw"))
    lag_days = None
    if fetched and published and fetched.tzinfo and published.tzinfo:
        lag_days = max(0, (fetched - published).days)
    return {
        "jd_id": stable_id,
        "id": stable_id,
        "title": title,
        "raw_job_title": title,
        "description": description,
        "jd_text": description,
        "company": str(candidate.get("company_raw") or "").strip(),
        "company_name": str(candidate.get("company_raw") or "").strip(),
        "location": str(candidate.get("location_raw") or "").strip(),
        "salary": str(candidate.get("salary_raw") or "").strip(),
        "year": record_year(candidate.get("publish_time_raw"), candidate.get("fetched_at")),
        "publish_time": str(candidate.get("publish_time_raw") or ""),
        "fetched_at": str(candidate.get("fetched_at") or ""),
        "identity_hash": identity_hash,
        "content_hash": content_hash,
        "source_name": str(candidate.get("source_name") or ""),
        "source_type": str(candidate.get("source_type") or ""),
        "source_url": str(candidate.get("source_url") or ""),
        "source_raw_job_id": source_info["raw_job_id"],
        "source_version_id": version_id,
        "source_version_number": source_info["version_number"],
        "source_provenance": [source_info],
        "source_count": 1,
        "collection_quality": {
            "fetch_status": fetch_status,
            "missing_fields": candidate.get("missing_fields") or [],
            "fetch_warnings": candidate.get("fetch_warnings") or [],
            "publish_to_fetch_lag_days": lag_days,
            "semantic_trust_scored": False,
        },
        "acquisition_source_row": source_index,
    }, None


def latest_per_raw_job(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    unversioned = []
    for row in rows:
        raw_job_id = str(row.get("source_raw_job_id") or "")
        if raw_job_id:
            grouped[raw_job_id].append(row)
        else:
            unversioned.append(row)
    selected = list(unversioned)
    for values in grouped.values():
        selected.append(max(values, key=lambda item: (
            int(item.get("source_version_number") or 0),
            str(item.get("fetched_at") or ""),
            str(item.get("source_version_id") or ""),
        )))
    return selected


def merge_exact_cross_source(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        grouped[str(row["content_hash"])].append(row)
    output = []
    for content_hash, values in grouped.items():
        values.sort(key=lambda item: (
            str(item.get("source_name") or ""), str(item.get("source_version_id") or "")
        ))
        primary = dict(values[0])
        all_provenance = [item for row in values for item in row.get("source_provenance", [])]
        primary["source_provenance"] = all_provenance
        primary["source_count"] = len({
            str(item.get("source_name") or "") for item in all_provenance
            if str(item.get("source_name") or "")
        })
        primary["cross_source_exact_duplicate_count"] = len(values)
        primary["content_hash"] = content_hash
        output.append(primary)
    return sorted(output, key=lambda item: (
        int(item.get("year") or 0), str(item.get("jd_id") or "")
    ))


def write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False) + "\n")


def adapt_file(input_path: Path, output_dir: Path, max_records: int = 3) -> dict[str, Any]:
    accepted = []
    rejected = []
    source_count = 0
    partial_count = 0
    for index, raw in enumerate(iter_export(input_path), start=1):
        if max_records and source_count >= max_records:
            break
        source_count += 1
        row, reason = flatten_export(raw, index)
        if row is None:
            rejected.append({"source_row": index, "reason": reason})
            continue
        if row["collection_quality"]["fetch_status"] == "partial":
            partial_count += 1
            rejected.append({"source_row": index, "reason": "partial_requires_review", "candidate": row})
            continue
        accepted.append(row)
    latest = latest_per_raw_job(accepted)
    merged = merge_exact_cross_source(latest)
    output_path = output_dir / "main_pipeline_input.jsonl"
    review_path = output_dir / "acquisition_review_queue.jsonl"
    write_jsonl(output_path, merged)
    write_jsonl(review_path, rejected)
    manifest = {
        "contract": "jd_source_hub_normalization_record_v1_to_main_pipeline_v1",
        "input": str(input_path.resolve()),
        "source_rows_read": source_count,
        "accepted_before_version_dedup": len(accepted),
        "latest_version_rows": len(latest),
        "output_rows": len(merged),
        "rejected_rows": len(rejected),
        "partial_rows": partial_count,
        "external_requests_made": False,
        "semantic_cleaning_performed": False,
        "exact_content_dedup_only": True,
        "latest_version_per_raw_job": True,
        "output": str(output_path),
        "review_queue": str(review_path),
    }
    manifest_path = output_dir / "acquisition_adapter_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {**manifest, "manifest": str(manifest_path)}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="将 jd-source-hub 离线导出转换为主流程输入")
    parser.add_argument("--input", required=True)
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--max-records", type=int, default=3)
    parser.add_argument("--allow-large-run", action="store_true")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if args.max_records < 0:
        raise ValueError("--max-records不能为负数")
    if (args.max_records == 0 or args.max_records > 10) and not args.allow_large_run:
        raise ValueError("超过10条或不限量适配必须显式传入--allow-large-run")
    report = adapt_file(Path(args.input), Path(args.output_dir), args.max_records)
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
