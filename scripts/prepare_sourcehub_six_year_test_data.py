#!/usr/bin/env python3
"""Build six deterministic Source Hub JSONL uploads for 2021-2026 testing."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import date
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUT = (
    ROOT
    / "data/test_uploads/ai_jobs_2025_2026_5000"
    / "人工智能招聘跨年轻量测试_2025_2026_5000_candidates.jsonl"
)
DEFAULT_OUTPUT = ROOT / "data/test_uploads/sourcehub_synthetic_2021_2026"

YEAR_SIGNALS = {
    2021: "年度测试能力：Python、Java、TensorFlow、Hadoop。",
    2022: "年度测试能力：Python、Kubernetes、Spark、Flink。",
    2023: "年度测试能力：Python、大语言模型、向量数据库、云原生。",
    2024: "年度测试能力：Python、RAG、LangChain、知识图谱。",
    2025: "年度测试能力：Python、AI Agent、LangGraph、MCP。",
    2026: "年度测试能力：多模态大模型、智能体编排、边缘AI、MCP。",
}


def _digest(*values: object) -> str:
    return hashlib.sha256(
        "|".join(str(value) for value in values).encode("utf-8")
    ).hexdigest()


def _published_date(value: object, year: int, index: int) -> str:
    text = str(value or "")[:10]
    try:
        parsed = date.fromisoformat(text)
        day = min(parsed.day, 28)
        return date(year, parsed.month, day).isoformat()
    except ValueError:
        month = index % 12 + 1
        day = index % 27 + 1
        return date(year, month, day).isoformat()


def _numeric_or_none(value: object) -> object | None:
    if value is None:
        return None
    try:
        float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return value


def _sourcehub_record(template: dict[str, Any], year: int, index: int) -> dict[str, Any]:
    structured = template.get("structured_data") or {}
    location = str(template.get("location_raw") or "")
    city, _, district = location.partition("·")
    template_key = _digest(
        template.get("company_raw"),
        template.get("title_raw"),
        template.get("full_text"),
    )
    return {
        "source_job_id": f"synthetic-sourcehub-{year}-{index:04d}-{template_key[:12]}",
        "企业名称": f"合成测试·{template.get('company_raw') or '示例企业'}",
        "招聘岗位": str(template.get("title_raw") or "AI工程师"),
        "工作城市": city or "北京",
        "工作区域": district,
        "工作地点": location or "北京",
        "职位描述": (
            f"【合成测试数据·{year}】"
            f"{str(template.get('full_text') or '').strip()} {YEAR_SIGNALS[year]}"
        ),
        "招聘发布日期": _published_date(
            template.get("publish_time_raw"), year, index
        ),
        "招聘发布年份": year,
        "学历要求": structured.get("education") or "本科",
        "要求经验": structured.get("experience") or "3-5年",
        "招聘类别": structured.get("industry") or "人工智能",
        "初级分类": "人工智能",
        "最低月薪": _numeric_or_none(structured.get("min_salary")),
        "最高月薪": _numeric_or_none(structured.get("max_salary")),
        "来源": f"synthetic_sourcehub_{year}",
        "数据标记": "synthetic_test",
        "模板哈希": template_key,
    }


def build_yearly_records(
    templates: list[dict[str, Any]],
    *,
    years: Iterable[int],
    count_per_year: int,
) -> dict[int, list[dict[str, Any]]]:
    selected_years = list(years)
    if any(year not in YEAR_SIGNALS for year in selected_years):
        raise ValueError("years must be within 2021-2026")
    if count_per_year < 1:
        raise ValueError("count_per_year must be positive")
    required = len(selected_years) * count_per_year
    if len(templates) < required:
        raise ValueError(f"only {len(templates)} templates available; need {required}")
    ranked = sorted(
        templates,
        key=lambda item: _digest(
            "sourcehub-six-year-v1",
            item.get("source_job_id"),
            item.get("company_raw"),
            item.get("full_text"),
        ),
    )
    output: dict[int, list[dict[str, Any]]] = {}
    offset = 0
    for year in selected_years:
        chosen = ranked[offset : offset + count_per_year]
        output[year] = [
            _sourcehub_record(template, year, index)
            for index, template in enumerate(chosen, start=1)
        ]
        offset += count_per_year
    return output


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_bundle(
    output: Path,
    records_by_year: dict[int, list[dict[str, Any]]],
) -> dict[str, Any]:
    output.mkdir(parents=True, exist_ok=True)
    files: dict[str, dict[str, Any]] = {}
    for year, records in records_by_year.items():
        path = output / f"sourcehub_synthetic_jds_{year}_500.jsonl"
        with path.open("w", encoding="utf-8") as handle:
            for record in records:
                handle.write(json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n")
        files[str(year)] = {
            "file": path.name,
            "count": len(records),
            "sha256": _sha256(path),
        }
    manifest = {
        "schema_version": "1.0",
        "dataset_name": "Source Hub synthetic JD test data 2021-2026",
        "data_classification": "synthetic_test",
        "purpose": "Source Hub ingestion, normalization and graph scale testing",
        "total_count": sum(len(records) for records in records_by_year.values()),
        "year_distribution": {
            str(year): len(records) for year, records in records_by_year.items()
        },
        "files": files,
        "limitations": [
            "合成测试数据，不代表真实招聘市场统计。",
            "年度技能句用于验证趋势与图谱交互，不可作为研究结论。",
        ],
    }
    (output / "manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )
    return manifest


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--count-per-year", type=int, default=500)
    args = parser.parse_args()
    templates = [
        json.loads(line)
        for line in args.input.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    records = build_yearly_records(
        templates,
        years=range(2021, 2027),
        count_per_year=args.count_per_year,
    )
    print(
        json.dumps(
            write_bundle(args.output, records),
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
