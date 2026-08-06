#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""将归档的 2026 能力图谱 CSV 适配为项目统一的归一化 JD 结构。"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import math
import re
from collections import Counter
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Tuple


SCRIPT_DIR = Path(__file__).resolve().parent
WORKSPACE_ROOT = SCRIPT_DIR.parents[1]
try:
    from ..common.dictionary_paths import dictionary_paths
except ImportError:
    import sys
    sys.path.insert(0, str(WORKSPACE_ROOT / "src"))
    from common.dictionary_paths import dictionary_paths

PRODUCTION_DICTIONARIES = dictionary_paths("production")
DEFAULT_SOURCE = (
    WORKSPACE_ROOT / "archive" / "source_deliveries" / "legacy_2026"
    / "人工智能招聘大数据2026_能力图谱.csv"
)
DEFAULT_LABELS = (
    WORKSPACE_ROOT / "data" / "evaluation" / "development" / "legacy_2026_150.csv"
)
DEFAULT_POSITION_DICT = PRODUCTION_DICTIONARIES["position"]
DEFAULT_SKILL_DICT = PRODUCTION_DICTIONARIES["skill"]
DEFAULT_RESPONSIBILITY_DICT = PRODUCTION_DICTIONARIES["responsibility"]
DEFAULT_SCENARIO_DICT = PRODUCTION_DICTIONARIES["scenario"]
DEFAULT_OUTPUT = WORKSPACE_ROOT / "data" / "processed" / "full_2026"


def text(value: Any) -> str:
    if value is None:
        return ""
    value = str(value).strip()
    return "" if value.lower() == "nan" else value


def split_list(value: Any) -> List[str]:
    return [item.strip() for item in text(value).split(",") if item.strip()]


def stable_id(prefix: str, value: str, width: int = 12) -> str:
    digest = hashlib.sha1(value.encode("utf-8")).hexdigest()[:width].upper()
    return f"{prefix}_{digest}"


