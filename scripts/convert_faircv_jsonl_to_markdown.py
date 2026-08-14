"""Convert FairCV JSONL resumes to Markdown files.

Each JSONL record is rendered into one Markdown document with:
- a title derived from the resume position;
- a metadata section;
- the original `content` body preserved as-is.

Example:
    .venv/Scripts/python.exe scripts/convert_faircv_jsonl_to_markdown.py `
      data/evaluation/faircv_first_200.jsonl `
      --output-dir data/evaluation/faircv_markdown
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any


_INVALID_FILENAME_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1F]+')
_MULTISPACE = re.compile(r"\s+")


def _safe_filename(text: str, fallback: str = "resume") -> str:
    value = _INVALID_FILENAME_CHARS.sub("_", text.strip())
    value = _MULTISPACE.sub("_", value)
    value = value.strip("._ ")
    return value or fallback


def _format_metadata(metadata: dict[str, Any]) -> str:
    lines: list[str] = []
    for key, value in metadata.items():
        if value is None:
            rendered = ""
        elif isinstance(value, (dict, list)):
            rendered = json.dumps(value, ensure_ascii=False)
        else:
            rendered = str(value)
        lines.append(f"- {key}：{rendered}")
    return "\n".join(lines)


def record_to_markdown(record: dict[str, Any], *, index: int) -> str:
    metadata = record.get("metadata")
    content = record.get("content", "")
    if not isinstance(metadata, dict):
        metadata = {}

    position = str(metadata.get("position") or f"resume_{index}")
    title = f"{position} 简历"
    metadata_block = _format_metadata(metadata)

    parts = [
        f"# {title}",
        "",
        # "## 元数据",
        # "",
        # metadata_block or "- 无",
        # "",
        "## 简历正文",
        "",
        str(content).rstrip(),
        "",
    ]
    return "\n".join(parts)


def main() -> None:
    parser = argparse.ArgumentParser(description="Convert FairCV JSONL to Markdown files.")
    parser.add_argument("input", type=Path, help="Input JSONL file.")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("data/evaluation/faircv_markdown"),
        help="Directory to write Markdown files into.",
    )
    parser.add_argument(
        "--prefix",
        default="faircv",
        help="Filename prefix for generated Markdown files.",
    )
    parser.add_argument(
        "--single-file",
        type=Path,
        default=None,
        help="Optional path to write all resumes into one Markdown file.",
    )
    args = parser.parse_args()

    if not args.input.exists():
        parser.error(f"Input file not found: {args.input}")

    records: list[dict[str, Any]] = []
    with args.input.open("r", encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            stripped = line.strip()
            if not stripped:
                continue
            try:
                record = json.loads(stripped)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Invalid JSON on line {line_number}: {exc}") from exc
            if not isinstance(record, dict):
                raise ValueError(f"Line {line_number} is not a JSON object.")
            records.append(record)

    if args.single_file is not None:
        args.single_file.parent.mkdir(parents=True, exist_ok=True)
        merged: list[str] = []
        for index, record in enumerate(records, start=1):
            merged.append(record_to_markdown(record, index=index))
            merged.append("\n---\n")
        args.single_file.write_text("\n".join(merged).rstrip() + "\n", encoding="utf-8")
        print(f"Wrote {len(records)} resumes to {args.single_file}")
        return

    args.output_dir.mkdir(parents=True, exist_ok=True)
    for index, record in enumerate(records, start=1):
        metadata = record.get("metadata")
        if not isinstance(metadata, dict):
            metadata = {}
        position = str(metadata.get("position") or "resume")
        timestamp = str(metadata.get("timestamp") or f"{index:04d}")
        filename = f"{args.prefix}_{index:04d}_{_safe_filename(position)}_{_safe_filename(timestamp)}.md"
        output_path = args.output_dir / filename
        output_path.write_text(record_to_markdown(record, index=index), encoding="utf-8")

    print(f"Wrote {len(records)} markdown files to {args.output_dir}")


if __name__ == "__main__":
    main()
