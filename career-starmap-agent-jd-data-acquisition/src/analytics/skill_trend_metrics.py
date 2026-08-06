#!/usr/bin/env python3
# -*- coding: utf-8 -*-
r"""
基于归一化 JD 计算年度技能指标和技能组合指标。

前置步骤：
  .\.venv\Scripts\python.exe src\preprocessing\normalize_sample_jd.py

再运行：
  .\.venv\Scripts\python.exe src\analytics\skill_trend_metrics.py

核心指标：
  1. 年度出现 JD 数：某技能在某年出现过的 JD 数，按 JD 去重。
  2. 年度渗透率：包含该技能的 JD 数 / 当年 JD 总数。
  3. 同比增长率：默认按年度渗透率计算，即 (今年渗透率 - 去年渗透率) / 去年渗透率。
     若去年渗透率为 0，则输出 null，避免人为制造无穷大。
  4. 连续增长年数：按年度渗透率逐年比较，统计连续同比增长步数；同时输出 latest 和 max 两个口径。
  5. 岗位覆盖数：出现该技能的标准岗位数，按 standard_job_id 去重。
  6. 技能组合增长率：默认统计两两技能共现组合，同样计算年度 JD 数、渗透率和同比增长率。
"""

from __future__ import annotations

import argparse
import csv
import itertools
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Set, Tuple


def load_json(path: Path) -> Any:
    with path.open("r", encoding="utf-8") as f:
        return json.load(f)


def dump_json(obj: Any, path: Path) -> None:
    with path.open("w", encoding="utf-8") as f:
        json.dump(obj, f, ensure_ascii=False, indent=2)


