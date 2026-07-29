#!/usr/bin/env python3
"""Normalize a JSON/JSONL export produced by jd-source-hub."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from src.integration.source_hub_cleaning import SourceHubCleaningBridge


def read_records(path: Path) -> list[dict[str, Any]]:
    raw = path.read_text(encoding="utf-8")
    if path.suffix.lower() == ".jsonl":
        return [json.loads(line) for line in raw.splitlines() if line.strip()]
    data = json.loads(raw)
    if isinstance(data, dict):
        data = data.get("records", [data])
    if not isinstance(data, list):
        raise TypeError("input JSON must be an object, an array, or contain records")
    return data


def main() -> None:
    parser = argparse.ArgumentParser(description="Source Hub JD 接入清洗与标准化")
    parser.add_argument("input", type=Path, help="候选 JD JSON 或 JSONL")
    parser.add_argument("output", type=Path, help="标准化 JD JSONL")
    parser.add_argument("--rejected", type=Path, help="被过滤记录 JSONL")
    parser.add_argument("--dictionary-version", default="production")
    args = parser.parse_args()

    result = SourceHubCleaningBridge(args.dictionary_version).normalize_batch(
        read_records(args.input)
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        "".join(
            json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"
            for record in result["records"]
        ),
        encoding="utf-8",
    )
    if args.rejected:
        args.rejected.parent.mkdir(parents=True, exist_ok=True)
        args.rejected.write_text(
            "".join(
                json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n"
                for record in result["rejected"]
            ),
            encoding="utf-8",
        )
    summary = {
        key: value
        for key, value in result.items()
        if key not in {"records", "rejected"}
    }
    print(json.dumps(summary, ensure_ascii=False))


if __name__ == "__main__":
    main()
