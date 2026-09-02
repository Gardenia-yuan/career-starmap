#!/usr/bin/env python3
"""Prepare one balanced 2024-2026 request for local evolution demos."""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from prepare_cross_year_lightweight_dataset import (
    load_eligible,
    public_row,
    title_key,
    to_candidate,
)
from prepare_lightweight_5000_dataset import (
    DEMO_RESUME,
    EXPECTED_COLUMNS,
    digest,
    file_sha256,
    write_json,
)


SELECTION_SEED = "career-starmap-three-year-demo-v1-1"


def select_dense_three_year_titles(
    records_by_year: dict[int, list[dict[str, str]]],
    *,
    count_per_year: int,
    max_per_title: int,
) -> tuple[dict[int, list[dict[str, str]]], dict[str, int]]:
    groups: dict[int, dict[str, list[dict[str, str]]]] = {
        year: defaultdict(list) for year in records_by_year
    }
    for year, records in records_by_year.items():
        for row in records:
            groups[year][title_key(row)].append(row)
        for title, values in groups[year].items():
            values.sort(key=lambda row: digest(SELECTION_SEED, str(year), title, row["_selection_key"]))

    common_titles = set.intersection(*(set(groups[year]) for year in sorted(groups)))
    capacities = {
        title: min(len(groups[year][title]) for year in groups)
        for title in common_titles
    }
    ranked_titles = sorted(
        common_titles,
        key=lambda title: (
            -min(capacities[title], max_per_title),
            digest(SELECTION_SEED, "title", title),
        ),
    )
    selected: dict[int, list[dict[str, str]]] = {year: [] for year in groups}
    title_counts: dict[str, int] = {}
    for title in ranked_titles:
        remaining = count_per_year - len(selected[min(selected)])
        if remaining <= 0:
            break
        take = min(capacities[title], max_per_title, remaining)
        if take <= 0:
            continue
        title_counts[title] = take
        for year in selected:
            selected[year].extend(groups[year][title][:take])
    if any(len(rows) != count_per_year for rows in selected.values()):
        counts = {year: len(rows) for year, rows in selected.items()}
        raise ValueError(f"not enough three-year title pairs: {counts}")
    return selected, title_counts


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input-2024", type=Path, required=True)
    parser.add_argument("--input-2025", type=Path, required=True)
    parser.add_argument("--input-2026", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--count-per-year", type=int, default=166)
    parser.add_argument("--max-per-title", type=int, default=12)
    args = parser.parse_args()
    if args.count_per_year < 2 or args.max_per_title < 1:
        raise ValueError("count-per-year must be at least 2 and max-per-title must be positive")
    if args.count_per_year * 3 > 500:
        raise ValueError("three-year request cannot exceed the API limit of 500 candidates")

    source_paths = {
        2024: args.input_2024,
        2025: args.input_2025,
        2026: args.input_2026,
    }
    records_by_year: dict[int, list[dict[str, str]]] = {}
    source_stats: dict[str, Any] = {}
    for year, path in source_paths.items():
        records, stats = load_eligible(path, year)
        records_by_year[year] = records
        source_stats[str(year)] = {
            "path": str(path),
            "sha256": file_sha256(path),
            **stats,
        }

    selected, title_counts = select_dense_three_year_titles(
        records_by_year,
        count_per_year=args.count_per_year,
        max_per_title=args.max_per_title,
    )
    output = args.output
    output.mkdir(parents=True, exist_ok=True)
    combined_rows = [public_row(row) for year in (2024, 2025, 2026) for row in selected[year]]
    csv_path = output / "人工智能招聘三年轻量演示_2024_2026_498.csv"
    with csv_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=EXPECTED_COLUMNS)
        writer.writeheader()
        writer.writerows(combined_rows)

    candidates = []
    index = 0
    for year in (2024, 2025, 2026):
        for row in selected[year]:
            index += 1
            candidates.append(to_candidate(row, index))
    payload = {
        "use_demo_data": False,
        "resume_text": DEMO_RESUME,
        "candidates": candidates,
    }
    request_path = output / "three_year_demo_request.json"
    write_json(request_path, payload)

    jsonl_path = output / "人工智能招聘三年轻量演示_2024_2026_498_candidates.jsonl"
    with jsonl_path.open("w", encoding="utf-8") as handle:
        for item in candidates:
            handle.write(json.dumps(item, ensure_ascii=False, sort_keys=True) + "\n")

    manifest = {
        "schema_version": "1.0",
        "purpose": "本地轻量2024—2026岗位能力演化演示",
        "sources": source_stats,
        "selection": {
            "seed": SELECTION_SEED,
            "method": "三年完全同名岗位配对，按跨年容量排序并限制单岗位上限",
            "count_per_year": args.count_per_year,
            "year_distribution": {str(year): len(selected[year]) for year in selected},
            "selected_title_count": len(title_counts),
            "selected_title_distribution": title_counts,
        },
        "quality": {
            "total_rows": len(combined_rows),
            "unique_companies": len({row["企业名称"] for row in combined_rows}),
            "unique_titles": len({row["招聘岗位"] for row in combined_rows}),
        },
        "outputs": {
            "csv": {"file": csv_path.name, "sha256": file_sha256(csv_path)},
            "candidate_jsonl": {"file": jsonl_path.name, "sha256": file_sha256(jsonl_path)},
            "request": {"file": request_path.name, "sha256": file_sha256(request_path)},
        },
        "limitations": ["该数据用于工程与演示测试，不是独立盲测金标准。"],
    }
    write_json(output / "manifest.json", manifest)
    (output / "README.md").write_text(
        "# 2024—2026三年轻量演示包\n\n"
        f"单次请求共{len(candidates)}条，2024、2025、2026各{args.count_per_year}条。\n\n"
        "```bash\n"
        "curl -X POST http://127.0.0.1:8080/api/v1/system/closed-loop \\\n"
        "  -H 'Content-Type: application/json' \\\n"
        "  --data-binary @three_year_demo_request.json \\\n"
        "  --output three_year_demo_result.json\n"
        "```\n",
        encoding="utf-8",
    )
    print(json.dumps({
        "output": str(output),
        "total_rows": len(candidates),
        "year_distribution": manifest["selection"]["year_distribution"],
        "selected_title_count": len(title_counts),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