def write_csv(path: Path, rows: List[Dict[str, Any]], fieldnames: List[str]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            cleaned = {}
            for k in fieldnames:
                v = row.get(k, "")
                if isinstance(v, (list, tuple, set)):
                    v = "|".join(str(x) for x in v)
                elif v is None:
                    v = ""
                cleaned[k] = v
            writer.writerow(cleaned)


def safe_div(num: float, den: float) -> Optional[float]:
    if den == 0:
        return None
    return num / den


def rate_growth(curr: Optional[float], prev: Optional[float]) -> Optional[float]:
    if curr is None or prev is None or prev == 0:
        return None
    return (curr - prev) / prev


def round_or_none(x: Optional[float], ndigits: int = 6) -> Optional[float]:
    if x is None:
        return None
    return round(float(x), ndigits)


def load_records(path: Path) -> List[Dict[str, Any]]:
    if path.suffix.lower() == ".jsonl":
        records: List[Dict[str, Any]] = []
        with path.open("r", encoding="utf-8") as handle:
            for line_no, line in enumerate(handle, start=1):
                if not line.strip():
                    continue
                try:
                    row = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ValueError(f"{path} 第 {line_no} 行不是合法 JSON") from exc
                if isinstance(row, dict):
                    records.append(row)
        return records
    data = load_json(path)
    if isinstance(data, dict):
        return data.get("records", [])
    if isinstance(data, list):
        return data
    raise ValueError(f"无法识别的归一化文件结构：{path}")


def continuous_growth(values: List[float]) -> Tuple[int, int]:
    """
    返回：
      latest_streak: 截至最后一个年份的连续增长步数
      max_streak: 全时间段内最大连续增长步数
    示例：2022-2026 共 5 年，若 2023、2024、2025 连续高于上一年，但 2026 不增长，latest=0, max=3。
    """
    latest = 0
    max_streak = 0
    cur = 0
    for i in range(1, len(values)):
        if values[i] > values[i - 1]:
            cur += 1
        else:
            cur = 0
        max_streak = max(max_streak, cur)
    latest = cur if values else 0
    return latest, max_streak


def first_nonzero_year(years: List[int], vals: List[float]) -> Optional[int]:
    for y, v in zip(years, vals):
        if v > 0:
            return y
    return None


def get_skill_info(records: List[Dict[str, Any]]) -> Dict[str, Dict[str, Any]]:
    info: Dict[str, Dict[str, Any]] = {}
    for r in records:
        for s in r.get("normalized_skills", []) or []:
            sid = s.get("skill_id")
            if not sid:
                continue
            info.setdefault(sid, {
                "skill_id": sid,
                "skill_name": s.get("standard_name"),
                "category": s.get("category"),
                "parent_skill": s.get("parent_skill"),
            })
            # 若第一次取到的信息不完整，用后续信息补全
            if not info[sid].get("skill_name") and s.get("standard_name"):
                info[sid]["skill_name"] = s.get("standard_name")
            if not info[sid].get("category") and s.get("category"):
                info[sid]["category"] = s.get("category")
    return info


def calculate_skill_metrics(records: List[Dict[str, Any]]) -> Dict[str, Any]:
    years = sorted({int(r["year"]) for r in records if r.get("year") is not None})
    year_totals = Counter(int(r["year"]) for r in records if r.get("year") is not None)
    skill_info = get_skill_info(records)

    skill_year_jds: Dict[str, Dict[int, Set[str]]] = defaultdict(lambda: defaultdict(set))
    skill_jobs: Dict[str, Set[str]] = defaultdict(set)
    skill_job_names: Dict[str, Set[str]] = defaultdict(set)

    for r in records:
        jd_id = str(r.get("jd_id"))
        year = int(r.get("year")) if r.get("year") is not None else None
        if year is None:
            continue
        job_id = r.get("standard_job_id")
        job_name = r.get("standard_job_name")
        for sid in set(r.get("unique_skill_ids", []) or []):
            skill_year_jds[sid][year].add(jd_id)
            if job_id:
                skill_jobs[sid].add(job_id)
            if job_name:
                skill_job_names[sid].add(job_name)

    annual_rows: List[Dict[str, Any]] = []
    summary_rows: List[Dict[str, Any]] = []

    all_skill_ids = sorted(skill_year_jds.keys())
    for sid in all_skill_ids:
        info = skill_info.get(sid, {"skill_id": sid, "skill_name": sid, "category": None, "parent_skill": None})
        penetrations: List[float] = []
        counts: List[int] = []
        for y in years:
            cnt = len(skill_year_jds[sid].get(y, set()))
            total = year_totals[y]
            pen = cnt / total if total else 0.0
            counts.append(cnt)
            penetrations.append(pen)

        latest_streak, max_streak = continuous_growth(penetrations)
        job_coverage_count = len(skill_jobs.get(sid, set()))
        job_names = sorted(skill_job_names.get(sid, set()))

        prev_pen = None
        prev_cnt = None
        for y, cnt, pen in zip(years, counts, penetrations):
            annual_rows.append({
                "skill_id": sid,
                "skill_name": info.get("skill_name"),
                "category": info.get("category"),
                "parent_skill": info.get("parent_skill"),
                "year": y,
                "year_total_jd": year_totals[y],
                "annual_jd_count": cnt,
                "annual_penetration": round_or_none(pen),
                "prev_year_jd_count": prev_cnt,
                "prev_year_penetration": round_or_none(prev_pen),
                "yoy_growth_rate": round_or_none(rate_growth(pen, prev_pen)),
                "yoy_jd_count_diff": None if prev_cnt is None else cnt - prev_cnt,
                "job_coverage_count": job_coverage_count,
                "job_coverage_names": job_names,
                "latest_continuous_growth_years": latest_streak,
                "max_continuous_growth_years": max_streak,
            })
            prev_pen = pen
            prev_cnt = cnt

        first_pen = penetrations[0] if penetrations else 0.0
        latest_pen = penetrations[-1] if penetrations else 0.0
        summary_rows.append({
            "skill_id": sid,
            "skill_name": info.get("skill_name"),
            "category": info.get("category"),
            "parent_skill": info.get("parent_skill"),
            "total_jd_count": len(set().union(*skill_year_jds[sid].values())) if skill_year_jds[sid] else 0,
            "first_year": years[0] if years else None,
            "latest_year": years[-1] if years else None,
            "first_year_jd_count": counts[0] if counts else 0,
            "latest_year_jd_count": counts[-1] if counts else 0,
            "first_year_penetration": round_or_none(first_pen),
            "latest_year_penetration": round_or_none(latest_pen),
            "overall_penetration_growth_rate": round_or_none(rate_growth(latest_pen, first_pen)),
            "latest_yoy_growth_rate": round_or_none(rate_growth(penetrations[-1], penetrations[-2])) if len(penetrations) >= 2 else None,
            "latest_continuous_growth_years": latest_streak,
            "max_continuous_growth_years": max_streak,
            "job_coverage_count": job_coverage_count,
            "job_coverage_names": job_names,
            "first_nonzero_year": first_nonzero_year(years, penetrations),
        })

    year_total_rows = [{"year": y, "total_jd": year_totals[y]} for y in years]
    return {
        "years": years,
        "year_totals": year_total_rows,
        "skill_annual_metrics": annual_rows,
        "skill_summary_metrics": summary_rows,
    }


def calculate_skill_combo_metrics(
    records: List[Dict[str, Any]],
    combo_size: int = 2,
    min_combo_jd_count: int = 2,
    max_skills_per_jd: int = 80,
) -> Dict[str, Any]:
    if combo_size < 2:
        raise ValueError("combo_size 必须 >= 2")

    years = sorted({int(r["year"]) for r in records if r.get("year") is not None})
    year_totals = Counter(int(r["year"]) for r in records if r.get("year") is not None)
    skill_info = get_skill_info(records)

    combo_year_jds: Dict[Tuple[str, ...], Dict[int, Set[str]]] = defaultdict(lambda: defaultdict(set))
    combo_jobs: Dict[Tuple[str, ...], Set[str]] = defaultdict(set)
    combo_job_names: Dict[Tuple[str, ...], Set[str]] = defaultdict(set)

    skipped_jds = 0
    for r in records:
        jd_id = str(r.get("jd_id"))
        year = int(r.get("year")) if r.get("year") is not None else None
        if year is None:
            continue
        skill_ids = sorted(set(s for s in (r.get("unique_skill_ids", []) or []) if s))
        if len(skill_ids) < combo_size:
            continue
        if len(skill_ids) > max_skills_per_jd:
            # 极端 JD 技能过多时，组合数量会爆炸。默认跳过并记录。
            skipped_jds += 1
            continue
        for combo in itertools.combinations(skill_ids, combo_size):
            combo_year_jds[combo][year].add(jd_id)
            if r.get("standard_job_id"):
                combo_jobs[combo].add(r.get("standard_job_id"))
            if r.get("standard_job_name"):
                combo_job_names[combo].add(r.get("standard_job_name"))

    def combo_names(combo: Tuple[str, ...]) -> List[str]:
        return [skill_info.get(sid, {}).get("skill_name") or sid for sid in combo]

    annual_rows: List[Dict[str, Any]] = []
    summary_rows: List[Dict[str, Any]] = []

    # 只保留全周期出现 JD 数达到阈值的组合
    qualified_combos = []
    for combo, year_map in combo_year_jds.items():
        all_jds = set().union(*year_map.values()) if year_map else set()
        if len(all_jds) >= min_combo_jd_count:
            qualified_combos.append(combo)
    qualified_combos.sort(key=lambda c: (-len(set().union(*combo_year_jds[c].values())), combo_names(c)))

    for combo in qualified_combos:
        names = combo_names(combo)
        combo_id = "+".join(combo)
        combo_name = " + ".join(names)
        penetrations: List[float] = []
        counts: List[int] = []
        for y in years:
            cnt = len(combo_year_jds[combo].get(y, set()))
            total = year_totals[y]
            pen = cnt / total if total else 0.0
            counts.append(cnt)
            penetrations.append(pen)

        latest_streak, max_streak = continuous_growth(penetrations)
        job_names = sorted(combo_job_names.get(combo, set()))
        prev_pen = None
        prev_cnt = None
        for y, cnt, pen in zip(years, counts, penetrations):
            annual_rows.append({
                "combo_id": combo_id,
                "combo_name": combo_name,
                "skill_ids": list(combo),
                "skill_names": names,
                "year": y,
                "year_total_jd": year_totals[y],
                "annual_jd_count": cnt,
                "annual_penetration": round_or_none(pen),
                "prev_year_jd_count": prev_cnt,
                "prev_year_penetration": round_or_none(prev_pen),
                "yoy_growth_rate": round_or_none(rate_growth(pen, prev_pen)),
                "yoy_jd_count_diff": None if prev_cnt is None else cnt - prev_cnt,
                "job_coverage_count": len(combo_jobs.get(combo, set())),
                "job_coverage_names": job_names,
                "latest_continuous_growth_years": latest_streak,
                "max_continuous_growth_years": max_streak,
            })
            prev_pen = pen
            prev_cnt = cnt

        first_pen = penetrations[0] if penetrations else 0.0
        latest_pen = penetrations[-1] if penetrations else 0.0
        summary_rows.append({
            "combo_id": combo_id,
            "combo_name": combo_name,
            "skill_ids": list(combo),
            "skill_names": names,
            "total_jd_count": len(set().union(*combo_year_jds[combo].values())) if combo_year_jds[combo] else 0,
            "first_year": years[0] if years else None,
            "latest_year": years[-1] if years else None,
            "first_year_jd_count": counts[0] if counts else 0,
            "latest_year_jd_count": counts[-1] if counts else 0,
            "first_year_penetration": round_or_none(first_pen),
            "latest_year_penetration": round_or_none(latest_pen),
            "overall_penetration_growth_rate": round_or_none(rate_growth(latest_pen, first_pen)),
            "latest_yoy_growth_rate": round_or_none(rate_growth(penetrations[-1], penetrations[-2])) if len(penetrations) >= 2 else None,
            "latest_continuous_growth_years": latest_streak,
            "max_continuous_growth_years": max_streak,
            "job_coverage_count": len(combo_jobs.get(combo, set())),
            "job_coverage_names": job_names,
            "first_nonzero_year": first_nonzero_year(years, penetrations),
        })

    return {
        "combo_size": combo_size,
        "min_combo_jd_count": min_combo_jd_count,
        "skipped_jds_due_to_too_many_skills": skipped_jds,
        "skill_combo_annual_metrics": annual_rows,
        "skill_combo_summary_metrics": summary_rows,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="计算 JD 技能年度指标和技能组合增长指标")
    script_dir = Path(__file__).resolve().parent
    workspace_root = script_dir.parents[1]
    parser.add_argument("--normalized-file", default=str(workspace_root / "data" / "processed" / "sample_2022_2026" / "normalized_jds_2022_2026.json"), help="归一化 JD JSON 文件")
    parser.add_argument("--out-dir", default=str(workspace_root / "outputs" / "sample_2022_2026" / "skill_trends"), help="指标输出目录")
    parser.add_argument("--combo-size", type=int, default=2, help="技能组合大小，默认 2 表示两两组合")
    parser.add_argument("--min-combo-jd-count", type=int, default=2, help="组合全周期至少出现多少 JD 才输出，默认 2")
    parser.add_argument("--max-skills-per-jd", type=int, default=80, help="单条 JD 技能数超过该值时跳过组合生成，防止组合爆炸")
    args = parser.parse_args()

    normalized_path = Path(args.normalized_file).resolve()
    out_dir = Path(args.out_dir).resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    records = load_records(normalized_path)
    skill_metrics = calculate_skill_metrics(records)
    combo_metrics = calculate_skill_combo_metrics(
        records,
        combo_size=args.combo_size,
        min_combo_jd_count=args.min_combo_jd_count,
        max_skills_per_jd=args.max_skills_per_jd,
    )

    all_metrics = {
        "metadata": {
            "normalized_file": str(normalized_path),
            "record_count": len(records),
            "years": skill_metrics["years"],
            "yoy_growth_rate_definition": "年度渗透率同比增长率=(今年渗透率-去年渗透率)/去年渗透率；去年为0时输出null",
            "continuous_growth_years_definition": "按年度渗透率逐年比较得到的连续同比增长步数",
            "combo_size": args.combo_size,
            "min_combo_jd_count": args.min_combo_jd_count,
        },
        **skill_metrics,
        **combo_metrics,
    }
    dump_json(all_metrics, out_dir / "jd_skill_metrics_2022_2026.json")

    write_csv(out_dir / "year_totals.csv", skill_metrics["year_totals"], ["year", "total_jd"])
    write_csv(out_dir / "skill_annual_metrics.csv", skill_metrics["skill_annual_metrics"], [
        "skill_id", "skill_name", "category", "parent_skill", "year", "year_total_jd",
        "annual_jd_count", "annual_penetration", "prev_year_jd_count", "prev_year_penetration",
        "yoy_growth_rate", "yoy_jd_count_diff", "job_coverage_count", "job_coverage_names",
        "latest_continuous_growth_years", "max_continuous_growth_years",
    ])
    write_csv(out_dir / "skill_summary_metrics.csv", skill_metrics["skill_summary_metrics"], [
        "skill_id", "skill_name", "category", "parent_skill", "total_jd_count", "first_year", "latest_year",
        "first_year_jd_count", "latest_year_jd_count", "first_year_penetration", "latest_year_penetration",
        "overall_penetration_growth_rate", "latest_yoy_growth_rate", "latest_continuous_growth_years",
        "max_continuous_growth_years", "job_coverage_count", "job_coverage_names", "first_nonzero_year",
    ])
    write_csv(out_dir / "skill_combo_annual_metrics.csv", combo_metrics["skill_combo_annual_metrics"], [
        "combo_id", "combo_name", "skill_ids", "skill_names", "year", "year_total_jd", "annual_jd_count",
        "annual_penetration", "prev_year_jd_count", "prev_year_penetration", "yoy_growth_rate",
        "yoy_jd_count_diff", "job_coverage_count", "job_coverage_names",
        "latest_continuous_growth_years", "max_continuous_growth_years",
    ])
    write_csv(out_dir / "skill_combo_summary_metrics.csv", combo_metrics["skill_combo_summary_metrics"], [
        "combo_id", "combo_name", "skill_ids", "skill_names", "total_jd_count", "first_year", "latest_year",
        "first_year_jd_count", "latest_year_jd_count", "first_year_penetration", "latest_year_penetration",
        "overall_penetration_growth_rate", "latest_yoy_growth_rate", "latest_continuous_growth_years",
        "max_continuous_growth_years", "job_coverage_count", "job_coverage_names", "first_nonzero_year",
    ])

    print(f"完成指标计算：{len(records)} 条 JD")
    print(f"技能年度指标：{len(skill_metrics['skill_annual_metrics'])} 行")
    print(f"技能组合年度指标：{len(combo_metrics['skill_combo_annual_metrics'])} 行")
    print(f"输出目录：{out_dir}")


if __name__ == "__main__":
    main()
