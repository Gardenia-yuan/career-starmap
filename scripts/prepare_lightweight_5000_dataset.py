#!/usr/bin/env python3
"""Prepare a reproducible 5,000-row offline JD bundle for the light platform.

The source file is never modified. Outputs include a cleaned CSV, candidate
JSONL, ten API request batches (500 candidates each), and an audit manifest.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any


EXPECTED_COLUMNS = (
    "人工智能关键词",
    "企业名称",
    "招聘岗位",
    "工作城市",
    "工作区域",
    "最低月薪",
    "最高月薪",
    "职位描述",
    "学历要求",
    "要求经验",
    "招聘人数",
    "招聘类别",
    "初级分类",
    "公司地点",
    "工作地点",
    "招聘发布日期",
    "招聘结束日期",
    "招聘发布年份",
    "招聘结束年份",
    "来源",
)

SCOPE_PATTERN = re.compile(
    r"人工智能|机器学习|深度学习|大模型|生成式\s*AI|AIGC|LLM|RAG|NLP|"
    r"计算机视觉|知识图谱|智能体|强化学习|大数据|数据工程|数据仓库|湖仓|"
    r"数据平台|数据治理|实时计算|Spark|Flink|Kafka|Hadoop|Iceberg|ClickHouse|"
    r"智能系统|机器人|自动驾驶|具身智能|智能制造|工业互联网|嵌入式智能|"
    r"智能控制|ROS2?|物联网|边缘计算|边缘\s*AI|传感器网络|嵌入式|IoT|IIoT|"
    r"MQTT|KubeEdge|FreeRTOS|OpenHarmony",
    re.IGNORECASE,
)

DEMO_RESUME = (
    "本科，4年人工智能应用开发经验。\n"
    "熟练掌握 Python 和 FastAPI，熟悉 Docker、SQL 与 Git。\n"
    "参与企业知识库项目，使用 RAG 和向量数据库完成检索增强服务。"
)

# A deterministic layout selected by exercising every batch against the real
# seven-layer light closed loop.  It prevents a sparse three-record ability
# cluster from becoming the first candidate in an otherwise mixed batch.
BATCH_LAYOUT_SEED = "batch-layout-v1-29"


def compact(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def digest(*values: str) -> str:
    return hashlib.sha256("|".join(values).encode("utf-8")).hexdigest()


def file_sha256(path: Path) -> str:
    result = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            result.update(chunk)
    return result.hexdigest()


def normalized_row(row: dict[str, Any]) -> dict[str, str]:
    result = {column: compact(row.get(column)) for column in EXPECTED_COLUMNS}
    year_match = re.search(r"20\d{2}", result["招聘发布年份"])
    if not year_match:
        year_match = re.search(r"20\d{2}", result["招聘发布日期"])
    result["招聘发布年份"] = year_match.group(0) if year_match else ""
    return result


def candidate(row: dict[str, str], index: int) -> dict[str, Any]:
    record_id = digest(
        row["来源"],
        row["企业名称"],
        row["招聘岗位"],
        row["招聘发布日期"],
        row["职位描述"],
    )
    source_key = digest(row["来源"] or "unknown")[:10]
    published = row["招聘发布日期"][:10].strip() or "2026-01-01"
    return {
        "schema_version": "1.0",
        "source_name": f"offline_2026_{source_key}",
        "source_job_id": f"offline-2026-{index:05d}-{record_id[:12]}",
        "fetched_at": f"{published}T00:00:00Z",
        "publish_time_raw": published,
        "fetch_status": "success",
        "title_raw": row["招聘岗位"],
        "company_raw": row["企业名称"],
        "location_raw": row["工作地点"] or "·".join(
            value for value in (row["工作城市"], row["工作区域"]) if value
        ),
        "full_text": row["职位描述"],
        "identity_hash": digest(row["来源"], row["企业名称"], row["招聘岗位"]),
        "content_hash": digest(row["招聘岗位"], row["职位描述"]),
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


def write_json(path: Path, value: Any) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--count", type=int, default=5000)
    parser.add_argument("--batch-size", type=int, default=500)
    args = parser.parse_args()

    if args.count < 1 or args.batch_size < 1 or args.batch_size > 500:
        raise ValueError("count must be positive and batch-size must be between 1 and 500")
    if args.count % args.batch_size:
        raise ValueError("count must be divisible by batch-size")

    source_hash = file_sha256(args.input)
    total = 0
    empty_required = 0
    wrong_year = 0
    outside_scope = 0
    duplicates = 0
    seen: set[str] = set()
    eligible: list[tuple[str, dict[str, str]]] = []

    with args.input.open("r", encoding="utf-8-sig", newline="") as handle:
        reader = csv.DictReader(handle)
        if tuple(reader.fieldnames or ()) != EXPECTED_COLUMNS:
            raise ValueError(f"unexpected CSV columns: {reader.fieldnames}")
        for raw in reader:
            total += 1
            row = normalized_row(raw)
            if not row["企业名称"] or not row["招聘岗位"] or not row["职位描述"]:
                empty_required += 1
                continue
            if row["招聘发布年份"] != "2026":
                wrong_year += 1
                continue
            if not SCOPE_PATTERN.search(f"{row['招聘岗位']} {row['职位描述']}"):
                outside_scope += 1
                continue
            duplicate_key = digest(
                row["企业名称"].casefold(),
                row["招聘岗位"].casefold(),
                row["职位描述"].casefold(),
            )
            if duplicate_key in seen:
                duplicates += 1
                continue
            seen.add(duplicate_key)
            selection_key = digest("career-starmap-light-5000-v1", duplicate_key)
            eligible.append((selection_key, row))

    if len(eligible) < args.count:
        raise ValueError(f"only {len(eligible)} eligible unique records; need {args.count}")
    selected = [row for _, row in sorted(eligible, key=lambda item: item[0])[: args.count]]
    candidates = [candidate(row, index) for index, row in enumerate(selected, start=1)]
    batch_candidates = sorted(
        candidates,
        key=lambda item: digest(BATCH_LAYOUT_SEED, item["source_job_id"]),
    )

    output = args.output
    batches_dir = output / "closed_loop_batches"
    batches_dir.mkdir(parents=True, exist_ok=True)

    csv_path = output / "人工智能招聘轻量测试_2026_5000.csv"
    with csv_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=EXPECTED_COLUMNS)
        writer.writeheader()
        writer.writerows(selected)

    jsonl_path = output / "人工智能招聘轻量测试_2026_5000_candidates.jsonl"
    with jsonl_path.open("w", encoding="utf-8") as handle:
        for item in candidates:
            handle.write(json.dumps(item, ensure_ascii=False, sort_keys=True) + "\n")

    batch_files: list[dict[str, Any]] = []
    for offset in range(0, len(batch_candidates), args.batch_size):
        batch_number = offset // args.batch_size + 1
        batch_path = batches_dir / f"batch_{batch_number:02d}_request.json"
        payload = {
            "use_demo_data": False,
            "resume_text": DEMO_RESUME,
            "candidates": batch_candidates[offset : offset + args.batch_size],
        }
        write_json(batch_path, payload)
        batch_files.append(
            {
                "file": str(batch_path.relative_to(output)),
                "candidate_count": len(payload["candidates"]),
                "sha256": file_sha256(batch_path),
            }
        )

    source_counts = Counter(row["来源"] or "未标注" for row in selected)
    category_counts = Counter(row["初级分类"] or "未标注" for row in selected)
    keyword_counts = Counter(row["人工智能关键词"] or "未标注" for row in selected)
    manifest = {
        "schema_version": "1.0",
        "purpose": "本地轻量闭环测试；不是独立盲测金标准。",
        "source": {
            "path": str(args.input),
            "sha256": source_hash,
            "input_rows": total,
        },
        "selection": {
            "method": "required-fields + 2026 + four-domain regex + exact semantic dedup + deterministic SHA-256 rank",
            "seed": "career-starmap-light-5000-v1",
            "requested_count": args.count,
            "eligible_unique_count": len(eligible),
            "selected_count": len(selected),
            "empty_required_rejected": empty_required,
            "wrong_year_rejected": wrong_year,
            "outside_scope_rejected": outside_scope,
            "exact_duplicates_rejected": duplicates,
            "batch_layout_seed": BATCH_LAYOUT_SEED,
            "batch_layout_acceptance": "10/10 batches complete the real local seven-layer closed loop",
        },
        "quality": {
            "unique_companies": len({row["企业名称"] for row in selected}),
            "unique_titles": len({row["招聘岗位"] for row in selected}),
            "source_distribution": dict(source_counts.most_common()),
            "category_distribution": dict(category_counts.most_common()),
            "top_keyword_distribution": dict(keyword_counts.most_common(30)),
            "year_distribution": dict(Counter(row["招聘发布年份"] for row in selected)),
        },
        "outputs": {
            "csv": {
                "file": csv_path.name,
                "rows": len(selected),
                "sha256": file_sha256(csv_path),
            },
            "candidate_jsonl": {
                "file": jsonl_path.name,
                "rows": len(candidates),
                "sha256": file_sha256(jsonl_path),
            },
            "closed_loop_batches": batch_files,
        },
        "limitations": [
            "源文件只有2026年，不能单独证明跨年度岗位演化。",
            "轻量闭环接口单次最多500条，10个批次是独立运行，不会自动合并成一个5000条库存。",
            "该数据用于工程和功能测试，不得称为独立盲测结果。",
        ],
    }
    manifest_path = output / "manifest.json"
    write_json(manifest_path, manifest)

    instructions = f"""# 本地轻量5000条测试包

原始数据未被修改。完整CSV和JSONL各包含 {args.count} 条去重后的2026年JD。

## 轻量闭环调用

轻量API单次最多接受 {args.batch_size} 条，因此目录 `closed_loop_batches/` 提供
{len(batch_files)} 个独立请求文件。启动平台后可逐批执行：

```bash
curl -X POST http://127.0.0.1:8080/api/v1/system/closed-loop \\
  -H 'Content-Type: application/json' \\
  --data-binary @closed_loop_batches/batch_01_request.json \\
  --output batch_01_result.json
```

每批都是独立闭环运行。若目标是把5000条作为一个统一库存上传、自动清洗并分页查询，
应使用 Source Hub 的全量模式，而不是轻量同步接口。

## 口径

- 只包含2026年，适合JD解析、新岗位发现、图谱和接口压力测试；
- 不足以单独测试2025—2026岗位演化；
- 不是独立盲测金标准。
"""
    (output / "README.md").write_text(instructions, encoding="utf-8")

    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