def load_json(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def load_csv(path: Path) -> List[Dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def write_jsonl(path: Path, rows: Sequence[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")


def csv_value(value: Any) -> Any:
    if isinstance(value, (list, tuple, set)):
        return "、".join(str(item) for item in value)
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


def normalized_key(value: str) -> str:
    return re.sub(r"[\s\-_/（）()【】\[\]·]+", "", value.lower())


class PositionMatcher:
    def __init__(self, data: Dict[str, Any]) -> None:
        standards = data.get("position_standard", {})
        self.standard_names = set(standards)
        self.exact: Dict[str, str] = {}
        aliases = []
        for standard, values in standards.items():
            for alias in [standard] + list(values):
                key = normalized_key(str(alias))
                if key:
                    self.exact.setdefault(key, standard)
                    aliases.append((key, standard))
        self.aliases = sorted(set(aliases), key=lambda item: (-len(item[0]), item[0]))

    def match(self, raw_title: str, supplied_standard: str) -> Dict[str, Any]:
        for source in (supplied_standard, raw_title):
            key = normalized_key(source)
            if key in self.exact:
                name = self.exact[key]
                return {"name": name, "confidence": 0.96, "pending": False, "method": "dictionary_exact"}
        for source in (supplied_standard, raw_title):
            key = normalized_key(source)
            for alias, standard in self.aliases:
                if len(alias) >= 3 and alias in key:
                    return {"name": standard, "confidence": 0.82, "pending": False, "method": "dictionary_substring"}
        fallback = supplied_standard or raw_title or "待归一化岗位"
        return {"name": fallback, "confidence": 0.62, "pending": True, "method": "source_fallback"}


def short_patterns(item: Dict[str, Any], id_field: str) -> Tuple[str, str, List[str]]:
    item_id = text(item.get(id_field))
    name = text(item.get("standard_name"))
    patterns = []
    for value in [name] + list(item.get("aliases") or []):
        value = text(value)
        if 2 <= len(value) <= 40:
            patterns.append(value)
    return item_id, name, sorted(set(patterns), key=lambda value: (-len(value), value))


def evidence_snippet(source: str, patterns: Iterable[str], radius: int = 100) -> Tuple[str, Optional[str]]:
    lower = source.lower()
    best: Optional[Tuple[int, str]] = None
    for pattern in patterns:
        index = lower.find(pattern.lower())
        if index >= 0 and (best is None or index < best[0]):
            best = (index, pattern)
    if best is None:
        return "", None
    start = max(0, best[0] - radius)
    end = min(len(source), best[0] + len(best[1]) + radius)
    return source[start:end].strip(), best[1]


def match_taxonomy(source: str, taxonomy: Sequence[Tuple[str, str, List[str]]], limit: int) -> List[Dict[str, Any]]:
    matches = []
    for item_id, name, patterns in taxonomy:
        snippet, matched = evidence_snippet(source, patterns)
        if matched:
            matches.append((source.lower().find(matched.lower()), {
                "id": item_id,
                "name": name,
                "evidence": snippet,
                "matched_alias": matched,
            }))
    matches.sort(key=lambda row: (row[0], row[1]["id"]))
    return [row for _, row in matches[:limit]]


def normalize_education(raw: str) -> Dict[str, Any]:
    levels = {"不限": 0, "高中": 1, "中专": 1, "大专": 2, "本科": 3, "硕士": 4, "博士": 5}
    matched = next((name for name in ("博士", "硕士", "本科", "大专", "中专", "高中", "不限") if name in raw), None)
    return {
        "raw_education": raw,
        "normalized_min_education": matched,
        "education_level": levels.get(matched) if matched else None,
        "confidence": 0.9 if matched else 0.0,
    }


def normalize_experience(raw: str) -> Dict[str, Any]:
    numbers = [int(item) for item in re.findall(r"\d+", raw)]
    minimum = numbers[0] if numbers else (0 if "不限" in raw or "应届" in raw else None)
    maximum = numbers[1] if len(numbers) > 1 else None
    return {
        "raw_experience": raw,
        "min_years": minimum,
        "max_years": maximum,
        "experience_type": "应届/不限" if minimum == 0 else "社会招聘",
        "confidence": 0.85 if minimum is not None else 0.0,
    }


def float_value(value: Any) -> Optional[float]:
    try:
        number = float(text(value))
        return None if math.isnan(number) else number
    except ValueError:
        return None


def build_records(
    source_rows: Sequence[Dict[str, str]],
    position_data: Dict[str, Any],
    skill_data: Dict[str, Any],
    responsibility_data: Dict[str, Any],
    scenario_data: Dict[str, Any],
) -> List[Dict[str, Any]]:
    position_matcher = PositionMatcher(position_data)
    skill_defs = skill_data.get("skills", {})
    synonyms = skill_data.get("skill_synonyms", {})
    skill_ids = {name: f"SKILL2026_{index:03d}" for index, name in enumerate(sorted(skill_defs), start=1)}
    responsibility_taxonomy = [
        short_patterns(item, "responsibility_id")
        for item in responsibility_data.get("responsibility_taxonomy", [])
    ]
    scenario_taxonomy = [
        short_patterns(item, "scenario_id")
        for item in scenario_data.get("scenario_dictionary", [])
    ]

    records = []
    source_hash_counts: Counter[str] = Counter()
    for index, row in enumerate(source_rows, start=1):
        raw_title = text(row.get("招聘岗位"))
        supplied_standard = text(row.get("标准化岗位"))
        company = text(row.get("企业名称"))
        cleaned_description = text(row.get("清洗后职位描述")) or text(row.get("职位描述"))
        source_key = "|".join([company, raw_title, cleaned_description])
        source_hash = hashlib.sha1((source_key or str(index)).encode("utf-8")).hexdigest()[:12].upper()
        source_hash_counts[source_hash] += 1
        jd_id = f"JD2026_{source_hash}_{source_hash_counts[source_hash]:02d}"
        job_match = position_matcher.match(raw_title, supplied_standard)

        skill_names = split_list(row.get("提取技能"))
        skill_levels = split_list(row.get("技能级别"))
        normalized_skills = []
        seen_skills = set()
        for skill_index, skill_name in enumerate(skill_names):
            if skill_name in seen_skills or skill_name not in skill_defs:
                continue
            seen_skills.add(skill_name)
            definition = skill_defs[skill_name]
            patterns = [skill_name] + list(synonyms.get(skill_name, []))
            snippet, matched = evidence_snippet(cleaned_description, patterns)
            level = skill_levels[skill_index] if skill_index < len(skill_levels) else ""
            normalized_skills.append({
                "raw_skill": skill_name,
                "skill_id": skill_ids[skill_name],
                "standard_name": skill_name,
                "category": definition.get("category"),
                "parent_skill": definition.get("layer"),
                "skill_level": level,
                "source_type": "required",
                "evidence": snippet or text(row.get("matching_support")),
                "confidence": 0.88 if matched else 0.70,
                "is_pending": False,
            })

        responsibility_matches = match_taxonomy(cleaned_description, responsibility_taxonomy, limit=12)
        normalized_responsibilities = [{
            "raw_responsibility": item["matched_alias"],
            "responsibility_id": item["id"],
            "standard_name": item["name"],
            "evidence": item["evidence"],
            "confidence": 0.78,
            "is_pending": False,
        } for item in responsibility_matches]

        scenario_source = " ".join([
            text(row.get("人工智能关键词")), raw_title, cleaned_description,
        ])
        scenario_matches = match_taxonomy(scenario_source, scenario_taxonomy, limit=5)
        normalized_scenarios = [{
            "raw_scenario": item["matched_alias"],
            "scenario_id": item["id"],
            "standard_name": item["name"],
            "evidence": item["evidence"],
            "confidence": 0.76,
            "is_pending": False,
        } for item in scenario_matches]

        records.append({
            "jd_id": jd_id,
            "source_record_hash": source_hash,
            "year": int(float(text(row.get("招聘发布年份")) or 2026)),
            "raw_job_title": raw_title,
            "company": company or None,
            "city": text(row.get("工作城市")) or None,
            "district": text(row.get("工作区域")) or None,
            "industry": text(row.get("招聘类别")) or None,
            "position_type": text(row.get("position_type")) or None,
            "standard_job_id": stable_id("JOB2026", job_match["name"], width=10),
            "standard_job_name": job_match["name"],
            "job_family": text(row.get("position_type")) or "其他",
            "job_normalization_confidence": job_match["confidence"],
            "job_normalization_method": job_match["method"],
            "job_is_pending": job_match["pending"],
            "normalized_education": normalize_education(text(row.get("学历要求"))),
            "normalized_experience": normalize_experience(text(row.get("要求经验"))),
            "salary_min": float_value(row.get("最低月薪")),
            "salary_max": float_value(row.get("最高月薪")),
            "salary_average": float_value(row.get("平均月薪")),
            "recruitment_count": float_value(row.get("招聘人数")),
            "source_platform": text(row.get("data_source")) or None,
            "data_quality": split_list(row.get("data_quality")),
            "cleaned_description": cleaned_description,
            "normalized_skills": normalized_skills,
            "unique_skill_ids": sorted(item["skill_id"] for item in normalized_skills),
            "unique_skill_names": [item["standard_name"] for item in normalized_skills],
            "normalized_responsibilities": normalized_responsibilities,
            "unique_responsibility_ids": sorted({item["responsibility_id"] for item in normalized_responsibilities}),
            "unique_responsibility_names": [item["standard_name"] for item in normalized_responsibilities],
            "normalized_scenarios": normalized_scenarios,
            "unique_scenario_ids": sorted({item["scenario_id"] for item in normalized_scenarios}),
            "unique_scenario_names": [item["standard_name"] for item in normalized_scenarios],
        })
    return records


def labeled_metrics(path: Path) -> Dict[str, Any]:
    if not path.exists():
        return {}
    rows = load_csv(path)
    position_correct = 0
    quality_correct = 0
    true_positive = false_positive = false_negative = 0
    for row in rows:
        position_correct += text(row.get("position_type")) == text(row.get("标注岗位类别"))
        predicted_good = "noise" not in split_list(row.get("data_quality"))
        actual_good = text(row.get("标注数据质量")) == "good"
        quality_correct += predicted_good == actual_good
        predicted = set(split_list(row.get("提取技能")))
        actual = set(split_list(row.get("标注技能标签")))
        true_positive += len(predicted & actual)
        false_positive += len(predicted - actual)
        false_negative += len(actual - predicted)
    precision = true_positive / max(true_positive + false_positive, 1)
    recall = true_positive / max(true_positive + false_negative, 1)
    return {
        "evaluation_scope": "仅比较标注CSV中预先存在的position_type/提取技能/data_quality列；不会重新运行当前冻结字典",
        "is_current_pipeline_evaluation": False,
        "labeled_row_count": len(rows),
        "position_type_accuracy": round(position_correct / max(len(rows), 1), 4),
        "data_quality_accuracy": round(quality_correct / max(len(rows), 1), 4),
        "skill_micro_precision": round(precision, 4),
        "skill_micro_recall": round(recall, 4),
        "skill_micro_f1": round(2 * precision * recall / max(precision + recall, 1e-12), 4),
    }


def build_audit(source_rows: Sequence[Dict[str, str]], records: Sequence[Dict[str, Any]], labels: Path) -> Dict[str, Any]:
    skill_counts = [len(record["unique_skill_ids"]) for record in records]
    return {
        "source_file": str(DEFAULT_SOURCE.resolve()),
        "source_row_count": len(source_rows),
        "normalized_record_count": len(records),
        "unique_jd_count": len({record["jd_id"] for record in records}),
        "skilled_jd_count": sum(bool(count) for count in skill_counts),
        "skill_occurrence_count": sum(skill_counts),
        "unique_skill_count": len({name for record in records for name in record["unique_skill_names"]}),
        "unique_standard_job_count": len({record["standard_job_name"] for record in records}),
        "pending_job_count": sum(bool(record["job_is_pending"]) for record in records),
        "responsibility_covered_jd_count": sum(bool(record["unique_responsibility_ids"]) for record in records),
        "scenario_covered_jd_count": sum(bool(record["unique_scenario_ids"]) for record in records),
        "company_count": len({record["company"] for record in records if record["company"]}),
        "city_count": len({record["city"] for record in records if record["city"]}),
        "quality_counts": dict(Counter(flag for record in records for flag in record["data_quality"])),
        "manual_label_metrics": labeled_metrics(labels),
        "known_limitations": [
            "2026 文件夹仅含单年度数据，不能计算同比增长或既有岗位跨年变化。",
            "超过一半 JD 没有抽取技能，技能图只使用带至少一个技能的记录。",
            "职责和场景由现有小样本词典规则回填，需要继续用人工标注校准。",
            "同窗口已有岗位基线会标记 baseline_fallback_used，不能当作历史基线。",
        ],
    }


def export_long_tables(records: Sequence[Dict[str, Any]], output_dir: Path) -> None:
    jobs = []
    skills = []
    responsibilities = []
    scenarios = []
    for record in records:
        base = {
            "jd_id": record["jd_id"], "year": record["year"],
            "raw_job_title": record["raw_job_title"],
            "standard_job_id": record["standard_job_id"],
            "standard_job_name": record["standard_job_name"],
            "company": record["company"], "city": record["city"],
        }
        jobs.append({**base, "skill_count": len(record["unique_skill_ids"]), "responsibility_count": len(record["unique_responsibility_ids"])})
        skills.extend({**base, **item} for item in record["normalized_skills"])
        responsibilities.extend({**base, **item} for item in record["normalized_responsibilities"])
        scenarios.extend({**base, **item} for item in record["normalized_scenarios"])
    write_csv(output_dir / "normalized_job_records.csv", jobs, [
        "jd_id", "year", "raw_job_title", "standard_job_id", "standard_job_name", "company", "city", "skill_count", "responsibility_count",
    ])
    write_csv(output_dir / "normalized_skill_occurrences.csv", skills, [
        "jd_id", "year", "raw_job_title", "standard_job_id", "standard_job_name", "company", "city",
        "raw_skill", "skill_id", "standard_name", "category", "parent_skill", "skill_level", "evidence", "confidence",
    ])
    write_csv(output_dir / "normalized_responsibility_occurrences.csv", responsibilities, [
        "jd_id", "year", "raw_job_title", "standard_job_id", "standard_job_name", "company", "city",
        "raw_responsibility", "responsibility_id", "standard_name", "evidence", "confidence",
    ])
    write_csv(output_dir / "normalized_scenario_occurrences.csv", scenarios, [
        "jd_id", "year", "raw_job_title", "standard_job_id", "standard_job_name", "company", "city",
        "raw_scenario", "scenario_id", "standard_name", "evidence", "confidence",
    ])


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="准备 2026 全量单窗口归一化数据")
    parser.add_argument("--source", default=str(DEFAULT_SOURCE))
    parser.add_argument("--labels", default=str(DEFAULT_LABELS))
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT))
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    source_path = Path(args.source)
    output_dir = Path(args.output_dir)
    source_rows = load_csv(source_path)
    records = build_records(
        source_rows,
        load_json(DEFAULT_POSITION_DICT),
        load_json(DEFAULT_SKILL_DICT),
        load_json(DEFAULT_RESPONSIBILITY_DICT),
        load_json(DEFAULT_SCENARIO_DICT),
    )
    output_dir.mkdir(parents=True, exist_ok=True)
    write_json(output_dir / "normalized_jds_2026.json", {"records": records})
    write_jsonl(output_dir / "normalized_jds_2026.jsonl", records)
    export_long_tables(records, output_dir)
    audit = build_audit(source_rows, records, Path(args.labels))
    audit["source_file"] = str(source_path.resolve())
    write_json(output_dir / "data_quality_report.json", audit)
    print(json.dumps(audit, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
