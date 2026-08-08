#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""多目标历史遮罩评测：候选先冻结，未来岗位标签后揭示。

该实验不重新生成2024候选，而是读取已经冻结的通用候选列表。2025—2026只用于
按客观频率条件构建“未来增长岗位”测试集及技能画像，不参与候选排序。
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import itertools
import json
import math
import random
import re
import sys
from collections import Counter, defaultdict
from pathlib import Path
from statistics import mean, median
from typing import Any, Dict, Iterable, List, Sequence, Set, Tuple

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.evaluation.build_historical_snapshot import title_key  # noqa: E402


DEFAULT_INPUT = (
    ROOT / "data" / "processed" / "historical_snapshot_2024"
    / "normalized_jds_2022_2026_historical_snapshot.jsonl"
)
DEFAULT_CANDIDATES = ROOT / "outputs" / "evaluation" / "agent_mask_2024_strict" / "检测窗口候选.json"
DEFAULT_MANIFEST = ROOT / "data" / "processed" / "historical_snapshot_2024" / "snapshot_manifest.json"
DEFAULT_OUTPUT = ROOT / "outputs" / "evaluation" / "multi_target_mask_2024_strict"

ROLE_MARKERS = (
    "工程师", "开发", "研发", "架构师", "产品经理", "训练师", "分析师",
    "设计师", "研究员", "研究岗", "算法", "顾问", "讲师",
)
EXCLUDED_TARGET_TERMS = ("agent", "智能体")
TITLE_NOISE = re.compile(r"招聘|急聘|急招|高薪|兼职|实习|储备|编号|方向不限|主管", re.IGNORECASE)


def iter_jsonl(path: Path) -> Iterable[Dict[str, Any]]:
    with path.open("r", encoding="utf-8") as handle:
        for line_no, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                yield json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path} 第{line_no}行不是合法JSON") from exc


def normalized_skill_names(record: Dict[str, Any]) -> Set[str]:
    return {
        str(value).strip().lower()
        for value in record.get("unique_skill_names") or []
        if str(value).strip()
    }


def eligible_title(raw_title: str) -> str:
    key = title_key(raw_title)
    if not key or len(key) < 4 or len(key) > 30:
        return ""
    if not any(marker in key for marker in ROLE_MARKERS):
        return ""
    if any(term in key for term in EXCLUDED_TARGET_TERMS):
        return ""
    if TITLE_NOISE.search(key):
        return ""
    return key


def collect_statistics(
    path: Path,
    detection_year: int,
    validation_end_year: int,
) -> Dict[str, Any]:
    history_count: Counter[str] = Counter()
    future_count: Counter[str] = Counter()
    history_companies: Dict[str, Set[str]] = defaultdict(set)
    future_companies: Dict[str, Set[str]] = defaultdict(set)
    future_skill_df: Dict[str, Counter[str]] = defaultdict(Counter)
    history_skill_df: Counter[str] = Counter()
    display_title: Dict[str, Counter[str]] = defaultdict(Counter)
    totals = Counter()

    for record in iter_jsonl(path):
        year = int(record.get("year") or 0)
        if year > validation_end_year:
            continue
        phase = "history" if year <= detection_year else "future"
        totals[phase] += 1
        skills = normalized_skill_names(record)
        if phase == "history":
            history_skill_df.update(skills)
        key = eligible_title(str(record.get("raw_job_title") or ""))
        if not key:
            continue
        company = str(record.get("company") or "").strip()
        display_title[key][str(record.get("raw_job_title") or key).strip()] += 1
        if phase == "history":
            history_count[key] += 1
            if company:
                history_companies[key].add(company)
        else:
            future_count[key] += 1
            future_skill_df[key].update(skills)
            if company:
                future_companies[key].add(company)

    return {
        "history_count": history_count,
        "future_count": future_count,
        "history_companies": history_companies,
        "future_companies": future_companies,
        "future_skill_df": future_skill_df,
        "history_skill_df": history_skill_df,
        "display_title": display_title,
        "totals": totals,
    }


def choose_display_title(counts: Counter[str], fallback: str) -> str:
    if not counts:
        return fallback
    return sorted(counts.items(), key=lambda item: (-item[1], len(item[0]), item[0]))[0][0]


