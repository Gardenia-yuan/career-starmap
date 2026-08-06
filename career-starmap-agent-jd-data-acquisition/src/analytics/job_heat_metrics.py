#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按标准岗位和年度计算招聘热度。

输出岗位年度数量、渗透率、增长率、企业/城市覆盖、连续增长窗口、
趋势斜率和 0-1 热度分。缺失的企业或城市字段不会被当作 0 分，
而是从当年有效评分维度中移除并重新归一化权重。
"""

from __future__ import annotations

import argparse
import csv
import json
import math
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple


SCRIPT_DIR = Path(__file__).resolve().parent
WORKSPACE_ROOT = SCRIPT_DIR.parents[1]
DEFAULT_INPUT = WORKSPACE_ROOT / "data" / "processed" / "sample_2022_2026" / "normalized_jds_2022_2026.json"
DEFAULT_OUTPUT = WORKSPACE_ROOT / "outputs" / "sample_2022_2026" / "job_heat"


@dataclass
class HeatConfig:
    low_confidence_job_jds: int = 3
    penetration_weight: float = 0.30
    growth_weight: float = 0.25
    company_weight: float = 0.20
    city_weight: float = 0.10
    continuity_weight: float = 0.15


def load_records(path: Path) -> List[Dict[str, Any]]:
    if path.suffix.lower() == ".jsonl":
        with path.open("r", encoding="utf-8") as handle:
            return [json.loads(line) for line in handle if line.strip()]
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return data
    if isinstance(data, dict) and isinstance(data.get("records"), list):
        return data["records"]
    raise ValueError(f"无法识别归一化数据结构：{path}")


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")


def csv_value(value: Any) -> Any:
    if isinstance(value, (list, tuple, set)):
        return "；".join(str(item) for item in value)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return "" if value is None else value


def write_csv(path: Path, rows: Sequence[Dict[str, Any]], fields: Sequence[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({field: csv_value(row.get(field)) for field in fields})


def record_year(record: Dict[str, Any]) -> Optional[int]:
    try:
        return int(record.get("year"))
    except (TypeError, ValueError):
        return None


def first_value(record: Dict[str, Any], names: Sequence[str]) -> str:
    for name in names:
        value = record.get(name)
        if value not in (None, ""):
            return str(value).strip()
    return ""


def safe_div(numerator: float, denominator: float) -> float:
    return numerator / denominator if denominator else 0.0


def linear_slope(values: Sequence[float]) -> float:
    if len(values) < 2:
        return 0.0
    center_x = (len(values) - 1) / 2.0
    center_y = sum(values) / len(values)
    numerator = sum((index - center_x) * (value - center_y) for index, value in enumerate(values))
    denominator = sum((index - center_x) ** 2 for index in range(len(values)))
    return numerator / denominator if denominator else 0.0


def continuous_growth(years: Sequence[int], penetrations: Dict[int, float], current_year: int) -> int:
    ordered = [year for year in years if year <= current_year]
    if len(ordered) < 2 or current_year not in penetrations:
        return 0
    count = 0
    for index in range(len(ordered) - 1, 0, -1):
        year = ordered[index]
        previous = ordered[index - 1]
        if year != previous + 1 or year not in penetrations or previous not in penetrations:
            break
        if penetrations[year] > penetrations[previous]:
            count += 1
        else:
            break
    return count


def calculate_job_heat(
    records: Sequence[Dict[str, Any]],
    config: HeatConfig,
    partial_years: Sequence[int] = (),
) -> Dict[str, Any]:
    usable = [record for record in records if record_year(record) is not None]
    years = sorted({record_year(record) for record in usable if record_year(record) is not None})
    year_totals = Counter(record_year(record) for record in usable)
    unmapped_by_year = Counter(
        record_year(record) for record in usable
        if record.get("job_is_pending")
        or not record.get("standard_job_id")
        or not record.get("standard_job_name")
    )
    grouped: Dict[Tuple[int, str, str], List[Dict[str, Any]]] = defaultdict(list)
    for record in usable:
        year = record_year(record)
        job_id = record.get("standard_job_id")
        job_name = record.get("standard_job_name")
        if year is not None and job_id and job_name and not record.get("job_is_pending"):
            grouped[(year, str(job_id), str(job_name))].append(record)

    base_rows: List[Dict[str, Any]] = []
    for (year, job_id, job_name), group in sorted(grouped.items()):
        companies = {
            first_value(record, ("company", "company_name", "企业名称"))
            for record in group
        } - {""}
        cities = {
            first_value(record, ("city", "work_city", "工作城市"))
            for record in group
        } - {""}
        base_rows.append({
            "year": year,
            "standard_job_id": job_id,
            "standard_job_name": job_name,
            "job_family": first_value(group[0], ("job_family",)),
            "year_total_jd": year_totals[year],
            "job_jd_count": len(group),
            "job_penetration": safe_div(len(group), year_totals[year]),
            "company_count": len(companies),
            "city_count": len(cities),
            "company_data_available": bool(companies),
            "city_data_available": bool(cities),
            "partial_year": year in set(partial_years),
        })

    job_rows: Dict[str, Dict[int, Dict[str, Any]]] = defaultdict(dict)
    for row in base_rows:
        job_rows[row["standard_job_id"]][row["year"]] = row

    for job_id, rows_by_year in job_rows.items():
        penetrations = {year: row["job_penetration"] for year, row in rows_by_year.items()}
        for year, row in rows_by_year.items():
            previous = rows_by_year.get(year - 1)
            comparable = bool(
                previous
                and not row["partial_year"]
                and not previous["partial_year"]
                and previous["job_penetration"] > 0
            )
            row["previous_year_penetration"] = previous["job_penetration"] if previous else None
            row["yoy_comparable"] = comparable
            row["yoy_growth_rate"] = (
                (row["job_penetration"] - previous["job_penetration"]) / previous["job_penetration"]
                if comparable and previous else None
            )
            row["continuous_growth_windows"] = continuous_growth(years, penetrations, year)

    by_year: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
    for row in base_rows:
        by_year[row["year"]].append(row)
    base_weights = {
        "penetration": config.penetration_weight,
        "growth": config.growth_weight,
        "company": config.company_weight,
        "city": config.city_weight,
        "continuity": config.continuity_weight,
    }
    for year, rows in by_year.items():
        max_penetration = max((row["job_penetration"] for row in rows), default=1.0)
        max_companies = max((row["company_count"] for row in rows), default=0)
        max_cities = max((row["city_count"] for row in rows), default=0)
        max_continuity = max((row["continuous_growth_windows"] for row in rows), default=0)
        for row in rows:
            components: Dict[str, float] = {
                "penetration": safe_div(row["job_penetration"], max_penetration),
                "continuity": safe_div(row["continuous_growth_windows"], max(max_continuity, 1)),
            }
            if row["yoy_growth_rate"] is not None:
                components["growth"] = 0.5 + 0.5 * math.tanh(float(row["yoy_growth_rate"]))
            if max_companies > 0 and row["company_data_available"]:
                components["company"] = safe_div(row["company_count"], max_companies)
            if max_cities > 0 and row["city_data_available"]:
                components["city"] = safe_div(row["city_count"], max_cities)
            denominator = sum(base_weights[name] for name in components)
            effective = {name: base_weights[name] / denominator for name in components}
            row["heat_components"] = {name: round(value, 6) for name, value in components.items()}
            row["effective_weights"] = {name: round(value, 6) for name, value in effective.items()}
            row["heat_score"] = round(sum(effective[name] * components[name] for name in components), 6)
            row["low_confidence"] = row["job_jd_count"] < config.low_confidence_job_jds

    annual_rows = sorted(base_rows, key=lambda row: (row["year"], -row["heat_score"], row["standard_job_name"]))
    summary_rows: List[Dict[str, Any]] = []
    for job_id, rows_by_year in sorted(job_rows.items()):
        ordered = [rows_by_year[year] for year in sorted(rows_by_year)]
        latest = ordered[-1]
        penetration_series = [rows_by_year.get(year, {}).get("job_penetration", 0.0) for year in years]
        peak = max(ordered, key=lambda row: row["heat_score"])
        summary_rows.append({
            "standard_job_id": job_id,
            "standard_job_name": latest["standard_job_name"],
            "job_family": latest["job_family"],
            "first_year": ordered[0]["year"],
            "latest_year": latest["year"],
            "support_year_count": len(ordered),
            "total_jd_count": sum(row["job_jd_count"] for row in ordered),
            "latest_jd_count": latest["job_jd_count"],
            "latest_penetration": round(latest["job_penetration"], 6),
            "latest_heat_score": latest["heat_score"],
            "peak_year": peak["year"],
            "peak_heat_score": peak["heat_score"],
            "penetration_trend_slope": round(linear_slope(penetration_series), 6),
            "latest_low_confidence": latest["low_confidence"],
            "latest_partial_year": latest["partial_year"],
        })
    summary_rows.sort(key=lambda row: (-row["latest_heat_score"], row["standard_job_name"]))
    return {
        "annual_rows": annual_rows,
        "summary_rows": summary_rows,
        "metadata": {
            "record_count": len(usable),
            "years": years,
            "year_totals": dict(year_totals),
            "unmapped_job_records": sum(unmapped_by_year.values()),
            "unmapped_job_records_by_year": dict(unmapped_by_year),
            "partial_years": sorted(set(partial_years)),
            "base_weights": base_weights,
            "config": asdict(config),
            "company_field_available": any(row["company_data_available"] for row in base_rows),
            "city_field_available": any(row["city_data_available"] for row in base_rows),
        },
    }


def result_readme(result: Dict[str, Any]) -> str:
    metadata = result["metadata"]
    return f"""# 标准岗位热度结果说明

