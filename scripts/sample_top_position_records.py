"""Sample reproducible job records for the high-frequency catalog positions."""

from __future__ import annotations

import argparse
import csv
import json
from collections import defaultdict
from pathlib import Path
import random
import unicodedata
import re

from count_position_list_occurrences import (
    DEFAULT_CATALOG,
    DEFAULT_DATA_DIR,
    normalize_title,
    parse_catalog,
)


DEFAULT_MANIFEST = Path(
    "data/evaluation/llm_gen/top207岗位抽样清单.json"
)
DEFAULT_SAMPLES = Path(
    "data/evaluation/llm_gen/top207岗位抽样记录.jsonl"
)
DEFAULT_POSITION_LIST = Path(
    "data/evaluation/llm_gen/top207岗位名称.md"
)
MAX_PER_POSITION = 100


def normalized_key(value: str) -> str:
    return normalize_title(value)


def has_job_description(row: dict[str, str]) -> bool:
    """Only sample records that can be embedded as a JD document."""
    return bool(str(row.get("职位描述", "") or "").strip())


def sanitize_export_text(value: str) -> str:
    """Remove source-format characters that make otherwise valid JSONL hard to inspect."""
    sanitized: list[str] = []
    for char in value:
        category = unicodedata.category(char)
        if char in {"\u2028", "\u2029"}:
            sanitized.append("\n")
        elif category == "Cf":
            # BOM, zero-width spaces and bidi controls do not carry job-content meaning.
            continue
        elif category == "Cc" and char not in {"\t", "\r", "\n"}:
            sanitized.append(" ")
        else:
            sanitized.append(char)
    return "".join(sanitized)


def sanitize_record(row: dict[str, str]) -> dict[str, str]:
    return {
        sanitize_export_text(str(key)): sanitize_export_text(str(value))
        for key, value in row.items()
    }


def group_catalog_entries(
    entries: list[tuple[str, str, list[str]]],
):
    """Deduplicate identical canonical labels while retaining all declared aliases."""
    grouped: dict[str, dict[str, object]] = {}
    for section, label, aliases in entries:
        main = re.sub(r"（.+）$", "", label).strip()
        key = normalized_key(main)
        item = grouped.setdefault(
            key,
            {
                "position": main,
                "sections": set(),
                "source_labels": set(),
                "aliases": set(),
            },
        )
        item["sections"].add(section)
        item["source_labels"].add(label)
        item["aliases"].update(normalized_key(alias) for alias in aliases)
        item["aliases"].add(normalized_key(main))
    return list(grouped.values())


def select_positions(
    grouped: list[dict[str, object]],
    counts: dict[str, int],
    limit: int,
    boundary: str,
) -> list[dict[str, object]]:
    for item in grouped:
        item["hit_count"] = sum(
            counts.get(normalized_key(str(alias)), 0) for alias in item["aliases"]
        )
    ordered = sorted(
        grouped,
        key=lambda item: (-int(item["hit_count"]), normalized_key(str(item["position"]))),
    )
    boundary_key = normalized_key(boundary)
    boundary_index = next(
        (index for index, item in enumerate(ordered) if normalized_key(str(item["position"])) == boundary_key),
        None,
    )
    if boundary_index is None:
        raise ValueError(f"清单中未找到截止岗位：{boundary}")
    end = min(limit, boundary_index + 1)
    selected = ordered[:end]
    for rank, item in enumerate(selected, start=1):
        item["rank"] = rank
    return selected


def reservoir_add(
    reservoirs: dict[str, list[dict[str, object]]],
    seen: dict[str, int],
    position_key: str,
    sample: dict[str, object],
    rng: random.Random,
) -> None:
    seen[position_key] += 1
    bucket = reservoirs[position_key]
    if len(bucket) < MAX_PER_POSITION:
        bucket.append(sample)
        return
    replacement_index = rng.randrange(seen[position_key])
    if replacement_index < MAX_PER_POSITION:
        bucket[replacement_index] = sample


def scan_and_sample(
    files: list[Path],
    selected: list[dict[str, object]],
    seed: int,
) -> tuple[dict[str, list[dict[str, object]]], dict[str, int], int]:
    """Stream the CSV files once and perform per-position reservoir sampling."""
    alias_to_positions: dict[str, list[str]] = defaultdict(list)
    rank_by_position = {
        normalized_key(str(item["position"])): int(item["rank"]) for item in selected
    }
    for item in selected:
        position_key = normalized_key(str(item["position"]))
        for alias in item["aliases"]:
            alias_to_positions[normalized_key(str(alias))].append(position_key)
    # A duplicate alias is assigned to the highest-ranked canonical position only.
    for alias, positions in alias_to_positions.items():
        alias_to_positions[alias] = sorted(
            set(positions), key=lambda position: rank_by_position[position]
        )

    reservoirs: dict[str, list[dict[str, object]]] = defaultdict(list)
    seen: dict[str, int] = defaultdict(int)
    rng = random.Random(seed)
    global_record_number = 0
    for file_path in files:
        with file_path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if "招聘岗位" not in (reader.fieldnames or []):
                raise ValueError(f"{file_path} 缺少“招聘岗位”列")
            for data_row_number, row in enumerate(reader, start=1):
                global_record_number += 1
                if not has_job_description(row):
                    continue
                title = normalize_title(row.get("招聘岗位", ""))
                matches = alias_to_positions.get(normalized_key(title), [])
                if not matches:
                    continue
                position_key = matches[0]
                position_rank = rank_by_position[position_key]
                sample = {
                    "sample_id": f"top207-r{position_rank:03d}-{seen[position_key] + 1:06d}",
                    "position_rank": position_rank,
                    "canonical_position": next(
                        sanitize_export_text(str(item["position"]))
                        for item in selected
                        if normalized_key(str(item["position"])) == position_key
                    ),
                    "matched_title": sanitize_export_text(row.get("招聘岗位", "")),
                    "source_file": sanitize_export_text(file_path.name),
                    "source_row_number": data_row_number,
                    "source_line_number": data_row_number + 1,
                    "global_record_number": global_record_number,
                    "record": sanitize_record(row),
                }
                reservoir_add(reservoirs, seen, position_key, sample, rng)
    return reservoirs, seen, global_record_number


