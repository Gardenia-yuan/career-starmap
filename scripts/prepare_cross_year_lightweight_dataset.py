#!/usr/bin/env python3
"""Build balanced 2025-2026 request batches for local evolution testing."""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from prepare_lightweight_5000_dataset import (
    DEMO_RESUME,
    EXPECTED_COLUMNS,
    SCOPE_PATTERN,
    compact,
    digest,
    file_sha256,
    normalized_row,
    write_json,
)


SELECTION_SEED = "career-starmap-cross-year-5000-v1"
BATCH_LAYOUT_SEED = "cross-year-layout-v1-1"


def load_eligible(path: Path, expected_year: int) -> tuple[list[dict[str, str]], dict[str, int]]:
    counters: Counter[str] = Counter()
    seen: set[str] = set()
    records: list[dict[str, str]] = []
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        missing = set(EXPECTED_COLUMNS) - set(reader.fieldnames or ())
        if missing:
            raise ValueError(f"{path.name} missing columns: {sorted(missing)}")
        for raw in reader:
            counters["input_rows"] += 1
            row = normalized_row(raw)
            if not row["企业名称"] or not row["招聘岗位"] or not row["职位描述"]:
                counters["empty_required_rejected"] += 1
                continue
            if row["招聘发布年份"] != str(expected_year):
                counters["wrong_year_rejected"] += 1
                continue
            if not SCOPE_PATTERN.search(f"{row['招聘岗位']} {row['职位描述']}"):
                counters["outside_scope_rejected"] += 1
                continue
            duplicate_key = digest(
                str(expected_year),
                row["企业名称"].casefold(),
                row["招聘岗位"].casefold(),
                row["职位描述"].casefold(),
            )
            if duplicate_key in seen:
                counters["exact_duplicates_rejected"] += 1
                continue
            seen.add(duplicate_key)
            row["_selection_key"] = digest(SELECTION_SEED, duplicate_key)
            records.append(row)
    counters["eligible_unique_count"] = len(records)
    return records, dict(counters)


def title_key(row: dict[str, str]) -> str:
    return compact(row["招聘岗位"]).casefold()


def select_cross_year(
    records_2025: list[dict[str, str]],
    records_2026: list[dict[str, str]],
    count_per_year: int,
) -> tuple[list[dict[str, str]], list[dict[str, str]], int]:
    if len(records_2025) < count_per_year or len(records_2026) < count_per_year:
        raise ValueError("not enough eligible records for requested count")

    groups: dict[int, dict[str, list[dict[str, str]]]] = {
        2025: defaultdict(list),
        2026: defaultdict(list),
    }
    for year, records in ((2025, records_2025), (2026, records_2026)):
        for row in records:
            groups[year][title_key(row)].append(row)
        for values in groups[year].values():
            values.sort(key=lambda row: row["_selection_key"])

    common_titles = sorted(
        set(groups[2025]) & set(groups[2026]),
        key=lambda value: digest(SELECTION_SEED, "title", value),
    )
    overlap_target = min(
        count_per_year * 4 // 5,
        sum(min(len(groups[2025][name]), len(groups[2026][name])) for name in common_titles),
    )
    selected: dict[int, list[dict[str, str]]] = {2025: [], 2026: []}
    cursor: Counter[str] = Counter()
    while len(selected[2025]) < overlap_target:
        progressed = False
        for name in common_titles:
            index = cursor[name]
            if index >= min(len(groups[2025][name]), len(groups[2026][name])):
                continue
            selected[2025].append(groups[2025][name][index])
            selected[2026].append(groups[2026][name][index])
            cursor[name] += 1
            progressed = True
            if len(selected[2025]) >= overlap_target:
                break
        if not progressed:
            break

    for year, records in ((2025, records_2025), (2026, records_2026)):
        used = {row["_selection_key"] for row in selected[year]}
        remaining = sorted(
            (row for row in records if row["_selection_key"] not in used),
            key=lambda row: row["_selection_key"],
        )
        selected[year].extend(remaining[: count_per_year - len(selected[year])])
        if len(selected[year]) != count_per_year:
            raise ValueError(f"failed to select {count_per_year} records for {year}")
    return selected[2025], selected[2026], len(selected[2025][:overlap_target])


def to_candidate(row: dict[str, str], index: int) -> dict[str, Any]:
    year = row["招聘发布年份"]
    record_id = digest(
        year,
        row["来源"],
        row["企业名称"],
        row["招聘岗位"],
        row["招聘发布日期"],
        row["职位描述"],
    )
    source_key = digest(row["来源"] or "unknown")[:10]
    published = row["招聘发布日期"][:10].strip() or f"{year}-01-01"
    return {
        "schema_version": "1.0",
        "source_name": f"offline_{year}_{source_key}",
        "source_job_id": f"offline-{year}-{index:05d}-{record_id[:12]}",
        "source_url": f"https://offline.local/{year}/{record_id[:16]}",
        "fetched_at": f"{published}T00:00:00Z",
        "publish_time_raw": published,
        "fetch_status": "success",
        "title_raw": row["招聘岗位"],
        "company_raw": row["企业名称"],
        "location_raw": row["工作地点"] or "·".join(
            value for value in (row["工作城市"], row["工作区域"]) if value
        ),
        "full_text": row["职位描述"],
        "identity_hash": digest(year, row["来源"], row["企业名称"], row["招聘岗位"]),
        "content_hash": digest(year, row["招聘岗位"], row["职位描述"]),
        "structured_data": {
            "education": row["学历要求"],
            "experience": row["要求经验"],
            "industry": row["招聘类别"] or row["初级分类"] or "人工智能",
            "min_salary": row["最低月薪"],
            "max_salary": row["最高月薪"],
            "original_source": row["来源"],
            "original_keyword": row["人工智能关键词"],
        },
    }


