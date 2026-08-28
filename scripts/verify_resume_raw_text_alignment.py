"""Verify that parsed resume ``raw_text`` matches the source Markdown exactly."""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_RESUME_DIR = PROJECT_ROOT / "temp/generated_resumes/all_roles/resumes_md"
DEFAULT_PARSED_DIR = PROJECT_ROOT / "temp/generated_resumes/all_roles/parsed_resume_json"
DEFAULT_OUTPUT = PROJECT_ROOT / "temp/generated_resumes/all_roles/resume_raw_text_alignment_report.json"
DEFAULT_MARKDOWN_OUTPUT = PROJECT_ROOT / "temp/generated_resumes/all_roles/resume_raw_text_alignment_report.md"


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def first_difference(left: str, right: str) -> dict[str, Any] | None:
    limit = min(len(left), len(right))
    for index in range(limit):
        if left[index] != right[index]:
            start = max(0, index - 30)
            end_left = min(len(left), index + 30)
            end_right = min(len(right), index + 30)
            return {
                "char_index": index,
                "source_char": repr(left[index]),
                "raw_text_char": repr(right[index]),
                "source_context": left[start:end_left],
                "raw_text_context": right[start:end_right],
            }
    if len(left) != len(right):
        index = limit
        return {
            "char_index": index,
            "source_char": repr(left[index:index + 1]),
            "raw_text_char": repr(right[index:index + 1]),
            "source_context": left[max(0, index - 30):min(len(left), index + 30)],
            "raw_text_context": right[max(0, index - 30):min(len(right), index + 30)],
        }
    return None


def parsed_path_for(source: Path, parsed_dir: Path) -> Path:
    return parsed_dir / f"{source.stem}.parsed_resume.json"


def check_one(source: Path, parsed_path: Path) -> dict[str, Any]:
    item: dict[str, Any] = {
        "resume": source.name,
        "parsed_json": parsed_path.name,
        "status": "",
    }
    try:
        # Path.read_text() enables universal-newline translation.  Decode the
        # bytes explicitly so CRLF/LF differences are detected as real text
        # differences rather than silently normalized away.
        source_text = source.read_bytes().decode("utf-8")
    except Exception as exc:
        item["status"] = "source_read_error"
        item["error"] = f"{type(exc).__name__}: {exc}"
        return item
    try:
        payload = json.loads(parsed_path.read_text(encoding="utf-8"))
    except Exception as exc:
        item["status"] = "parsed_json_error"
        item["error"] = f"{type(exc).__name__}: {exc}"
        return item
    raw_text = payload.get("raw_text") if isinstance(payload, dict) else None
    if not isinstance(raw_text, str):
        item["status"] = "raw_text_missing_or_not_string"
        item["source_length"] = len(source_text)
        item["raw_text_length"] = None if raw_text is None else len(str(raw_text))
        return item

    item["source_length"] = len(source_text)
    item["raw_text_length"] = len(raw_text)
    item["source_sha256"] = sha256_text(source_text)
    item["raw_text_sha256"] = sha256_text(raw_text)
    if source_text == raw_text:
        item["status"] = "matched"
    else:
        item["status"] = "mismatch"
        item["first_difference"] = first_difference(source_text, raw_text)
    return item


def write_markdown(path: Path, report: dict[str, Any]) -> None:
    summary = report["summary"]
    lines = [
        "# Resume Raw Text Alignment Report",
        "",
        "该报告逐字符比较 Markdown 简历原文与同名解析 JSON 的 `raw_text` 字段。",
        "",
        f"- 简历文件数：{summary['source_count']}",
        f"- 找到同名解析 JSON：{summary['paired_count']}",
        f"- 完全一致：{summary['matched_count']}",
        f"- 内容不一致：{summary['mismatch_count']}",
        f"- 缺少解析 JSON：{summary['missing_parsed_count']}",
        f"- `raw_text` 缺失或类型错误：{summary['raw_text_invalid_count']}",
        f"- 解析 JSON 无法读取：{summary['parsed_json_error_count']}",
        "",
        "## 明细",
        "",
        "| 简历 | 解析 JSON | 状态 | 原文长度 | raw_text 长度 |",
        "| --- | --- | --- | ---: | ---: |",
    ]
    for item in report["items"]:
        lines.append(
            f"| {item['resume']} | {item.get('parsed_json', '-')} | {item['status']} | "
            f"{item.get('source_length', '-')} | {item.get('raw_text_length', '-')} |"
        )
    mismatches = [item for item in report["items"] if item["status"] == "mismatch"]
    if mismatches:
        lines.extend(["", "## 不一致位置", ""])
        for item in mismatches:
            diff = item.get("first_difference") or {}
            lines.append(
                f"- **{item['resume']}**：第 {diff.get('char_index', '?')} 个字符开始不一致；"
                f"原文字符 `{diff.get('source_char', '')}`，raw_text 字符 `{diff.get('raw_text_char', '')}`。"
            )
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--resume-dir", type=Path, default=DEFAULT_RESUME_DIR)
    parser.add_argument("--parsed-dir", type=Path, default=DEFAULT_PARSED_DIR)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--markdown-output", type=Path, default=DEFAULT_MARKDOWN_OUTPUT)
    parser.add_argument("--expected-count", type=int, default=None)
    args = parser.parse_args()

    if not args.resume_dir.is_dir():
        raise FileNotFoundError(f"Resume directory not found: {args.resume_dir}")
    if not args.parsed_dir.is_dir():
        raise FileNotFoundError(f"Parsed JSON directory not found: {args.parsed_dir}")

    sources = sorted(args.resume_dir.glob("*.md"), key=lambda path: path.name.casefold())
    items: list[dict[str, Any]] = []
    for source in sources:
        parsed_path = parsed_path_for(source, args.parsed_dir)
        if not parsed_path.is_file():
            items.append({
                "resume": source.name,
                "parsed_json": parsed_path.name,
                "status": "missing_parsed_json",
            })
            continue
        items.append(check_one(source, parsed_path))

    statuses = [str(item["status"]) for item in items]
    summary = {
        "source_count": len(sources),
        "paired_count": sum(status != "missing_parsed_json" for status in statuses),
        "matched_count": statuses.count("matched"),
        "mismatch_count": statuses.count("mismatch"),
        "missing_parsed_count": statuses.count("missing_parsed_json"),
        "raw_text_invalid_count": statuses.count("raw_text_missing_or_not_string"),
        "parsed_json_error_count": statuses.count("parsed_json_error"),
        "source_read_error_count": statuses.count("source_read_error"),
        "expected_count": args.expected_count,
        "all_exactly_equal": bool(sources)
        and statuses
        and all(status == "matched" for status in statuses)
        and (args.expected_count is None or len(sources) == args.expected_count),
    }
    report = {
        "schema_version": "1.0",
        "source_directory": str(args.resume_dir),
        "parsed_directory": str(args.parsed_dir),
        "comparison": "source Markdown text == parsed JSON raw_text",
        "summary": summary,
        "items": items,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    args.markdown_output.parent.mkdir(parents=True, exist_ok=True)
    write_markdown(args.markdown_output, report)
    print(json.dumps(summary, ensure_ascii=False))
    print(f"Wrote {args.output}")
    print(f"Wrote {args.markdown_output}")


if __name__ == "__main__":
    main()