def write_position_list(path: Path, selected: list[dict[str, object]]) -> None:
    lines = [
        "# Top-207 岗位抽样名称",
        "",
        "岗位按七个 CSV 合并命中数降序排列，先按规范岗位名称去重，截止到“技术产品经理”。",
        "",
        "| 排名 | 规范岗位 | 合并命中数 | 精确匹配名称 |",
        "| ---: | --- | ---: | --- |",
    ]
    for item in selected:
        aliases = sorted({str(alias) for alias in item["aliases"]})
        lines.append(
            f"| {item['rank']} | {item['position']} | {item['hit_count']:,} | "
            f"{'、'.join(aliases)} |"
        )
    lines.append("")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    global MAX_PER_POSITION
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    parser.add_argument("--data-dir", type=Path, default=DEFAULT_DATA_DIR)
    parser.add_argument("--manifest", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--samples", type=Path, default=DEFAULT_SAMPLES)
    parser.add_argument("--position-list", type=Path, default=DEFAULT_POSITION_LIST)
    parser.add_argument("--limit", type=int, default=207)
    parser.add_argument("--boundary", default="技术产品经理")
    parser.add_argument("--per-position", type=int, default=MAX_PER_POSITION)
    parser.add_argument("--seed", type=int, default=20260816)
    args = parser.parse_args()
    if args.per_position <= 0:
        raise ValueError("--per-position 必须为正整数")
    MAX_PER_POSITION = args.per_position

    entries = parse_catalog(args.catalog)
    files = sorted(args.data_dir.glob("*.csv"))
    if not files:
        raise FileNotFoundError(f"未找到 CSV 文件：{args.data_dir}")

    # Count exact normalized titles first, so the ranking uses the same strict title policy.
    counts: dict[str, int] = defaultdict(int)
    for file_path in files:
        with file_path.open("r", encoding="utf-8-sig", newline="") as handle:
            reader = csv.DictReader(handle)
            if "招聘岗位" not in (reader.fieldnames or []):
                raise ValueError(f"{file_path} 缺少“招聘岗位”列")
            for row in reader:
                if not has_job_description(row):
                    continue
                title = normalize_title(row.get("招聘岗位", ""))
                if title:
                    counts[normalized_key(title)] += 1

    grouped = group_catalog_entries(entries)
    selected = select_positions(grouped, counts, args.limit, args.boundary)
    reservoirs, candidate_counts, scanned_rows = scan_and_sample(files, selected, args.seed)

    sample_records: list[dict[str, object]] = []
    position_manifest: list[dict[str, object]] = []
    for item in selected:
        key = normalized_key(str(item["position"]))
        samples = sorted(
            reservoirs.get(key, []),
            key=lambda sample: (str(sample["source_file"]), int(sample["source_row_number"])),
        )
        sample_records.extend(samples)
        position_manifest.append(
            {
                "rank": item["rank"],
                "canonical_position": item["position"],
                "hit_count": item["hit_count"],
                "candidate_pool_count": candidate_counts.get(key, 0),
                "selected_count": len(samples),
                "exact_match_titles": sorted(str(alias) for alias in item["aliases"]),
                "sample_ids": [str(sample["sample_id"]) for sample in samples],
            }
        )

    manifest = {
        "schema_version": "1.0",
        "source_catalog": str(args.catalog).replace("\\", "/"),
        "source_data_directory": str(args.data_dir).replace("\\", "/"),
        "selection": {
            "position_limit": args.limit,
            "boundary_position": args.boundary,
            "selected_position_count": len(selected),
            "sample_limit_per_position": args.per_position,
            "random_seed": args.seed,
            "matching": "Unicode/空白标准化后的完整岗位名称精确匹配；不使用包含匹配",
            "deduplication": "按规范岗位名称去重；冲突别名归入排名更高的岗位",
        },
        "scanned_rows": scanned_rows,
        "positions": position_manifest,
    }
    args.manifest.parent.mkdir(parents=True, exist_ok=True)
    args.manifest.write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    args.samples.parent.mkdir(parents=True, exist_ok=True)
    with args.samples.open("w", encoding="utf-8", newline="") as handle:
        for sample in sample_records:
            handle.write(json.dumps(sample, ensure_ascii=False) + "\n")
    write_position_list(args.position_list, selected)
    print(
        f"Selected {len(selected)} positions and {len(sample_records)} samples "
        f"from {scanned_rows:,} rows."
    )
    print(f"Wrote {args.manifest}.")
    print(f"Wrote {args.samples}.")
    print(f"Wrote {args.position_list}.")


if __name__ == "__main__":
    main()