def build_targets(
    stats: Dict[str, Any],
    min_future_jds: int,
    min_future_companies: int,
    min_lift: float,
    max_history_future_ratio: float,
    min_profile_skills: int,
    max_profile_skills: int,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    history_total = max(int(stats["totals"]["history"]), 1)
    future_total = max(int(stats["totals"]["future"]), 1)
    emerging: List[Dict[str, Any]] = []
    controls: List[Dict[str, Any]] = []

    for key, future_jds in stats["future_count"].items():
        history_jds = int(stats["history_count"][key])
        future_companies = len(stats["future_companies"][key])
        history_rate = history_jds / history_total
        future_rate = future_jds / future_total
        lift = future_rate / max(history_rate, 1 / history_total)
        minimum_skill_df = max(2, math.ceil(future_jds * 0.03))
        ranked_skills = [
            (skill, count) for skill, count in stats["future_skill_df"][key].most_common()
            if count >= minimum_skill_df
        ][:max_profile_skills]
        if len(ranked_skills) < min_profile_skills:
            continue
        row = {
            "title_key": key,
            "future_title": choose_display_title(stats["display_title"][key], key),
            "history_jds": history_jds,
            "future_jds": future_jds,
            "history_companies": len(stats["history_companies"][key]),
            "future_companies": future_companies,
            "normalized_rate_lift": round(lift, 4),
            "profile_skills": [skill for skill, _ in ranked_skills],
            "profile_skill_df": {skill: count for skill, count in ranked_skills},
        }
        if (
            future_jds >= min_future_jds
            and future_companies >= min_future_companies
            and lift >= min_lift
            and history_jds <= future_jds * max_history_future_ratio
        ):
            emerging.append(row)
        elif history_jds >= min_future_jds * 3 and future_jds >= min_future_jds and lift <= 0.75:
            controls.append(row)

    emerging.sort(key=lambda row: (-row["normalized_rate_lift"], -row["future_jds"], row["title_key"]))
    controls.sort(key=lambda row: (row["normalized_rate_lift"], -row["future_jds"], row["title_key"]))
    return emerging, controls


def ordinary_jaccard(left: Set[str], right: Set[str]) -> float:
    union = left | right
    return len(left & right) / len(union) if union else 0.0


def cluster_target_families(
    rows: Sequence[Dict[str, Any]],
    similarity_threshold: float,
    max_profile_skills: int,
    history_total: int,
    future_total: int,
) -> List[Dict[str, Any]]:
    """合并技能画像高度重合的未来标题，避免把同一方向重复计为多次命中。"""
    if not rows:
        return []
    parents = list(range(len(rows)))

    def find(index: int) -> int:
        while parents[index] != index:
            parents[index] = parents[parents[index]]
            index = parents[index]
        return index

    def union(left: int, right: int) -> None:
        left_root, right_root = find(left), find(right)
        if left_root != right_root:
            parents[right_root] = left_root

    for left in range(len(rows)):
        left_skills = set(rows[left]["profile_skills"])
        for right in range(left):
            if ordinary_jaccard(left_skills, set(rows[right]["profile_skills"])) >= similarity_threshold:
                union(left, right)

    groups: Dict[int, List[Dict[str, Any]]] = defaultdict(list)
    for index, row in enumerate(rows):
        groups[find(index)].append(row)

    families = []
    for members in groups.values():
        representative = max(members, key=lambda row: (row["future_jds"], row["normalized_rate_lift"]))
        skill_counts: Counter[str] = Counter()
        for member in members:
            skill_counts.update(member.get("profile_skill_df") or {})
        profile = [skill for skill, _ in skill_counts.most_common(max_profile_skills)]
        history_jds = sum(int(member["history_jds"]) for member in members)
        future_jds = sum(int(member["future_jds"]) for member in members)
        history_rate = history_jds / max(history_total, 1)
        future_rate = future_jds / max(future_total, 1)
        lift = future_rate / max(history_rate, 1 / max(history_total, 1))
        member_titles = sorted(member["future_title"] for member in members)
        family_key = "|".join(sorted(member["title_key"] for member in members))
        families.append({
            "target_family_id": "TF_" + hashlib.sha1(family_key.encode("utf-8")).hexdigest().upper()[:10],
            "future_title": representative["future_title"],
            "member_titles": member_titles,
            "member_title_count": len(members),
            "history_jds": history_jds,
            "future_jds": future_jds,
            "history_companies": max(int(member["history_companies"]) for member in members),
            "future_companies": max(int(member["future_companies"]) for member in members),
            "normalized_rate_lift": round(lift, 4),
            "profile_skills": profile,
            "profile_skill_df": {skill: skill_counts[skill] for skill in profile},
        })
    families.sort(key=lambda row: (-row["normalized_rate_lift"], -row["future_jds"], row["future_title"]))
    return families


def annotate_capability_emergence(
    input_path: Path,
    rows: Sequence[Dict[str, Any]],
    detection_year: int,
    validation_end_year: int,
    history_total: int,
    future_total: int,
    min_future_pair_df: int,
    min_pair_lift: float,
    min_emerging_pairs: int,
) -> None:
    """用全市场技能对的跨期增幅区分能力新兴与仅标题增长。"""
    wanted_pairs: Set[Tuple[str, str]] = set()
    for row in rows:
        wanted_pairs.update(
            tuple(sorted(pair)) for pair in itertools.combinations(row["profile_skills"], 2)
        )
    history_pairs: Counter[Tuple[str, str]] = Counter()
    future_pairs: Counter[Tuple[str, str]] = Counter()
    relevant_skills = {skill for pair in wanted_pairs for skill in pair}
    for record in iter_jsonl(input_path):
        year = int(record.get("year") or 0)
        if year > validation_end_year:
            continue
        skills = normalized_skill_names(record) & relevant_skills
        pairs = {
            tuple(sorted(pair)) for pair in itertools.combinations(skills, 2)
            if tuple(sorted(pair)) in wanted_pairs
        }
        (history_pairs if year <= detection_year else future_pairs).update(pairs)

    for row in rows:
        pair_rows = []
        for pair in itertools.combinations(row["profile_skills"], 2):
            key = tuple(sorted(pair))
            history_df = history_pairs[key]
            future_df = future_pairs[key]
            history_rate = (history_df + 1.0) / (history_total + 100.0)
            future_rate = (future_df + 1.0) / (future_total + 100.0)
            lift = future_rate / history_rate
            if future_df >= min_future_pair_df and lift >= min_pair_lift:
                pair_rows.append({
                    "skills": list(key),
                    "history_df": history_df,
                    "future_df": future_df,
                    "normalized_lift": round(lift, 4),
                })
        pair_rows.sort(key=lambda value: (-value["normalized_lift"], -value["future_df"], value["skills"]))
        row["emerging_skill_pairs"] = pair_rows
        row["emerging_skill_pair_count"] = len(pair_rows)
        row["target_type"] = (
            "capability_emergence" if len(pair_rows) >= min_emerging_pairs else "title_growth_only"
        )


def candidate_skills(candidate: Dict[str, Any]) -> Set[str]:
    return {
        str(value).strip().lower()
        for value in (candidate.get("required_skills") or []) + (candidate.get("bonus_skills") or [])
        if str(value).strip()
    }


def skill_weights(history_skill_df: Counter[str], history_total: int) -> Dict[str, float]:
    return {
        skill: math.log((history_total + 1) / (count + 1)) + 1.0
        for skill, count in history_skill_df.items()
    }


def weighted_jaccard(left: Set[str], right: Set[str], weights: Dict[str, float]) -> float:
    union = left | right
    if not union:
        return 0.0
    return sum(weights.get(value, 1.0) for value in left & right) / sum(
        weights.get(value, 1.0) for value in union
    )


def match_target(
    target: Dict[str, Any],
    candidates: Sequence[Dict[str, Any]],
    weights: Dict[str, float],
    min_overlap: int,
    min_similarity: float,
) -> Dict[str, Any]:
    profile = set(target["profile_skills"])
    matches = []
    for candidate in candidates:
        skills = candidate_skills(candidate)
        overlap = sorted(profile & skills)
        similarity = weighted_jaccard(profile, skills, weights)
        matches.append({
            "candidate_rank": int(candidate.get("rank_by_overall") or 0),
            "candidate_id": candidate.get("candidate_id"),
            "candidate_name": candidate.get("tentative_name"),
            "overlap_skills": overlap,
            "overlap_count": len(overlap),
            "similarity": round(similarity, 6),
        })
    best = max(matches, key=lambda row: (row["similarity"], row["overlap_count"], -row["candidate_rank"]))
    qualified = [
        row for row in matches
        if row["overlap_count"] >= min_overlap and row["similarity"] >= min_similarity
    ]
    first = min(qualified, key=lambda row: row["candidate_rank"]) if qualified else None
    return {
        **target,
        "first_qualified_rank": first["candidate_rank"] if first else None,
        "first_qualified_candidate": first["candidate_name"] if first else None,
        "first_qualified_overlap": first["overlap_skills"] if first else [],
        "first_qualified_similarity": first["similarity"] if first else 0.0,
        "best_similarity_rank": best["candidate_rank"],
        "best_similarity_candidate": best["candidate_name"],
        "best_overlap_skills": best["overlap_skills"],
        "best_similarity": best["similarity"],
    }


def coverage(rows: Sequence[Dict[str, Any]], k: int) -> float:
    if not rows:
        return 0.0
    return sum(
        row.get("first_qualified_rank") is not None and int(row["first_qualified_rank"]) <= k
        for row in rows
    ) / len(rows)


def frequency_bins(history_df: Counter[str]) -> Dict[str, int]:
    ordered = sorted(history_df.items(), key=lambda item: (item[1], item[0]))
    size = max(len(ordered), 1)
    return {skill: min(3, index * 4 // size) for index, (skill, _) in enumerate(ordered)}


def permutation_baseline(
    targets: Sequence[Dict[str, Any]],
    candidates: Sequence[Dict[str, Any]],
    weights: Dict[str, float],
    history_df: Counter[str],
    min_overlap: int,
    min_similarity: float,
    iterations: int,
    seed: int,
) -> Dict[str, Any]:
    rng = random.Random(seed)
    bins = frequency_bins(history_df)
    pools: Dict[int, List[str]] = defaultdict(list)
    for skill, bucket in bins.items():
        pools[bucket].append(skill)
    observed = {str(k): coverage(targets, k) for k in (5, 10, 20)}
    null: Dict[int, List[float]] = {5: [], 10: [], 20: []}
    for _ in range(iterations):
        random_rows = []
        for target in targets:
            sampled = []
            for skill in target["profile_skills"]:
                bucket = bins.get(skill, 0)
                pool = pools.get(bucket) or list(history_df)
                sampled.append(rng.choice(pool))
            random_target = {**target, "profile_skills": sorted(set(sampled))}
            random_rows.append(match_target(
                random_target, candidates, weights, min_overlap, min_similarity
            ))
        for k in null:
            null[k].append(coverage(random_rows, k))
    return {
        "iterations": iterations,
        "seed": seed,
        "frequency_stratified": True,
        "coverage": {
            str(k): {
                "observed": round(observed[str(k)], 4),
                "null_mean": round(mean(null[k]), 4),
                "null_p95": round(sorted(null[k])[max(0, math.ceil(iterations * 0.95) - 1)], 4),
                "empirical_p": round((1 + sum(value >= observed[str(k)] for value in null[k])) / (iterations + 1), 4),
            }
            for k in (5, 10, 20)
        },
    }


def write_csv(path: Path, rows: Sequence[Dict[str, Any]]) -> None:
    fields = [
        "future_title", "member_titles", "member_title_count", "target_type", "emerging_skill_pair_count",
        "history_jds", "future_jds", "history_companies", "future_companies",
        "normalized_rate_lift", "profile_skills", "first_qualified_rank", "first_qualified_candidate",
        "first_qualified_overlap", "first_qualified_similarity", "best_similarity_rank",
        "best_similarity_candidate", "best_overlap_skills", "best_similarity",
    ]
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            output_row = {}
            for key in fields:
                value = row.get(key)
                if isinstance(value, list):
                    output_row[key] = (
                        "、".join(value) if all(isinstance(item, str) for item in value)
                        else json.dumps(value, ensure_ascii=False, separators=(",", ":"))
                    )
                else:
                    output_row[key] = value
            writer.writerow(output_row)


def run(args: argparse.Namespace) -> Dict[str, Any]:
    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8"))
    if manifest.get("future_data_used") or max(manifest.get("years") or [9999]) > args.detection_year:
        raise ValueError("历史快照审计未通过：候选字典使用了检测年之后的信息")
    candidates = json.loads(Path(args.candidates).read_text(encoding="utf-8"))
    candidates.sort(key=lambda row: int(row.get("rank_by_overall") or 999999))
    stats = collect_statistics(Path(args.input), args.detection_year, args.validation_end_year)
    emerging, controls = build_targets(
        stats, args.min_future_jds, args.min_future_companies, args.min_lift,
        args.max_history_future_ratio, args.min_profile_skills, args.max_profile_skills,
    )
    weights = skill_weights(stats["history_skill_df"], int(stats["totals"]["history"]))
    matched_titles = [
        match_target(row, candidates, weights, args.min_overlap, args.min_similarity)
        for row in emerging
    ]
    matched_control_titles = [
        match_target(row, candidates, weights, args.min_overlap, args.min_similarity)
        for row in controls
    ]
    emerging_families = cluster_target_families(
        emerging, args.target_family_similarity, args.max_profile_skills,
        int(stats["totals"]["history"]), int(stats["totals"]["future"]),
    )
    control_families = cluster_target_families(
        controls, args.target_family_similarity, args.max_profile_skills,
        int(stats["totals"]["history"]), int(stats["totals"]["future"]),
    )
    annotate_capability_emergence(
        Path(args.input), [*emerging_families, *control_families], args.detection_year,
        args.validation_end_year, int(stats["totals"]["history"]), int(stats["totals"]["future"]),
        args.min_future_pair_df, args.min_pair_lift, args.min_emerging_pairs,
    )
    matched = [
        match_target(row, candidates, weights, args.min_overlap, args.min_similarity)
        for row in emerging_families
    ]
    matched_controls = [
        match_target(row, candidates, weights, args.min_overlap, args.min_similarity)
        for row in control_families
    ]
    capability_matches = [row for row in matched if row["target_type"] == "capability_emergence"]
    title_only_matches = [row for row in matched if row["target_type"] == "title_growth_only"]
    permutation = permutation_baseline(
        capability_matches, candidates, weights, stats["history_skill_df"], args.min_overlap,
        args.min_similarity, args.permutations, args.seed,
    )
    sensitivity = {}
    for threshold in (0.10, 0.15, 0.20):
        sensitivity_targets = [
            match_target(row, candidates, weights, args.min_overlap, threshold)
            for row in emerging_families if row["target_type"] == "capability_emergence"
        ]
        sensitivity_controls = [
            match_target(row, candidates, weights, args.min_overlap, threshold)
            for row in control_families
        ]
        sensitivity[f"{threshold:.2f}"] = {
            "emerging_coverage_at_5": round(coverage(sensitivity_targets, 5), 4),
            "emerging_coverage_at_20": round(coverage(sensitivity_targets, 20), 4),
            "negative_control_coverage_at_5": round(coverage(sensitivity_controls, 5), 4),
            "negative_control_coverage_at_20": round(coverage(sensitivity_controls, 20), 4),
        }
    report = {
        "experiment": f"{args.detection_year}候选冻结后的多目标未来岗位遮罩评测",
        "validity_grade": "strict_historical_multi_target_backtest",
        "target_selection_uses_future_only_after_candidate_freeze": True,
        "agent_targets_excluded": True,
        "llm_called": False,
        "detection_year": args.detection_year,
        "validation_years": list(range(args.detection_year + 1, args.validation_end_year + 1)),
        "history_record_count": int(stats["totals"]["history"]),
        "future_record_count": int(stats["totals"]["future"]),
        "frozen_candidate_count": len(candidates),
        "selection_config": {
            "min_future_jds": args.min_future_jds,
            "min_future_companies": args.min_future_companies,
            "min_normalized_rate_lift": args.min_lift,
            "max_history_future_ratio": args.max_history_future_ratio,
            "min_profile_skills": args.min_profile_skills,
            "max_profile_skills": args.max_profile_skills,
            "min_overlap": args.min_overlap,
            "min_weighted_jaccard": args.min_similarity,
            "min_future_pair_df": args.min_future_pair_df,
            "min_pair_lift": args.min_pair_lift,
            "min_emerging_pairs": args.min_emerging_pairs,
        },
        "raw_emerging_title_count": len(matched_titles),
        "raw_negative_control_title_count": len(matched_control_titles),
        "emerging_target_family_count": len(matched),
        "capability_emergence_family_count": len(capability_matches),
        "title_growth_only_family_count": len(title_only_matches),
        "negative_control_family_count": len(matched_controls),
        "target_family_similarity_threshold": args.target_family_similarity,
        "coverage_at_k": {str(k): round(coverage(capability_matches, k), 4) for k in (5, 10, 20, 50)},
        "all_growth_target_coverage_at_k": {
            str(k): round(coverage(matched, k), 4) for k in (5, 10, 20, 50)
        },
        "title_growth_only_coverage_at_k": {
            str(k): round(coverage(title_only_matches, k), 4) for k in (5, 10, 20, 50)
        },
        "raw_title_coverage_at_k": {
            str(k): round(coverage(matched_titles, k), 4) for k in (5, 10, 20, 50)
        },
        "negative_control_coverage_at_k": {
            str(k): round(coverage(matched_controls, k), 4) for k in (5, 10, 20, 50)
        },
        "median_first_hit_rank": median([
            row["first_qualified_rank"] for row in capability_matches if row["first_qualified_rank"] is not None
        ]) if any(row["first_qualified_rank"] is not None for row in capability_matches) else None,
        "mean_best_similarity": round(mean([row["best_similarity"] for row in capability_matches]), 4) if capability_matches else 0.0,
        "negative_control_mean_best_similarity": round(
            mean([row["best_similarity"] for row in matched_controls]), 4
        ) if matched_controls else 0.0,
        "threshold_sensitivity": sensitivity,
        "permutation_baseline": permutation,
        "interpretation_limits": [
            f"测试的是{args.detection_year}能力簇对未来岗位技能画像的提前覆盖，不等于提前预测了正式岗位名称。",
            "目标集合由未来频率客观生成，但本实验仍属于回溯评测，不是预注册的真实前瞻部署。",
            "若新兴目标与负对照覆盖接近，则说明候选缺少预测特异性，不能只报告成功案例。",
        ],
    }
    output = Path(args.output_dir)
    output.mkdir(parents=True, exist_ok=True)
    (output / "多目标遮罩指标.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    (output / "未来新兴岗位族.json").write_text(json.dumps(matched, ensure_ascii=False, indent=2), encoding="utf-8")
    (output / "负对照岗位族.json").write_text(json.dumps(matched_controls, ensure_ascii=False, indent=2), encoding="utf-8")
    (output / "未来新兴岗位原始标题.json").write_text(json.dumps(matched_titles, ensure_ascii=False, indent=2), encoding="utf-8")
    write_csv(output / "未来新兴岗位族.csv", matched)
    write_csv(output / "负对照岗位族.csv", matched_controls)
    return report


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="严格历史快照上的多目标岗位遮罩评测")
    parser.add_argument("--input", default=str(DEFAULT_INPUT))
    parser.add_argument("--candidates", default=str(DEFAULT_CANDIDATES))
    parser.add_argument("--manifest", default=str(DEFAULT_MANIFEST))
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT))
    parser.add_argument("--detection-year", type=int, default=2024)
    parser.add_argument("--validation-end-year", type=int, default=2026)
    parser.add_argument("--min-future-jds", type=int, default=30)
    parser.add_argument("--min-future-companies", type=int, default=20)
    parser.add_argument("--min-lift", type=float, default=3.0)
    parser.add_argument("--max-history-future-ratio", type=float, default=0.7)
    parser.add_argument("--min-profile-skills", type=int, default=3)
    parser.add_argument("--max-profile-skills", type=int, default=10)
    parser.add_argument("--target-family-similarity", type=float, default=0.4)
    parser.add_argument("--min-overlap", type=int, default=2)
    parser.add_argument("--min-similarity", type=float, default=0.15)
    parser.add_argument("--min-future-pair-df", type=int, default=10)
    parser.add_argument("--min-pair-lift", type=float, default=2.0)
    parser.add_argument("--min-emerging-pairs", type=int, default=2)
    parser.add_argument("--permutations", type=int, default=200)
    parser.add_argument("--seed", type=int, default=20260719)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    print(json.dumps(run(args), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