- 输入 JD：{metadata['record_count']} 条
- 年份：{'、'.join(str(year) for year in metadata['years'])}
- 标准岗位年度记录：{len(result['annual_rows'])} 条
- 标准岗位汇总：{len(result['summary_rows'])} 个
- 未映射岗位 JD：{metadata['unmapped_job_records']} 条
- 不完整年度：{metadata['partial_years']}

热度分基于岗位渗透率、同比增长、企业覆盖、城市覆盖和连续增长。缺失字段会从有效维度中移除并重新归一化权重。小样本结果只用于验证算法，不作为正式市场热度结论。
"""


def run_pipeline(input_path: Path, output_dir: Path, config: HeatConfig, partial_years: Sequence[int]) -> Dict[str, Any]:
    result = calculate_job_heat(load_records(input_path), config, partial_years)
    output_dir.mkdir(parents=True, exist_ok=True)
    write_json(output_dir / "岗位热度年度指标.json", result["annual_rows"])
    write_json(output_dir / "岗位热度汇总.json", result["summary_rows"])
    write_json(output_dir / "运行元数据.json", result["metadata"])
    write_csv(output_dir / "岗位热度年度指标.csv", result["annual_rows"], [
        "year", "standard_job_id", "standard_job_name", "job_family", "year_total_jd",
        "job_jd_count", "job_penetration", "previous_year_penetration", "yoy_growth_rate",
        "yoy_comparable", "company_count", "city_count", "continuous_growth_windows",
        "heat_components", "effective_weights", "heat_score", "partial_year", "low_confidence",
    ])
    write_csv(output_dir / "岗位热度汇总.csv", result["summary_rows"], [
        "standard_job_id", "standard_job_name", "job_family", "first_year", "latest_year",
        "support_year_count", "total_jd_count", "latest_jd_count", "latest_penetration",
        "latest_heat_score", "peak_year", "peak_heat_score", "penetration_trend_slope",
        "latest_low_confidence", "latest_partial_year",
    ])
    (output_dir / "结果说明.md").write_text(result_readme(result), encoding="utf-8")
    return result


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="按标准岗位和年度计算招聘热度")
    parser.add_argument("--input", default=str(DEFAULT_INPUT), help="归一化 JD JSON 或 JSONL")
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT), help="输出目录")
    parser.add_argument("--partial-years", nargs="*", type=int, default=[], help="不完整年度，例如 2026")
    parser.add_argument("--low-confidence-job-jds", type=int, default=3)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    result = run_pipeline(
        Path(args.input),
        Path(args.output_dir),
        HeatConfig(low_confidence_job_jds=args.low_confidence_job_jds),
        args.partial_years,
    )
    print(json.dumps({
        "annual_rows": len(result["annual_rows"]),
        "job_count": len(result["summary_rows"]),
        "metadata": result["metadata"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
