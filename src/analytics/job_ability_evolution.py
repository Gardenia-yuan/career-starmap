#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从归一化 JD 自动识别既有岗位的技能和职责变化。

算法不使用硬编码岗位名单。每个标准岗位以目标年份为当前窗口，使用此前
最近若干个有样本的年份构造历史基线，输出新增候选、增强、弱化、删除候选、
持续核心和技能替代候选，并绑定 JD 原文证据。
"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple


SCRIPT_DIR = Path(__file__).resolve().parent
WORKSPACE_ROOT = SCRIPT_DIR.parents[1]
sys.path.append(str(WORKSPACE_ROOT / "src"))
from common.data_isolation import assert_allowed_path  # noqa: E402
from discovery.phase5_5_existing_role_semantic import (  # noqa: E402
    build_existing_role_semantic_trace,
)
DEFAULT_INPUT = WORKSPACE_ROOT / "data" / "processed" / "sample_2022_2026" / "normalized_jds_2022_2026.json"
DEFAULT_OUTPUT = WORKSPACE_ROOT / "outputs" / "sample_2022_2026" / "job_evolution"

LOW_SIGNAL_SKILLS = {
    "Office", "沟通", "管理", "团队协作", "客户服务", "营销", "销售", "金融", "医疗", "保险",
}


@dataclass
class EvolutionConfig:
    baseline_windows: int = 2
    min_current_job_jds: int = 2
    min_baseline_job_jds: int = 3
    added_current_frequency: float = 0.25
    added_historical_frequency: float = 0.05
    enhanced_min_frequency: float = 0.25
    enhanced_ratio: float = 1.50
    weakened_ratio: float = 0.50
    min_frequency_difference: float = 0.15
    deleted_historical_frequency: float = 0.30
    stable_core_frequency: float = 0.30
    min_replacement_current_job_jds: int = 5
    min_replacement_baseline_job_jds: int = 5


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


