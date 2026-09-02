"""Batch-parse resumes and persist frontend-compatible entries in data/resume_cache."""

from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timezone
import json
import mimetypes
from pathlib import Path
import sys
import time
from typing import Any, Iterable

import httpx

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.models import ResumeData
from app.services.parser import convert_document, parse_markdown_to_resume
from frontend.utils.resume_cache import (
    load_parsed_resume,
    register_resume_source,
    resume_cache_id,
    save_parsed_resume,
)


DEFAULT_INPUT_DIR = PROJECT_ROOT / "data/evaluation/llm_gen"
DEFAULT_INDEX = DEFAULT_INPUT_DIR / "top207岗位简历索引.json"
DEFAULT_REPORT_DIR = PROJECT_ROOT / "data/resume_cache/batch_reports"
SUPPORTED_EXTENSIONS = {".pdf", ".docx", ".doc", ".md", ".markdown"}
ROOT_ARTIFACT_FILENAMES = {
    "top207岗位名称.md",
    "岗位名称结构化清单.md",
    "新一代信息技术岗位出现次数统计.md",
    "新一代信息技术岗位分布按CSV对比.md",
    "新一代信息技术岗位名称清单.md",
    "top207岗位简历索引.md",
}


def iter_resume_files(root: Path, recursive: bool) -> Iterable[Path]:
    paths = root.rglob("*") if recursive else root.glob("*")
    for path in sorted(paths, key=lambda item: item.as_posix().casefold()):
        # The default llm_gen root contains catalogs/reports. A user-selected
        # category folder may legitimately contain resumes at its own root.
        is_default_root_artifact = (
            root.resolve() == DEFAULT_INPUT_DIR.resolve()
            and path.parent == root
            and path.name in ROOT_ARTIFACT_FILENAMES
        )
        if (
            path.is_file()
            and path.suffix.lower() in SUPPORTED_EXTENSIONS
            and not is_default_root_artifact
        ):
            yield path


def load_index_paths(root: Path, index_path: Path) -> list[Path]:
    """Use each index entry's primary resume path, omitting ambiguous alternatives."""
    payload = json.loads(index_path.read_text(encoding="utf-8"))
    paths: list[Path] = []
    for item in payload.get("positions", []):
        relative_path = item.get("resume_path")
        if isinstance(relative_path, str) and relative_path:
            paths.append(root / relative_path)
    return list(dict.fromkeys(paths))


def parse_directly(content: bytes, filename: str) -> dict[str, Any]:
    markdown = asyncio.run(convert_document(content, filename))
    parsed = parse_markdown_to_resume(markdown)
    return parsed.model_dump(mode="json")


def parse_via_api(content: bytes, filename: str, api_base_url: str, timeout: float) -> dict[str, Any]:
    content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    with httpx.Client(timeout=timeout) as client:
        response = client.post(
            f"{api_base_url.rstrip('/')}/api/v1/resume/parse",
            files={"file": (filename, content, content_type)},
        )
    if not response.is_success:
        try:
            detail = response.json().get("detail", response.text)
        except ValueError:
            detail = response.text
        raise RuntimeError(f"API {response.status_code}: {detail}")
    return response.json()


def make_report_path(report_dir: Path) -> Path:
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return report_dir / f"batch_resume_cache_{timestamp}.json"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input-dir", type=Path, default=DEFAULT_INPUT_DIR)
    parser.add_argument(
        "--index",
        type=Path,
        default=None,
        help="读取岗位简历索引，只处理其中每个岗位的主简历路径。",
    )
    parser.add_argument("--no-recursive", action="store_true")
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--force", action="store_true", help="即使已有解析缓存也重新解析。")
    parser.add_argument("--dry-run", action="store_true", help="只列出待处理文件，不写入缓存。")
    parser.add_argument("--mode", choices=("direct", "api"), default="direct")
    parser.add_argument("--api-base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--timeout", type=float, default=450.0)
    parser.add_argument("--pause-seconds", type=float, default=0.5)
    parser.add_argument("--report", type=Path, default=None)
    args = parser.parse_args()
    if args.limit is not None and args.limit <= 0:
        raise ValueError("--limit 必须为正整数")
    if args.pause_seconds < 0:
        raise ValueError("--pause-seconds 不能为负数")
    if not args.input_dir.is_dir():
        raise FileNotFoundError(f"简历目录不存在：{args.input_dir}")

    if args.index:
        if not args.index.is_file():
            raise FileNotFoundError(f"岗位简历索引不存在：{args.index}")
        files = load_index_paths(args.input_dir, args.index)
    else:
        files = list(iter_resume_files(args.input_dir, recursive=not args.no_recursive))
    files = [path for path in files if path.is_file()]
    if args.limit is not None:
        files = files[: args.limit]
    if not files:
        raise RuntimeError("未找到可处理的 PDF、Word 或 Markdown 简历文件。")

    report_path = args.report or make_report_path(DEFAULT_REPORT_DIR)
    report_items: list[dict[str, Any]] = []
    statistics = {"total": len(files), "parsed": 0, "cached": 0, "failed": 0, "dry_run": 0}
    for index, path in enumerate(files, start=1):
        relative_path = path.relative_to(args.input_dir).as_posix()
        try:
            content = path.read_bytes()
            if not content:
                raise ValueError("文件为空")
            cache_id = resume_cache_id(content)
            cached = load_parsed_resume(cache_id)
            item: dict[str, Any] = {
                "source_path": relative_path,
                "cache_id": cache_id,
                "source_bytes": len(content),
                "status": "",
            }
            if args.dry_run:
                item["status"] = "would_parse" if args.force or cached is None else "would_use_cache"
                statistics["dry_run"] += 1
            elif cached is not None and not args.force:
                # Still persist a source copy if this cache was created externally.
                register_resume_source(content, path.name)
                item["status"] = "cached"
                item["skill_count"] = len(cached.get("technical_skills", []))
                statistics["cached"] += 1
            else:
                cache_id = register_resume_source(content, path.name)
                parsed = (
                    parse_directly(content, path.name)
                    if args.mode == "direct"
                    else parse_via_api(content, path.name, args.api_base_url, args.timeout)
                )
                validated = ResumeData.model_validate(parsed).model_dump(mode="json")
                save_parsed_resume(cache_id, validated)
                item["status"] = "parsed"
                item["skill_count"] = len(validated.get("technical_skills", []))
                statistics["parsed"] += 1
            report_items.append(item)
        except Exception as exc:
            report_items.append(
                {
                    "source_path": relative_path,
                    "status": "failed",
                    "error": str(exc),
                }
            )
            statistics["failed"] += 1
        print(
            f"[{index}/{len(files)}] {relative_path}: {report_items[-1]['status']}",
            flush=True,
        )
        if index < len(files) and args.pause_seconds:
            time.sleep(args.pause_seconds)

    report = {
        "schema_version": "1.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "input_dir": str(args.input_dir),
        "mode": args.mode,
        "force": args.force,
        "dry_run": args.dry_run,
        "statistics": statistics,
        "items": report_items,
    }
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(f"完成：{statistics}。报告：{report_path}")
    if statistics["failed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
