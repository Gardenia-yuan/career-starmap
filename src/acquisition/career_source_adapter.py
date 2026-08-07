#!/usr/bin/env python3
"""Convert jd-source-hub normalization exports into stable main-pipeline JSONL."""

from __future__ import annotations

import argparse
from collections import Counter, defaultdict
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
from typing import Any, Iterable, Iterator
import unicodedata


YEAR_RE = re.compile(r"(?<!\d)(20(?:1\d|2\d))(?!\d)")
NON_WORD_RE = re.compile(r"[^0-9a-z\u4e00-\u9fff]+")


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
    grouped: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        # Identical text posted by different companies is a copy-risk signal,
        # not proof that the vacancy is the same.  Exact merging therefore also
        # requires the source-independent company/title/location identity.
        grouped[(job_identity_key(row), str(row["content_hash"]))].append(row)
    output = []
    for (_identity_key, content_hash), values in grouped.items():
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


def normalized_text(value: Any) -> str:
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return NON_WORD_RE.sub("", text)


def job_identity_key(row: dict[str, Any]) -> str:
    """Source-independent identity used only for conservative cross checks."""

    parts = (
        normalized_text(row.get("company") or row.get("company_name")),
        normalized_text(row.get("raw_job_title") or row.get("title")),
        normalized_text(row.get("location")),
    )
    return hashlib.sha256("\x1f".join(parts).encode("utf-8")).hexdigest()


def content_simhash(value: Any, shingle_size: int = 4) -> int:
    """Deterministic 64-bit character-shingle SimHash for near-copy checks."""

    text = normalized_text(value)[:20000]
    if not text:
        return 0
    shingles = {
        text[index:index + shingle_size]
        for index in range(max(1, len(text) - shingle_size + 1))
    }
    vector = [0] * 64
    for shingle in shingles:
        value_hash = int.from_bytes(
            hashlib.sha256(shingle.encode("utf-8")).digest()[:8], "big"
        )
        for bit in range(64):
            vector[bit] += 1 if value_hash & (1 << bit) else -1
    result = 0
    for bit, score in enumerate(vector):
        if score >= 0:
            result |= 1 << bit
    return result


def simhash_distance(left: int, right: int) -> int:
    return (left ^ right).bit_count()


def provenance_sources(row: dict[str, Any]) -> set[str]:
    return {
        str(item.get("source_name") or "").strip()
        for item in row.get("source_provenance") or []
        if str(item.get("source_name") or "").strip()
    }


