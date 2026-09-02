"""Download the first N synthetic resumes from the FairCV dataset.

The source file is a multi-gigabyte JSON array. This script parses it
incrementally and closes the HTTP stream as soon as the requested number of
records has been collected.

Examples:
    .venv/Scripts/python.exe scripts/download_faircv_resumes.py
    .venv/Scripts/python.exe scripts/download_faircv_resumes.py --limit 500 \
        --output data/evaluation/faircv_first_500.jsonl
    .venv/Scripts/python.exe scripts/download_faircv_resumes.py --limit 200 \
        --max-per-position 5 --jump-size 100 \
        --output data/evaluation/faircv_first_200.jsonl
"""

from __future__ import annotations

import argparse
import codecs
import json
import os
from pathlib import Path
from typing import Any, Iterator

import httpx


DEFAULT_URL = (
    "https://hf-mirror.com/datasets/OhMyKing/FairCV/"
    "resolve/main/data/resumes.json"
)
DEFAULT_OUTPUT = Path("data/evaluation/faircv_first_500.jsonl")
_CHUNK_SIZE = 1024 * 1024


def iter_json_array_items(
    url: str,
    *,
    limit: int,
    max_per_position: int = 5,
    jump_size: int = 100,
    timeout_seconds: float = 600.0,
) -> Iterator[dict[str, Any]]:
    """Yield records with a per-position quota and sparse position probing.

    Once a position reaches ``max_per_position``, the next ``jump_size``
    source records are discarded. The following record is inspected as a
    probe. A probe for another position resumes adjacent collection; a probe
    for a position that is already full starts another jump.
    """
    if limit < 1 or max_per_position < 1 or jump_size < 1:
        return

    decoder = json.JSONDecoder()
    utf8_decoder = codecs.getincrementaldecoder("utf-8")()
    buffer = ""
    started = False
    yielded = 0
    position_counts: dict[str, int] = {}
    jump_remaining = 0
    timeout = httpx.Timeout(timeout_seconds, connect=30.0)

    with httpx.Client(timeout=timeout, follow_redirects=True) as client:
        with client.stream(
            "GET",
            url,
            headers={"User-Agent": "PJF-Baseline-FairCV-Downloader/1.0"},
        ) as response:
            response.raise_for_status()
            for chunk in response.iter_bytes(chunk_size=_CHUNK_SIZE):
                buffer += utf8_decoder.decode(chunk)
                while True:
                    if not started:
                        array_start = buffer.find("[")
                        if array_start < 0:
                            buffer = buffer[-1:]
                            break
                        buffer = buffer[array_start + 1 :]
                        started = True

                    buffer = buffer.lstrip()
                    if buffer.startswith("]"):
                        return
                    if buffer.startswith(","):
                        buffer = buffer[1:]
                        continue

                    try:
                        item, consumed = decoder.raw_decode(buffer)
                    except json.JSONDecodeError:
                        break
                    if not isinstance(item, dict):
                        raise ValueError("FairCV resumes.json contains a non-object item.")
                    buffer = buffer[consumed:]
                    metadata = item.get("metadata")
                    position = metadata.get("position") if isinstance(metadata, dict) else None
                    position_key = str(position).strip().casefold() if position is not None else ""

                    if jump_remaining:
                        jump_remaining -= 1
                        continue

                    # This is the probe after a jump. A full position remains
                    # sparse-scanned; an unseen/under-quota position is kept.
                    if position_key and position_counts.get(position_key, 0) >= max_per_position:
                        jump_remaining = jump_size
                        continue

                    if position_key:
                        position_counts[position_key] = position_counts.get(position_key, 0) + 1
                    yield item
                    yielded += 1
                    if yielded >= limit:
                        return
                    if position_key and position_counts[position_key] >= max_per_position:
                        jump_remaining = jump_size

            buffer += utf8_decoder.decode(b"", final=True)
            if yielded < limit and started and buffer.strip() not in {"", "]"}:
                raise ValueError("FairCV JSON ended before the requested records were read.")


def _write_records(records: list[dict[str, Any]], output: Path, output_format: str) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    suffix = output.suffix + ".tmp"
    temporary = output.with_name(output.name + suffix)
    try:
        if output_format == "json":
            content = json.dumps(records, ensure_ascii=False, indent=2) + "\n"
            temporary.write_text(content, encoding="utf-8")
        else:
            with temporary.open("w", encoding="utf-8", newline="\n") as handle:
                for record in records:
                    handle.write(json.dumps(record, ensure_ascii=False) + "\n")
        os.replace(temporary, output)
    finally:
        temporary.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description="Download the first FairCV synthetic resumes.")
    parser.add_argument("--limit", type=int, default=500, help="Number of records to download.")
    parser.add_argument(
        "--max-per-position",
        type=int,
        default=5,
        help="Maximum number of records for the same metadata.position.",
    )
    parser.add_argument(
        "--jump-size",
        type=int,
        default=100,
        help="Number of source records to skip after a position reaches its quota.",
    )
    parser.add_argument("--url", default=DEFAULT_URL, help="Dataset JSON URL.")
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument(
        "--format",
        choices=("jsonl", "json"),
        default=None,
        help="Output format; defaults to json for .json, otherwise jsonl.",
    )
    args = parser.parse_args()
    if args.limit < 1:
        parser.error("--limit must be at least 1")
    if args.max_per_position < 1:
        parser.error("--max-per-position must be at least 1")
    if args.jump_size < 1:
        parser.error("--jump-size must be at least 1")

    output_format = args.format or ("json" if args.output.suffix.lower() == ".json" else "jsonl")
    records = list(
        iter_json_array_items(
            args.url,
            limit=args.limit,
            max_per_position=args.max_per_position,
            jump_size=args.jump_size,
        )
    )
    if len(records) != args.limit:
        print(
            f"Warning: only {len(records)} records satisfy the requested limit "
            f"and max-per-position={args.max_per_position}."
        )
    _write_records(records, args.output, output_format)
    print(f"Downloaded {len(records)} records to {args.output}")


if __name__ == "__main__":
    main()