def duplicate_aware_records(records: Sequence[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
    """Use one deterministic JD unit per upstream duplicate cluster in evolution statistics."""
    grouped: Dict[str, List[Tuple[int, Dict[str, Any]]]] = defaultdict(list)
    for index, record in enumerate(records):
        cluster = str(record.get("duplicate_cluster_id") or record.get("content_hash") or record.get("jd_id") or f"row_{index}")
        # Cross-year reposts contribute once in each year, never once globally.
        grouped[f"{record_year(record)}:{cluster}"].append((index, record))
    units = []
    for cluster, members in sorted(grouped.items()):
        members.sort(key=lambda item: (str(item[1].get("source_version_id") or ""), str(item[1].get("jd_id") or ""), item[0]))
        unit = dict(members[0][1])
        unit["duplicate_member_count"] = len(members)
        unit["duplicate_cluster_id"] = cluster
        units.append(unit)
    return units, {
        "raw_record_count": len(records),
        "independent_jd_unit_count": len(units),
        "duplicate_rows_excluded_from_statistics": len(records) - len(units),
    }


def item_list(record: Dict[str, Any], item_type: str) -> List[Dict[str, Any]]:
    key = "normalized_skills" if item_type == "技能" else "normalized_responsibilities"
    id_key = "skill_id" if item_type == "技能" else "responsibility_id"
    seen: Set[str] = set()
    result = []
    for item in record.get(key) or []:
        item_id = str(item.get(id_key) or "")
        if not item_id or item_id in seen:
            continue
        seen.add(item_id)
        result.append(item)
    return result


def item_id(item: Dict[str, Any], item_type: str) -> str:
    return str(item.get("skill_id" if item_type == "技能" else "responsibility_id") or "")


def build_item_metadata(records: Sequence[Dict[str, Any]]) -> Dict[Tuple[str, str], Dict[str, Any]]:
    metadata: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for record in records:
        for item_type in ("技能", "职责"):
            for item in item_list(record, item_type):
                current_id = item_id(item, item_type)
                metadata[(item_type, current_id)] = {
                    "item_name": str(item.get("standard_name") or current_id),
                    "category": str(item.get("category") or ""),
                    "parent_skill": str(item.get("parent_skill") or ""),
                }
    return metadata


def aggregate_items(records: Sequence[Dict[str, Any]], item_type: str) -> Tuple[Counter[str], Dict[str, float], Dict[str, Set[str]]]:
    counts: Counter[str] = Counter()
    confidence_sum: Counter[str] = Counter()
    companies: Dict[str, Set[str]] = defaultdict(set)
    for record in records:
        company = str(record.get("company") or "").strip()
        for item in item_list(record, item_type):
            current_id = item_id(item, item_type)
            counts[current_id] += 1
            try:
                confidence_sum[current_id] += float(item.get("confidence"))
            except (TypeError, ValueError):
                confidence_sum[current_id] += 0.5
            if company:
                companies[current_id].add(company)
    average_confidence = {
        current_id: confidence_sum[current_id] / count
        for current_id, count in counts.items()
    }
    return counts, average_confidence, companies


def global_idf(records: Sequence[Dict[str, Any]], item_type: str) -> Dict[str, float]:
    frequency: Counter[str] = Counter()
    for record in records:
        frequency.update({item_id(item, item_type) for item in item_list(record, item_type)})
    total = max(len(records), 1)
    return {
        current_id: math.log((total + 1) / (count + 1)) + 1.0
        for current_id, count in frequency.items()
    }


def extract_evidence(
    records: Sequence[Dict[str, Any]],
    item_type: str,
    target_item_id: str,
    limit: int = 3,
) -> List[Dict[str, Any]]:
    evidence = []
    for record in sorted(records, key=lambda row: (-(record_year(row) or 0), str(row.get("jd_id")))):
        for item in item_list(record, item_type):
            if item_id(item, item_type) != target_item_id or not item.get("evidence"):
                continue
            evidence.append({
                "jd_id": str(record.get("jd_id") or ""),
                "year": record_year(record),
                "raw_job_title": str(record.get("raw_job_title") or ""),
                "evidence_text": str(item.get("evidence") or ""),
                "extraction_confidence": item.get("confidence"),
                "source_names": sorted({
                    str(source.get("source_name") or "")
                    for source in record.get("source_provenance") or []
                    if str(source.get("source_name") or "")
                }),
                "source_urls": sorted({
                    str(source.get("source_url") or "")
                    for source in record.get("source_provenance") or []
                    if str(source.get("source_url") or "")
                }),
                "source_version_id": record.get("source_version_id"),
                "content_hash": record.get("content_hash"),
                "publish_time": record.get("publish_time"),
                "fetched_at": record.get("fetched_at"),
            })
            if len(evidence) >= limit:
                return evidence
    return evidence


def classify_change(
    baseline_frequency: float,
    current_frequency: float,
    baseline_count: int,
    current_count: int,
    current_partial: bool,
    config: EvolutionConfig,
) -> Optional[str]:
    difference = current_frequency - baseline_frequency
    ratio = current_frequency / baseline_frequency if baseline_frequency > 0 else None
    if (
        baseline_frequency <= config.added_historical_frequency
        and current_frequency >= config.added_current_frequency
        and current_count >= 2
    ):
        return "新增候选"
    if (
        baseline_frequency >= 0.10
        and current_frequency >= config.enhanced_min_frequency
        and difference >= config.min_frequency_difference
        and ratio is not None
        and ratio >= config.enhanced_ratio
        and current_count >= 2
    ):
        return "增强"
    if (
        not current_partial
        and baseline_frequency >= config.deleted_historical_frequency
        and baseline_count >= 2
        and current_count == 0
    ):
        return "删除候选"
    if (
        baseline_frequency >= 0.20
        and current_frequency > 0
        and difference <= -config.min_frequency_difference
        and ratio is not None
        and ratio <= config.weakened_ratio
    ):
        return "弱化"
    if (
        baseline_frequency >= config.stable_core_frequency
        and current_frequency >= config.stable_core_frequency
        and abs(difference) < config.min_frequency_difference
        and current_count >= 2
    ):
        return "持续核心"
    return None


def change_strength(baseline_frequency: float, current_frequency: float) -> float:
    return min(abs(current_frequency - baseline_frequency) / 0.50, 1.0)


def competition_change_action(change_type: str) -> str:
    """Map statistical subtypes to the competition's add/delete/modify wording."""

    if change_type == "新增候选":
        return "新增"
    if change_type == "删除候选":
        return "删除"
    if change_type in {"增强", "弱化"}:
        return "修改"
    return "无变更"


def calculate_evolution(
    records: Sequence[Dict[str, Any]],
    config: EvolutionConfig,
    target_year: Optional[int] = None,
    partial_years: Sequence[int] = (),
) -> Dict[str, Any]:
    usable = [
        record for record in records
        if record_year(record) is not None
        and record.get("standard_job_id")
        and record.get("standard_job_name")
        and not record.get("job_is_pending")
    ]
    all_years = sorted({record_year(record) for record in records if record_year(record) is not None})
    if not all_years:
        raise ValueError("输入中没有有效年份")
    current_year = target_year or all_years[-1]
    partial_set = set(partial_years)
    metadata_map = build_item_metadata(usable)
    idf_by_type = {item_type: global_idf(usable, item_type) for item_type in ("技能", "职责")}
    max_idf_by_type = {
        item_type: max(values.values(), default=1.0)
        for item_type, values in idf_by_type.items()
    }

    grouped: Dict[Tuple[str, str, int], List[Dict[str, Any]]] = defaultdict(list)
    job_names: Dict[str, str] = {}
    job_families: Dict[str, str] = {}
    for record in usable:
        job_id = str(record["standard_job_id"])
        year = record_year(record)
        if year is None:
            continue
        job_name = str(record["standard_job_name"])
        grouped[(job_id, job_name, year)].append(record)
        job_names[job_id] = job_name
        job_families[job_id] = str(record.get("job_family") or "")

    records_by_job_year: Dict[str, Dict[int, List[Dict[str, Any]]]] = defaultdict(dict)
    for (job_id, _job_name, year), group in grouped.items():
        records_by_job_year[job_id][year] = group

    annual_profiles: List[Dict[str, Any]] = []
    for job_id, years_map in records_by_job_year.items():
        for year, group in years_map.items():
            for item_type in ("技能", "职责"):
                counts, confidences, companies = aggregate_items(group, item_type)
                max_idf = max_idf_by_type[item_type]
                for current_item_id, count in counts.items():
                    company_available = bool(companies[current_item_id])
                    components = {
                        "frequency": count / len(group),
                        "idf": idf_by_type[item_type].get(current_item_id, 1.0) / max_idf,
                        "confidence": confidences.get(current_item_id, 0.5),
                    }
                    weights = {"frequency": 0.45, "idf": 0.25, "confidence": 0.10}
                    if company_available:
                        components["company"] = min(len(companies[current_item_id]) / max(len(group), 1), 1.0)
                        weights["company"] = 0.20
                    denominator = sum(weights.values())
                    importance = sum(components[key] * weights[key] for key in components) / denominator
                    info = metadata_map.get((item_type, current_item_id), {})
                    annual_profiles.append({
                        "year": year,
                        "standard_job_id": job_id,
                        "standard_job_name": job_names[job_id],
                        "item_type": item_type,
                        "item_id": current_item_id,
                        "item_name": info.get("item_name", current_item_id),
                        "category": info.get("category", ""),
                        "parent_skill": info.get("parent_skill", ""),
                        "job_jd_count": len(group),
                        "item_jd_count": count,
                        "frequency": round(count / len(group), 6),
                        "company_count": len(companies[current_item_id]),
                        "average_extraction_confidence": round(confidences.get(current_item_id, 0.5), 6),
                        "idf": round(idf_by_type[item_type].get(current_item_id, 1.0), 6),
                        "importance": round(importance, 6),
                    })

    changes: List[Dict[str, Any]] = []
    evidence_rows: List[Dict[str, Any]] = []
    summaries: List[Dict[str, Any]] = []
    changes_by_job: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    current_records_by_job: Dict[str, List[Dict[str, Any]]] = {}
    baseline_records_by_job: Dict[str, List[Dict[str, Any]]] = {}
    for job_id, years_map in sorted(records_by_job_year.items()):
        available_years = sorted(years_map)
        current_records = years_map.get(current_year, [])
        current_records_by_job[job_id] = current_records
        baseline_years = [year for year in available_years if year < current_year][-config.baseline_windows:]
        baseline_records = [record for year in baseline_years for record in years_map[year]]
        baseline_records_by_job[job_id] = baseline_records
        status = "可分析"
        if not current_records:
            status = "当前窗口无样本，无法判断"
        elif len(current_records) < config.min_current_job_jds:
            status = "当前窗口样本不足"
        elif len(baseline_records) < config.min_baseline_job_jds:
            status = "历史基线样本不足"
        elif current_year in partial_set:
            status = "不完整年度，仅输出观察性变化"

        if current_records and baseline_records and len(current_records) >= config.min_current_job_jds and len(baseline_records) >= config.min_baseline_job_jds:
            for item_type in ("技能", "职责"):
                current_counts, current_confidences, _ = aggregate_items(current_records, item_type)
                baseline_counts, baseline_confidences, _ = aggregate_items(baseline_records, item_type)
                for current_item_id in sorted(set(current_counts) | set(baseline_counts)):
                    info = metadata_map.get((item_type, current_item_id), {})
                    if item_type == "技能" and info.get("item_name") in LOW_SIGNAL_SKILLS:
                        continue
                    baseline_frequency = baseline_counts[current_item_id] / len(baseline_records)
                    current_frequency = current_counts[current_item_id] / len(current_records)
                    classification = classify_change(
                        baseline_frequency,
                        current_frequency,
                        baseline_counts[current_item_id],
                        current_counts[current_item_id],
                        current_year in partial_set,
                        config,
                    )
                    if not classification:
                        continue
                    strength = change_strength(baseline_frequency, current_frequency)
                    evidence_source = current_records if classification in {"新增候选", "增强", "持续核心"} else baseline_records
                    evidence = extract_evidence(evidence_source, item_type, current_item_id)
                    average_confidence = (
                        current_confidences.get(current_item_id)
                        if classification in {"新增候选", "增强", "持续核心"}
                        else baseline_confidences.get(current_item_id)
                    ) or 0.5
                    support_score = min(len(current_records) / 10.0, 1.0)
                    baseline_score = min(len(baseline_records) / 20.0, 1.0)
                    evidence_score = min(len(evidence) / 3.0, 1.0)
                    confidence = 0.30 * support_score + 0.25 * baseline_score + 0.25 * average_confidence + 0.20 * evidence_score
                    change_id = f"CHANGE_{len(changes) + 1:04d}"
                    evidence_ids = [
                        f"{change_id}_EV{index:02d}"
                        for index, _item in enumerate(evidence, start=1)
                    ]
                    row = {
                        "change_id": change_id,
                        "standard_job_id": job_id,
                        "standard_job_name": job_names[job_id],
                        "job_family": job_families[job_id],
                        "target_year": current_year,
                        "baseline_years": baseline_years,
                        "item_type": item_type,
                        "item_id": current_item_id,
                        "item_name": info.get("item_name", current_item_id),
                        "category": info.get("category", ""),
                        "parent_skill": info.get("parent_skill", ""),
                        "change_type": classification,
                        "competition_change_action": competition_change_action(classification),
                        "baseline_job_jd_count": len(baseline_records),
                        "current_job_jd_count": len(current_records),
                        "baseline_item_jd_count": baseline_counts[current_item_id],
                        "current_item_jd_count": current_counts[current_item_id],
                        "baseline_frequency": round(baseline_frequency, 6),
                        "current_frequency": round(current_frequency, 6),
                        "frequency_difference": round(current_frequency - baseline_frequency, 6),
                        "frequency_ratio": round(current_frequency / baseline_frequency, 6) if baseline_frequency > 0 else None,
                        "change_strength": round(strength, 6),
                        "confidence": round(confidence, 6),
                        "partial_year": current_year in partial_set,
                        "review_status": "待人工审核" if current_year not in partial_set else "不完整年度，仅供观察",
                        "representative_jd_ids": [item["jd_id"] for item in evidence],
                        "evidence_ids": evidence_ids,
                    }
                    semantic_evidence = [
                        {"evidence_id": evidence_id, **item}
                        for evidence_id, item in zip(evidence_ids, evidence)
                    ]
                    row["semantic_enrichment"] = build_existing_role_semantic_trace(
                        row, semantic_evidence
                    )
                    changes.append(row)
                    changes_by_job[job_id].append(row)
                    for index, item in enumerate(evidence, start=1):
                        evidence_rows.append({
                            "evidence_id": f"{change_id}_EV{index:02d}",
                            "change_id": change_id,
                            "standard_job_id": job_id,
                            "standard_job_name": job_names[job_id],
                            "item_type": item_type,
                            "item_id": current_item_id,
                            "item_name": info.get("item_name", current_item_id),
                            **item,
                        })

        current_changes = changes_by_job[job_id]
        counts_by_type = Counter(row["change_type"] for row in current_changes)
        summaries.append({
            "standard_job_id": job_id,
            "standard_job_name": job_names[job_id],
            "job_family": job_families[job_id],
            "target_year": current_year,
            "available_years": available_years,
            "baseline_years": baseline_years,
            "baseline_job_jd_count": len(baseline_records),
            "current_job_jd_count": len(current_records),
            "analysis_status": status,
            "added_count": counts_by_type["新增候选"],
            "enhanced_count": counts_by_type["增强"],
            "weakened_count": counts_by_type["弱化"],
            "deleted_count": counts_by_type["删除候选"],
            "modified_count": counts_by_type["增强"] + counts_by_type["弱化"],
            "stable_core_count": counts_by_type["持续核心"],
            "change_count": len(current_changes),
            "top_changed_items": [
                f"{row['item_type']}:{row['item_name']}({row['change_type']})"
                for row in sorted(current_changes, key=lambda item: (-item["change_strength"], item["item_name"]))[:8]
            ],
        })

    replacements: List[Dict[str, Any]] = []
    for job_id, job_changes in changes_by_job.items():
        if current_year in partial_set:
            continue
        if len(current_records_by_job.get(job_id, [])) < config.min_replacement_current_job_jds:
            continue
        if len(baseline_records_by_job.get(job_id, [])) < config.min_replacement_baseline_job_jds:
            continue
        rising = [row for row in job_changes if row["item_type"] == "技能" and row["change_type"] in {"新增候选", "增强"}]
        declining = [row for row in job_changes if row["item_type"] == "技能" and row["change_type"] in {"弱化", "删除候选"}]
        current_records = current_records_by_job.get(job_id, [])
        current_skill_sets = [
            {item_id(item, "技能") for item in item_list(record, "技能")}
            for record in current_records
        ]
        for old in declining:
            for new in rising:
                same_taxonomy = bool(
                    (old["parent_skill"] and old["parent_skill"] == new["parent_skill"])
                    or (old["category"] and old["category"] == new["category"])
                )
                if not same_taxonomy:
                    continue
                cooccurrence = sum(old["item_id"] in skills and new["item_id"] in skills for skills in current_skill_sets)
                cooccurrence_rate = cooccurrence / max(len(current_records), 1)
                score = 0.4 * old["change_strength"] + 0.4 * new["change_strength"] + 0.2 * (1.0 - cooccurrence_rate)
                if score < 0.50:
                    continue
                replacements.append({
                    "replacement_id": f"REPLACE_{len(replacements) + 1:04d}",
                    "standard_job_id": job_id,
                    "standard_job_name": job_names[job_id],
                    "target_year": current_year,
                    "old_skill_id": old["item_id"],
                    "old_skill_name": old["item_name"],
                    "old_change_type": old["change_type"],
                    "new_skill_id": new["item_id"],
                    "new_skill_name": new["item_name"],
                    "new_change_type": new["change_type"],
                    "taxonomy_basis": old["parent_skill"] or old["category"],
                    "current_cooccurrence_rate": round(cooccurrence_rate, 6),
                    "replacement_score": round(score, 6),
                    "review_status": "替代候选，待人工审核",
                })

    changes.sort(key=lambda row: (row["standard_job_name"], row["item_type"], row["change_type"], -row["change_strength"], row["item_name"]))
    summaries.sort(key=lambda row: (-row["change_count"], row["standard_job_name"]))
    annual_profiles.sort(key=lambda row: (row["year"], row["standard_job_name"], row["item_type"], -row["importance"], row["item_name"]))
    return {
        "annual_profiles": annual_profiles,
        "changes": changes,
        "replacements": replacements,
        "summaries": summaries,
        "evidence": evidence_rows,
        "metadata": {
            "record_count": len(records),
            "mapped_record_count": len(usable),
            "unmapped_record_count": len(records) - len(usable),
            "all_years": all_years,
            "target_year": current_year,
            "partial_years": sorted(partial_set),
            "job_count": len(records_by_job_year),
            "config": asdict(config),
            "wording_guardrail": "新增和删除均为候选；样本不足或不完整年度不得形成强结论。",
        },
    }


def result_readme(result: Dict[str, Any]) -> str:
    counts = Counter(row["change_type"] for row in result["changes"])
    metadata = result["metadata"]
    return f"""# 既有岗位能力动态更新结果说明

- 输入 JD：{metadata['record_count']} 条
- 已映射 JD：{metadata['mapped_record_count']} 条
- 目标年份：{metadata['target_year']}
- 标准岗位：{metadata['job_count']} 个
- 能力变化：{len(result['changes'])} 条，分类为 {json.dumps(dict(counts), ensure_ascii=False)}
- 技能替代候选：{len(result['replacements'])} 条
- JD 证据：{len(result['evidence'])} 条

算法对所有标准岗位统一运行，不依赖预先指定的 Java、Python 或大数据岗位名单。新增和删除均为待审核候选；目标年份不完整时不输出删除候选。
"""


def run_pipeline(
    input_path: Path,
    output_dir: Path,
    config: EvolutionConfig,
    target_year: Optional[int],
    partial_years: Sequence[int],
) -> Dict[str, Any]:
    assert_allowed_path(input_path, "既有岗位能力更新")
    raw_records = load_records(input_path)
    records, duplicate_audit = duplicate_aware_records(raw_records)
    result = calculate_evolution(records, config, target_year, partial_years)
    result["metadata"]["duplicate_aware"] = duplicate_audit
    output_dir.mkdir(parents=True, exist_ok=True)
    write_json(output_dir / "岗位能力变化明细.json", result["changes"])
    write_json(output_dir / "岗位能力演化汇总.json", result["summaries"])
    write_json(output_dir / "技能替代候选.json", result["replacements"])
    write_json(output_dir / "JD证据表.json", result["evidence"])
    write_json(output_dir / "运行元数据.json", result["metadata"])
    review_queue = [
        {
            **row,
            "human_decision": "",
            "reviewer": "",
            "review_comment": "",
        }
        for row in result["changes"]
        if row["competition_change_action"] != "无变更"
    ]
    write_json(output_dir / "人工审核队列.json", review_queue)
    write_csv(output_dir / "岗位能力年度画像.csv", result["annual_profiles"], [
        "year", "standard_job_id", "standard_job_name", "item_type", "item_id", "item_name",
        "category", "parent_skill", "job_jd_count", "item_jd_count", "frequency",
        "company_count", "average_extraction_confidence", "idf", "importance",
    ])
    write_csv(output_dir / "岗位能力变化明细.csv", result["changes"], [
        "change_id", "standard_job_id", "standard_job_name", "job_family", "target_year",
        "baseline_years", "item_type", "item_id", "item_name", "category", "parent_skill",
        "change_type", "competition_change_action", "baseline_job_jd_count", "current_job_jd_count", "baseline_item_jd_count",
        "current_item_jd_count", "baseline_frequency", "current_frequency", "frequency_difference",
        "frequency_ratio", "change_strength", "confidence", "partial_year", "review_status",
        "representative_jd_ids",
    ])
    write_csv(output_dir / "岗位能力演化汇总.csv", result["summaries"], [
        "standard_job_id", "standard_job_name", "job_family", "target_year", "available_years",
        "baseline_years", "baseline_job_jd_count", "current_job_jd_count", "analysis_status",
        "added_count", "enhanced_count", "weakened_count", "deleted_count", "modified_count", "stable_core_count",
        "change_count", "top_changed_items",
    ])
    write_csv(output_dir / "人工审核队列.csv", review_queue, [
        "change_id", "standard_job_id", "standard_job_name", "job_family", "target_year",
        "baseline_years", "item_type", "item_id", "item_name", "change_type",
        "competition_change_action", "baseline_job_jd_count", "current_job_jd_count",
        "baseline_frequency", "current_frequency", "frequency_difference", "change_strength",
        "confidence", "representative_jd_ids", "review_status", "human_decision", "reviewer",
        "review_comment",
    ])
    write_csv(output_dir / "技能替代候选.csv", result["replacements"], [
        "replacement_id", "standard_job_id", "standard_job_name", "target_year", "old_skill_id",
        "old_skill_name", "old_change_type", "new_skill_id", "new_skill_name", "new_change_type",
        "taxonomy_basis", "current_cooccurrence_rate", "replacement_score", "review_status",
    ])
    write_csv(output_dir / "JD证据表.csv", result["evidence"], [
        "evidence_id", "change_id", "standard_job_id", "standard_job_name", "item_type",
        "item_id", "item_name", "jd_id", "year", "raw_job_title", "evidence_text",
        "extraction_confidence", "source_names", "source_urls", "source_version_id",
        "content_hash", "publish_time", "fetched_at",
    ])
    (output_dir / "结果说明.md").write_text(result_readme(result), encoding="utf-8")
    return result


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="通用既有岗位能力动态更新")
    parser.add_argument("--input", default=str(DEFAULT_INPUT), help="归一化 JD JSON 或 JSONL")
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT), help="输出目录")
    parser.add_argument("--target-year", type=int, default=None)
    parser.add_argument("--partial-years", nargs="*", type=int, default=[])
    parser.add_argument("--baseline-windows", type=int, default=2)
    parser.add_argument("--min-current-job-jds", type=int, default=2)
    parser.add_argument("--min-baseline-job-jds", type=int, default=3)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    result = run_pipeline(
        Path(args.input),
        Path(args.output_dir),
        EvolutionConfig(
            baseline_windows=args.baseline_windows,
            min_current_job_jds=args.min_current_job_jds,
            min_baseline_job_jds=args.min_baseline_job_jds,
        ),
        args.target_year,
        args.partial_years,
    )
    print(json.dumps({
        "annual_profile_rows": len(result["annual_profiles"]),
        "change_rows": len(result["changes"]),
        "replacement_rows": len(result["replacements"]),
        "evidence_rows": len(result["evidence"]),
        "metadata": result["metadata"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