def cross_source_risk_signals(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Report copy inflation and conflicting identity fields without merging."""

    values = [dict(row) for row in rows]
    signals: list[dict[str, Any]] = []
    by_text: dict[str, list[dict[str, Any]]] = defaultdict(list)
    by_company_title: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in values:
        text_key = hashlib.sha256(
            normalized_text(row.get("jd_text") or row.get("description")).encode("utf-8")
        ).hexdigest()
        by_text[text_key].append(row)
        company_title = "\x1f".join((
            normalized_text(row.get("company") or row.get("company_name")),
            normalized_text(row.get("raw_job_title") or row.get("title")),
        ))
        if company_title != "\x1f":
            by_company_title[company_title].append(row)

    for text_key, group in by_text.items():
        sources = sorted({source for row in group for source in provenance_sources(row)})
        companies = sorted({
            normalized_text(row.get("company") or row.get("company_name"))
            for row in group
            if normalized_text(row.get("company") or row.get("company_name"))
        })
        if len(sources) > 1 and len(companies) > 1:
            signals.append({
                "signal_type": "cross_company_copy_risk",
                "normalized_text_hash": text_key,
                "source_names": sources,
                "company_count": len(companies),
                "jd_ids": sorted(str(row.get("jd_id") or "") for row in group),
                "automatic_action": "keep_separate_and_send_to_review",
            })

    for identity_key, group in by_company_title.items():
        sources = sorted({source for row in group for source in provenance_sources(row)})
        locations = sorted({
            normalized_text(row.get("location"))
            for row in group if normalized_text(row.get("location"))
        })
        if len(sources) > 1 and len(locations) > 1:
            signals.append({
                "signal_type": "cross_source_location_conflict",
                "company_title_key": hashlib.sha256(identity_key.encode("utf-8")).hexdigest(),
                "source_names": sources,
                "normalized_locations": locations,
                "jd_ids": sorted(str(row.get("jd_id") or "") for row in group),
                "automatic_action": "keep_separate_and_send_to_review",
            })
    return signals


def merge_near_cross_source_duplicates(
    rows: Iterable[dict[str, Any]], max_hamming_distance: int = 6
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Merge only strong near-copies of the same company/title across sources.

    This is intentionally conservative: different companies are never merged,
    even when their descriptions look copied.  Such rows are a plagiarism-risk
    signal, not proof that they represent one vacancy.
    """

    values = [dict(row) for row in rows]
    grouped: dict[str, list[int]] = defaultdict(list)
    fingerprints = []
    for index, row in enumerate(values):
        grouped[job_identity_key(row)].append(index)
        fingerprints.append(content_simhash(row.get("jd_text") or row.get("description")))

    parent = list(range(len(values)))

    def find(index: int) -> int:
        while parent[index] != index:
            parent[index] = parent[parent[index]]
            index = parent[index]
        return index

    def union(left: int, right: int) -> None:
        left_root, right_root = find(left), find(right)
        if left_root != right_root:
            parent[right_root] = left_root

    comparisons: list[dict[str, Any]] = []
    for identity, indexes in grouped.items():
        for offset, left in enumerate(indexes):
            for right in indexes[offset + 1:]:
                if not provenance_sources(values[left]).isdisjoint(provenance_sources(values[right])):
                    continue
                distance = simhash_distance(fingerprints[left], fingerprints[right])
                if distance > max_hamming_distance:
                    continue
                union(left, right)
                comparisons.append({
                    "identity_key": identity,
                    "left_jd_id": values[left].get("jd_id"),
                    "right_jd_id": values[right].get("jd_id"),
                    "simhash_distance": distance,
                })

    components: dict[int, list[int]] = defaultdict(list)
    for index in range(len(values)):
        components[find(index)].append(index)

    output = []
    for indexes in components.values():
        rows_in_group = [values[index] for index in indexes]
        rows_in_group.sort(key=lambda row: (
            -len(provenance_sources(row)),
            -len(str(row.get("jd_text") or row.get("description") or "")),
            str(row.get("jd_id") or ""),
        ))
        primary = dict(rows_in_group[0])
        all_provenance = []
        seen_provenance = set()
        for row in rows_in_group:
            for item in row.get("source_provenance") or []:
                key = (
                    str(item.get("source_name") or ""),
                    str(item.get("version_id") or ""),
                    str(item.get("source_url") or ""),
                )
                if key not in seen_provenance:
                    seen_provenance.add(key)
                    all_provenance.append(item)
        primary["source_provenance"] = all_provenance
        sources = provenance_sources(primary)
        primary["source_count"] = len(sources)
        primary["source_names"] = sorted(sources)
        primary["cross_source_identity_key"] = job_identity_key(primary)
        primary["content_simhash64"] = f"{content_simhash(primary.get('jd_text') or primary.get('description')):016x}"
        primary["cross_source_near_duplicate_count"] = sum(
            int(row.get("cross_source_near_duplicate_count") or 1)
            for row in rows_in_group
        )
        exact_count = max(
            int(row.get("cross_source_exact_duplicate_count") or 1)
            for row in rows_in_group
        )
        primary["cross_source_exact_duplicate_count"] = exact_count
        confirmation_kind = (
            "near_content" if len(rows_in_group) > 1
            else "exact_content" if exact_count > 1 and len(sources) > 1
            else "single_source"
        )
        completeness_fields = (
            primary.get("company"), primary.get("location"),
            primary.get("publish_time"), primary.get("source_url"),
        )
        completeness = sum(bool(value) for value in completeness_fields) / len(completeness_fields)
        warnings = (primary.get("collection_quality") or {}).get("fetch_warnings") or []
        consistency_score = min(
            1.0,
            0.35
            + 0.30 * completeness
            + 0.25 * min(len(sources) / 2.0, 1.0)
            + (0.10 if confirmation_kind != "single_source" else 0.0)
            - min(len(warnings) * 0.05, 0.20),
        )
        quality = dict(primary.get("collection_quality") or {})
        quality.update({
            "semantic_trust_scored": False,
            "cross_source_validated": len(sources) > 1,
            "cross_source_confirmation_kind": confirmation_kind,
            "cross_source_consistency_score": round(max(0.0, consistency_score), 6),
        })
        primary["collection_quality"] = quality
        output.append(primary)

    return sorted(output, key=lambda row: (
        int(row.get("year") or 0), str(row.get("jd_id") or "")
    )), comparisons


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
    risk_signals = cross_source_risk_signals(latest)
    exact_merged = merge_exact_cross_source(latest)
    merged, near_duplicate_pairs = merge_near_cross_source_duplicates(exact_merged)
    output_path = output_dir / "main_pipeline_input.jsonl"
    review_path = output_dir / "acquisition_review_queue.jsonl"
    cross_source_review_path = output_dir / "cross_source_review_queue.jsonl"
    write_jsonl(output_path, merged)
    write_jsonl(review_path, rejected)
    write_jsonl(cross_source_review_path, risk_signals)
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
        "cross_source_validation_performed": True,
        "exact_content_dedup_only": False,
        "exact_deduplicated_rows": len(latest) - len(exact_merged),
        "near_cross_source_deduplicated_rows": len(exact_merged) - len(merged),
        "near_cross_source_duplicate_pairs": len(near_duplicate_pairs),
        "cross_source_validated_rows": sum(
            bool((row.get("collection_quality") or {}).get("cross_source_validated"))
            for row in merged
        ),
        "cross_source_risk_signal_count": len(risk_signals),
        "cross_company_copy_risk_count": sum(
            row["signal_type"] == "cross_company_copy_risk" for row in risk_signals
        ),
        "cross_source_location_conflict_count": sum(
            row["signal_type"] == "cross_source_location_conflict" for row in risk_signals
        ),
        "source_distribution": dict(sorted(Counter(
            str(item.get("source_name") or "")
            for row in merged for item in row.get("source_provenance") or []
            if str(item.get("source_name") or "")
        ).items())),
        "latest_version_per_raw_job": True,
        "output": str(output_path),
        "review_queue": str(review_path),
        "cross_source_review_queue": str(cross_source_review_path),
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