def public_row(row: dict[str, str]) -> dict[str, str]:
    return {column: row[column] for column in EXPECTED_COLUMNS}


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-2025", type=Path, required=True)
    parser.add_argument("--input-2026", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--count-per-year", type=int, default=2500)
    parser.add_argument("--batch-size", type=int, default=500)
    args = parser.parse_args()

    if args.count_per_year < 1 or args.batch_size < 2 or args.batch_size > 500:
        raise ValueError("counts must be positive and batch-size must be between 2 and 500")
    if args.batch_size % 2:
        raise ValueError("batch-size must be even")
    per_year_batch = args.batch_size // 2
    if args.count_per_year % per_year_batch:
        raise ValueError("count-per-year must be divisible by half the batch-size")

    rows_2025, stats_2025 = load_eligible(args.input_2025, 2025)
    rows_2026, stats_2026 = load_eligible(args.input_2026, 2026)
    selected_2025, selected_2026, paired_count = select_cross_year(
        rows_2025, rows_2026, args.count_per_year
    )
    candidates_2025 = [to_candidate(row, index) for index, row in enumerate(selected_2025, 1)]
    candidates_2026 = [
        to_candidate(row, args.count_per_year + index)
        for index, row in enumerate(selected_2026, 1)
    ]
    candidates_2025.sort(key=lambda item: digest(BATCH_LAYOUT_SEED, item["source_job_id"]))
    candidates_2026.sort(key=lambda item: digest(BATCH_LAYOUT_SEED, item["source_job_id"]))

    output = args.output
    batches_dir = output / "closed_loop_batches"
    batches_dir.mkdir(parents=True, exist_ok=True)
    csv_path = output / "人工智能招聘跨年轻量测试_2025_2026_5000.csv"
    combined_rows = [public_row(row) for row in selected_2025 + selected_2026]
    with csv_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=EXPECTED_COLUMNS)
        writer.writeheader()
        writer.writerows(combined_rows)

    jsonl_path = output / "人工智能招聘跨年轻量测试_2025_2026_5000_candidates.jsonl"
    all_candidates = candidates_2025 + candidates_2026
    with jsonl_path.open("w", encoding="utf-8") as handle:
        for item in all_candidates:
            handle.write(json.dumps(item, ensure_ascii=False, sort_keys=True) + "\n")

    batches = []
    for offset in range(0, args.count_per_year, per_year_batch):
        number = offset // per_year_batch + 1
        payload = {
            "use_demo_data": False,
            "resume_text": DEMO_RESUME,
            "candidates": (
                candidates_2025[offset : offset + per_year_batch]
                + candidates_2026[offset : offset + per_year_batch]
            ),
        }
        batch_path = batches_dir / f"batch_{number:02d}_request.json"
        write_json(batch_path, payload)
        batches.append(
            {
                "file": str(batch_path.relative_to(output)),
                "candidate_count": len(payload["candidates"]),
                "year_distribution": {"2025": per_year_batch, "2026": per_year_batch},
                "sha256": file_sha256(batch_path),
            }
        )

    manifest = {
        "schema_version": "1.0",
        "purpose": "本地轻量2025—2026岗位能力演化测试",
        "sources": {
            "2025": {"path": str(args.input_2025), "sha256": file_sha256(args.input_2025), **stats_2025},
            "2026": {"path": str(args.input_2026), "sha256": file_sha256(args.input_2026), **stats_2026},
        },
        "selection": {
            "seed": SELECTION_SEED,
            "batch_layout_seed": BATCH_LAYOUT_SEED,
            "selected_per_year": args.count_per_year,
            "exact_title_cross_year_pairs": paired_count,
            "year_distribution": {"2025": args.count_per_year, "2026": args.count_per_year},
        },
        "quality": {
            "unique_companies": len({row["企业名称"] for row in combined_rows}),
            "unique_titles": len({row["招聘岗位"] for row in combined_rows}),
            "source_distribution": dict(Counter(row["来源"] for row in combined_rows)),
        },
        "outputs": {
            "csv": {"file": csv_path.name, "rows": len(combined_rows), "sha256": file_sha256(csv_path)},
            "candidate_jsonl": {"file": jsonl_path.name, "rows": len(all_candidates), "sha256": file_sha256(jsonl_path)},
            "closed_loop_batches": batches,
        },
        "limitations": [
            "每个500条请求是独立闭环运行，不会自动合并为一个5000条岗位库存。",
            "该数据用于工程和演示测试，不是独立盲测金标准。",
        ],
    }
    write_json(output / "manifest.json", manifest)
    (output / "README.md").write_text(
        "# 2025—2026跨年轻量测试包\n\n"
        "每个请求批次固定包含250条2025 JD和250条2026 JD，用于岗位能力演化。\n\n"
        "```bash\n"
        "curl -X POST http://127.0.0.1:8080/api/v1/system/closed-loop \\\n"
        "  -H 'Content-Type: application/json' \\\n"
        "  --data-binary @closed_loop_batches/batch_01_request.json \\\n"
        "  --output batch_01_result.json\n"
        "```\n",
        encoding="utf-8",
    )
    print(json.dumps({
        "output": str(output),
        "selected_rows": len(combined_rows),
        "year_distribution": {"2025": args.count_per_year, "2026": args.count_per_year},
        "exact_title_cross_year_pairs": paired_count,
        "batch_count": len(batches),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
