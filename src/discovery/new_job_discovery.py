#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""单窗口图算法 + LLM 语义裁决的新岗位发现工作流。

第一版主流程：目标窗口技能共现图 -> Louvain 社区发现 -> 规则硬门槛
-> 已有岗位基线检索 -> 明确样本规则分类 / 不确定候选 LLM 语义裁决
-> 证据复核与人工审核。跨年度能力簇追踪不进入当前主流程，后续可作为扩展。

默认不发起网络请求，而是输出可直接交给 LLM 的结构化任务文件；LLM 返回结果
可通过 ``--llm-decisions`` 重新导入，从而保证算法结果、模型判断和证据来源分层。
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import itertools
import json
import math
import re
import sys
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set, Tuple


SCRIPT_DIR = Path(__file__).resolve().parent
WORKSPACE_ROOT = SCRIPT_DIR.parents[1]
sys.path.append(str(WORKSPACE_ROOT / "src"))
from common.data_isolation import assert_allowed_path  # noqa: E402
from discovery.apply_definition_collision_guardrail import (  # noqa: E402
    normalize_name as normalize_position_name,
    position_aliases,
)
from discovery.phase5_semantic_enrichment import build_candidate_semantic_trace  # noqa: E402
DEFAULT_INPUT = WORKSPACE_ROOT / "data" / "processed" / "sample_2022_2026" / "normalized_jds_2022_2026.json"
DEFAULT_OUTPUT = WORKSPACE_ROOT / "outputs" / "sample_2022_2026" / "new_job_discovery"
DEFAULT_POSITION_DICTIONARY = (
    WORKSPACE_ROOT
    / "data"
    / "dictionaries"
    / "versions"
    / "main_pipeline_candidate_v2"
    / "position"
    / "position_dictionary_v1_6_boundary_gold_aligned.json"
)

GENERIC_SKILLS = {
    "Python", "Java", "Git", "Linux", "Office", "沟通", "管理", "团队协作",
    "客户服务", "营销", "销售", "金融", "医疗", "保险",
}

GENERIC_PENDING_ROLE_TITLES = {
    "ai工程师", "ai开发工程师", "it工程师", "软件工程师", "开发工程师",
    "研发工程师", "算法工程师", "技术工程师", "项目工程师", "应用工程师",
}

# 仅用于“已有岗位能力更新”防误报。每组至少命中2项且覆盖能力簇一半以上才触发，
# 不据此创造新岗位名称。
ANCHORED_EXISTING_JOB_SKILLS = {
    "算法工程师": {
        "vLLM", "Inference Optimization", "LoRA", "Model Fine-tuning", "Transformer",
        "TensorRT", "Machine Learning", "Feature Engineering", "Deep Learning",
    },
    "AI应用开发工程师": {
        "MCP", "RAG", "LangChain", "LangGraph", "Agent", "Tool Calling",
        "FastAPI", "Flask", "Qwen", "DeepSeek",
    },
    "机器人工程师": {"ROS", "SLAM", "C++"},
    "网络工程师": {"SDN", "NFV", "OSPF"},
    "BI工程师": {"Power BI", "Tableau", "ERP"},
    "自动化工程师": {"MES", "ERP", "PLC"},
    "产品经理": {"Axure", "PRD", "Figma"},
    "嵌入式开发工程师": {"ARM", "SPI", "MCU"},
    "前端开发工程师": {"JavaScript", "Vue", "React"},
    "数据标注师": {"Data Annotation", "Label Studio", "CVAT"},
}


def anchored_existing_job(required_skill_names: Set[str]) -> Optional[Dict[str, Any]]:
    matches = []
    for job_name, anchor_skills in ANCHORED_EXISTING_JOB_SKILLS.items():
        overlap = required_skill_names & anchor_skills
        coverage = len(overlap) / max(len(required_skill_names), 1)
        if len(overlap) >= 2 and coverage >= 0.4:
            matches.append((len(overlap), coverage, job_name, sorted(overlap)))
    matches.sort(reverse=True)
    if not matches:
        return None
    overlap_count, coverage, job_name, overlap = matches[0]
    return {
        "job_name": job_name,
        "overlap_count": overlap_count,
        "coverage": coverage,
        "skills": overlap,
    }


@dataclass
class DiscoveryConfig:
    strict_historical_backtest: bool = True
    min_window_jds: int = 20
    low_confidence_window_jds: int = 50
    min_skill_df: int = 2
    min_edge_cooccurrence: int = 2
    max_edges_per_node: int = 10
    min_cluster_skills: int = 3
    max_cluster_skills: int = 30
    split_oversized_communities: bool = True
    oversized_split_resolutions: Tuple[float, ...] = (1.25, 1.5, 2.0, 3.0, 4.0, 6.0)
    min_cluster_support: int = 2
    min_candidate_support: int = 3
    min_candidate_companies: int = 2
    new_job_similarity_threshold: float = 0.30
    evolution_similarity_threshold: float = 0.55
    industry_job_coverage_threshold: float = 0.35
    baseline_top_k: int = 5
    enable_emerging_seed_clusters: bool = True
    emerging_seed_min_support: int = 20
    emerging_seed_min_lift: float = 2.0
    emerging_seed_neighbors: int = 5
    max_emerging_seed_clusters: int = 8
    demand_support_reference: int = 20
    demand_penetration_reference: float = 0.10
    market_diffusion_company_reference: int = 10
    low_independent_support_warning_max: int = 4


def clamp(value: float, low: float = 0.0, high: float = 1.0) -> float:
    return max(low, min(high, value))


def round6(value: Optional[float]) -> Optional[float]:
    return None if value is None else round(float(value), 6)


def load_records(path: Path) -> List[Dict[str, Any]]:
    if path.suffix.lower() == ".jsonl":
        records = []
        with path.open("r", encoding="utf-8") as handle:
            for line_no, line in enumerate(handle, start=1):
                line = line.strip()
                if not line:
                    continue
                try:
                    records.append(json.loads(line))
                except json.JSONDecodeError as exc:
                    raise ValueError(f"{path} 第 {line_no} 行不是合法 JSON") from exc
        return records

    with path.open("r", encoding="utf-8") as handle:
        data = json.load(handle)
    if isinstance(data, list):
        return data
    if isinstance(data, dict) and isinstance(data.get("records"), list):
        return data["records"]
    raise ValueError(f"无法识别归一化数据结构：{path}")


def write_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)


def csv_value(value: Any) -> Any:
    if isinstance(value, (list, tuple, set)):
        return "；".join(str(item) for item in value)
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    if value is None:
        return ""
    return value


def write_csv(path: Path, rows: Sequence[Dict[str, Any]], fieldnames: Sequence[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({name: csv_value(row.get(name)) for name in fieldnames})


def record_year(record: Dict[str, Any]) -> Optional[int]:
    try:
        return int(record.get("year"))
    except (TypeError, ValueError):
        return None


def duplicate_unit_key(record: Dict[str, Any], index: int) -> str:
    """Return a conservative identity for graph/statistical counting.

    Raw JD rows are retained as evidence.  Statistical discovery, however,
    must not give a repost several votes.  Upstream duplicate clusters take
    precedence; a content hash is the portable fallback; a JD id is used only
    when neither is available.
    """
    year = record_year(record)
    for field in ("duplicate_cluster_id", "content_hash"):
        value = str(record.get(field) or "").strip()
        if value:
            # A cross-year repost contributes at most once *per year*.
            return f"{year}:{field}:{value}"
    return f"{year}:jd_id:{str(record.get('jd_id') or f'row_{index}') }"


def duplicate_aware_records(records: Sequence[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Collapse reposts to one deterministic statistical unit, without loss of raw evidence."""
    grouped: Dict[str, List[Tuple[int, Dict[str, Any]]]] = defaultdict(list)
    for index, record in enumerate(records):
        grouped[duplicate_unit_key(record, index)].append((index, record))

    units: List[Dict[str, Any]] = []
    duplicate_rows = 0
    for unit_key, members in sorted(grouped.items()):
        members.sort(key=lambda item: (
            str(item[1].get("source_version_id") or ""),
            str(item[1].get("jd_id") or ""),
            item[0],
        ))
        representative = dict(members[0][1])
        member_records = [item[1] for item in members]
        member_ids = sorted({str(item.get("jd_id") or "") for item in member_records if item.get("jd_id")})
        member_companies = sorted({str(item.get("company") or "").strip() for item in member_records if str(item.get("company") or "").strip()})
        representative["discovery_unit_id"] = unit_key
        representative["duplicate_member_count"] = len(members)
        representative["duplicate_member_jd_ids"] = member_ids
        representative["duplicate_member_companies"] = member_companies
        units.append(representative)
        duplicate_rows += max(0, len(members) - 1)
    return units, {
        "raw_record_count": len(records),
        "independent_jd_unit_count": len(units),
        "duplicate_rows_excluded_from_statistics": duplicate_rows,
    }


def raw_statistical_records(records: Sequence[Dict[str, Any]]) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Expose one statistical unit per raw row for the frozen duplicate A/B baseline.

    This is experiment instrumentation only.  Production/default discovery remains
    duplicate-aware; callers must opt in explicitly through
    ``duplicate_aware_statistics=False``.
    """
    units: List[Dict[str, Any]] = []
    for index, record in enumerate(records):
        unit = dict(record)
        jd_id = str(record.get("jd_id") or f"row_{index}")
        company = str(record.get("company") or record.get("company_name") or "").strip()
        unit["discovery_unit_id"] = f"{record_year(record)}:raw:{jd_id}:{index}"
        unit["duplicate_member_count"] = 1
        unit["duplicate_member_jd_ids"] = [jd_id]
        unit["duplicate_member_companies"] = [company] if company else []
        units.append(unit)
    return units, {
        "raw_record_count": len(records),
        "independent_jd_unit_count": len(units),
        "duplicate_rows_excluded_from_statistics": 0,
    }


def strict_data_views(records: Sequence[Dict[str, Any]], target_year: int) -> Dict[str, List[Dict[str, Any]]]:
    """Build the three explicit time views used by a leakage-safe replay."""
    valid = [record for record in records if record_year(record) is not None]
    return {
        "as_of_records": [record for record in valid if record_year(record) <= target_year],
        "target_records": [record for record in valid if record_year(record) == target_year],
        "future_validation_records": [record for record in valid if record_year(record) > target_year],
        "historical_baseline_records": [record for record in valid if record_year(record) < target_year],
    }


def stable_candidate_fingerprint(
    target_year: int,
    skills: Iterable[str],
    source_channel: str = "skill_graph",
) -> str:
    payload = f"{target_year}|{source_channel}|" + "|".join(sorted(set(skills)))
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def skill_ids(record: Dict[str, Any]) -> Set[str]:
    return {str(item) for item in (record.get("unique_skill_ids") or []) if item}


def responsibility_ids(record: Dict[str, Any]) -> Set[str]:
    return {str(item) for item in (record.get("unique_responsibility_ids") or []) if item}


def build_vocab(records: Sequence[Dict[str, Any]]) -> Tuple[Dict[str, str], Dict[str, str], Dict[str, str]]:
    skills: Dict[str, str] = {}
    duties: Dict[str, str] = {}
    scenarios: Dict[str, str] = {}
    for record in records:
        for item in record.get("normalized_skills") or []:
            if item.get("skill_id") and item.get("standard_name"):
                skills[str(item["skill_id"])] = str(item["standard_name"])
        for item in record.get("normalized_responsibilities") or []:
            if item.get("responsibility_id") and item.get("standard_name"):
                duties[str(item["responsibility_id"])] = str(item["standard_name"])
        for item in record.get("normalized_scenarios") or []:
            if item.get("scenario_id") and item.get("standard_name"):
                scenarios[str(item["scenario_id"])] = str(item["standard_name"])
    return skills, duties, scenarios


def idf_weights(records: Sequence[Dict[str, Any]]) -> Dict[str, float]:
    document_frequency: Counter[str] = Counter()
    for record in records:
        document_frequency.update(skill_ids(record))
    total = max(len(records), 1)
    return {
        skill: math.log((total + 1) / (frequency + 1)) + 1.0
        for skill, frequency in document_frequency.items()
    }


def weighted_jaccard(left: Set[str], right: Set[str], weights: Dict[str, float]) -> float:
    union = left | right
    if not union:
        return 0.0
    intersection_weight = sum(weights.get(item, 1.0) for item in left & right)
    union_weight = sum(weights.get(item, 1.0) for item in union)
    return intersection_weight / union_weight if union_weight else 0.0


def ordinary_jaccard(left: Set[str], right: Set[str]) -> float:
    union = left | right
    return len(left & right) / len(union) if union else 0.0


def char_ngrams(text: str, width: int = 2) -> Set[str]:
    compact = re.sub(r"[\s\-_/（）()【】\[\]·]+", "", text.lower())
    if len(compact) <= width:
        return {compact} if compact else set()
    return {compact[index:index + width] for index in range(len(compact) - width + 1)}


def title_similarity(candidate_titles: Sequence[str], job_title: str) -> float:
    target = char_ngrams(job_title)
    return max((ordinary_jaccard(char_ngrams(title), target) for title in candidate_titles), default=0.0)


def build_year_graph(
    year_records: Sequence[Dict[str, Any]],
    global_idf: Dict[str, float],
    skill_names: Dict[str, str],
    config: DiscoveryConfig,
    duplicate_aware_statistics: bool = True,
) -> Dict[str, Any]:
    if duplicate_aware_statistics:
        year_records, _ = duplicate_aware_records(year_records)
    skill_documents: Dict[str, Set[str]] = defaultdict(set)
    pair_counts: Counter[Tuple[str, str]] = Counter()
    for index, record in enumerate(year_records):
        jd_id = str(record.get("discovery_unit_id") or record.get("jd_id") or f"row_{index}")
        current = sorted(skill_ids(record))
        for skill in current:
            skill_documents[skill].add(jd_id)
        pair_counts.update(itertools.combinations(current, 2))

    qualified = {
        skill for skill, documents in skill_documents.items()
        if len(documents) >= config.min_skill_df
    }
    total_documents = max(len(year_records), 1)
    raw_edges: List[Dict[str, Any]] = []
    for (left, right), cooccurrence in pair_counts.items():
        if left not in qualified or right not in qualified or cooccurrence < config.min_edge_cooccurrence:
            continue
        left_frequency = len(skill_documents[left])
        right_frequency = len(skill_documents[right])
        union = left_frequency + right_frequency - cooccurrence
        jaccard = cooccurrence / union if union else 0.0
        pmi = math.log((cooccurrence * total_documents) / (left_frequency * right_frequency))
        positive_pmi = max(pmi, 0.0)
        idf_factor = math.sqrt(global_idf.get(left, 1.0) * global_idf.get(right, 1.0))
        generic_penalty = 1.0
        if skill_names.get(left, left) in GENERIC_SKILLS:
            generic_penalty *= 0.55
        if skill_names.get(right, right) in GENERIC_SKILLS:
            generic_penalty *= 0.55
        weight = (
            math.log1p(cooccurrence)
            * idf_factor
            * (0.5 + 0.5 * jaccard)
            * (1.0 + positive_pmi)
            * generic_penalty
        )
        if positive_pmi <= 0 and jaccard < 0.15:
            continue
        raw_edges.append({
            "source": left,
            "target": right,
            "cooccurrence": cooccurrence,
            "jaccard": round6(jaccard),
            "pmi": round6(pmi),
            "weight": round6(weight),
        })

    # 每个节点仅保留最强的若干关系，降低通用技能造成的巨型社区。
    ranked_by_node: Dict[str, List[Tuple[float, Tuple[str, str]]]] = defaultdict(list)
    edge_lookup: Dict[Tuple[str, str], Dict[str, Any]] = {}
    for edge in raw_edges:
        key = tuple(sorted((edge["source"], edge["target"])))
        edge_lookup[key] = edge
        ranked_by_node[edge["source"]].append((edge["weight"], key))
        ranked_by_node[edge["target"]].append((edge["weight"], key))
    keep: Set[Tuple[str, str]] = set()
    for ranked in ranked_by_node.values():
        ranked.sort(key=lambda item: (-item[0], item[1]))
        keep.update(key for _, key in ranked[:config.max_edges_per_node])
    edges = [edge_lookup[key] for key in sorted(keep)]

    adjacency: Dict[str, Dict[str, float]] = defaultdict(dict)
    for edge in edges:
        left, right, weight = edge["source"], edge["target"], float(edge["weight"])
        adjacency[left][right] = weight
        adjacency[right][left] = weight
    nodes = sorted(adjacency)
    return {
        "nodes": nodes,
        "edges": edges,
        "adjacency": {node: dict(neighbors) for node, neighbors in adjacency.items()},
        "skill_document_frequency": {skill: len(skill_documents[skill]) for skill in nodes},
    }


def louvain_local_moving(
    adjacency: Dict[str, Dict[str, float]],
    max_passes: int = 50,
    resolution: float = 1.0,
) -> List[Set[str]]:
    """执行 Louvain 第一阶段的确定性局部模块度优化。"""
    nodes = sorted(adjacency)
    if not nodes:
        return []
    strengths = {node: sum(adjacency[node].values()) for node in nodes}
    total_edge_weight = sum(strengths.values()) / 2.0
    if total_edge_weight <= 0:
        return [{node} for node in nodes]

    community = {node: node for node in nodes}
    community_totals = dict(strengths)
    denominator = 2.0 * total_edge_weight
    for _ in range(max_passes):
        moved = False
        for node in sorted(nodes, key=lambda item: (-strengths[item], item)):
            current = community[node]
            node_strength = strengths[node]
            neighboring_weights: Counter[str] = Counter()
            for neighbor, weight in adjacency[node].items():
                neighboring_weights[community[neighbor]] += weight

            community_totals[current] -= node_strength
            candidates = set(neighboring_weights) | {current}
            best = current
            best_gain = neighboring_weights.get(current, 0.0) - resolution * community_totals.get(current, 0.0) * node_strength / denominator
            for candidate in sorted(candidates):
                gain = neighboring_weights.get(candidate, 0.0) - resolution * community_totals.get(candidate, 0.0) * node_strength / denominator
                if gain > best_gain + 1e-12:
                    best, best_gain = candidate, gain
            community[node] = best
            community_totals[best] = community_totals.get(best, 0.0) + node_strength
            moved = moved or best != current
        if not moved:
            break

    groups: Dict[str, Set[str]] = defaultdict(set)
    for node, label in community.items():
        groups[label].add(node)
    return sorted(groups.values(), key=lambda group: (-len(group), sorted(group)))


def induced_adjacency(
    adjacency: Dict[str, Dict[str, float]],
    nodes: Set[str],
) -> Dict[str, Dict[str, float]]:
    return {
        node: {neighbor: weight for neighbor, weight in adjacency.get(node, {}).items() if neighbor in nodes}
        for node in sorted(nodes)
    }


def fallback_weighted_partition(
    adjacency: Dict[str, Dict[str, float]],
    nodes: Set[str],
    max_size: int,
) -> List[Set[str]]:
    """当高分辨率Louvain仍不分裂时，按局部连接强度做确定性容量分区。"""
    group_count = max(2, math.ceil(len(nodes) / max(max_size, 1)))
    ranked = sorted(
        nodes,
        key=lambda node: (-sum(adjacency.get(node, {}).values()), node),
    )
    groups: List[Set[str]] = [{node} for node in ranked[:group_count]]
    for node in ranked[group_count:]:
        eligible = [index for index, group in enumerate(groups) if len(group) < max_size]
        best_index = max(
            eligible,
            key=lambda index: (
                sum(adjacency.get(node, {}).get(member, 0.0) for member in groups[index]),
                -len(groups[index]),
                -index,
            ),
        )
        groups[best_index].add(node)
    return groups


def split_oversized_community(
    adjacency: Dict[str, Dict[str, float]],
    skills: Set[str],
    max_size: int,
    resolutions: Sequence[float],
    min_size: int = 3,
) -> List[Tuple[Set[str], float, bool]]:
    """递归细分超大社区，返回(子社区、使用分辨率、是否发生细分)。"""
    queue: List[Tuple[Set[str], float, bool]] = [(set(skills), 1.0, False)]
    result: List[Tuple[Set[str], float, bool]] = []
    while queue:
        group, inherited_resolution, was_split = queue.pop(0)
        if len(group) <= max_size:
            result.append((group, inherited_resolution, was_split))
            continue
        subgraph = induced_adjacency(adjacency, group)
        partition_candidates: List[Tuple[List[Set[str]], float]] = []
        for resolution in resolutions:
            parts = louvain_local_moving(subgraph, resolution=resolution)
            if len(parts) > 1 and max(map(len, parts)) < len(group):
                partition_candidates.append((parts, resolution))
        partition_candidates.append((fallback_weighted_partition(subgraph, group, max_size), -1.0))
        expected_parts = max(2, math.ceil(len(group) / max(max_size, 1)))

        def partition_score(item: Tuple[List[Set[str]], float]) -> Tuple[float, ...]:
            parts, _ = item
            oversized = sum(max(0, len(part) - max_size) for part in parts)
            undersized = sum(len(part) for part in parts if len(part) < min_size)
            fragmentation = max(0, len(parts) - expected_parts)
            sizes = [len(part) for part in parts]
            imbalance = max(sizes) - min(sizes)
            internal_weight = sum(
                subgraph.get(left, {}).get(right, 0.0)
                for part in parts
                for left, right in itertools.combinations(sorted(part), 2)
            )
            return (oversized, undersized, fragmentation, imbalance, -internal_weight)

        selected = min(partition_candidates, key=partition_score)
        parts, used_resolution = selected
        for part in parts:
            queue.append((part, used_resolution, True))
    return sorted(result, key=lambda item: (-len(item[0]), sorted(item[0])))


def supporting_records(records: Sequence[Dict[str, Any]], cluster_skills: Set[str]) -> List[Dict[str, Any]]:
    # run_pipeline marks already-collapsed units.  Re-collapsing the entire
    # target window once per community turns candidate generation into an
    # avoidable O(communities * records) grouping workload.
    units = list(records) if records and records[0].get("discovery_unit_id") else duplicate_aware_records(records)[0]
    return [record for record in units if len(skill_ids(record) & cluster_skills) >= 2]


def cluster_cohesion(cluster_skills: Set[str], adjacency: Dict[str, Dict[str, float]]) -> Tuple[float, float]:
    possible = len(cluster_skills) * (len(cluster_skills) - 1) / 2
    weights = []
    for left, right in itertools.combinations(sorted(cluster_skills), 2):
        if right in adjacency.get(left, {}):
            weights.append(adjacency[left][right])
    density = len(weights) / possible if possible else 0.0
    mean_weight = sum(weights) / len(weights) if weights else 0.0
    strength_score = 1.0 - math.exp(-mean_weight / 3.0)
    return density, 0.5 * density + 0.5 * strength_score


def top_set(records: Sequence[Dict[str, Any]], getter: Any, limit: int = 12) -> Set[str]:
    counter: Counter[str] = Counter()
    for record in records:
        counter.update(getter(record))
    return {item for item, _ in counter.most_common(limit)}


def discover_year_clusters(
    year: int,
    year_records: Sequence[Dict[str, Any]],
    graph: Dict[str, Any],
    config: DiscoveryConfig,
    duplicate_aware_statistics: bool = True,
) -> List[Dict[str, Any]]:
    if duplicate_aware_statistics:
        year_records, _ = duplicate_aware_records(year_records)
    communities = louvain_local_moving(graph["adjacency"])
    clusters = []
    expanded_communities: List[Tuple[Set[str], float, bool, int]] = []
    for community in communities:
        if len(community) > config.max_cluster_skills and config.split_oversized_communities:
            expanded_communities.extend(
                (skills, resolution, split, len(community))
                for skills, resolution, split in split_oversized_community(
                    graph["adjacency"], community, config.max_cluster_skills,
                    config.oversized_split_resolutions, config.min_cluster_skills,
                )
            )
        else:
            expanded_communities.append((community, 1.0, False, len(community)))
    for skills, split_resolution, was_split, parent_size in expanded_communities:
        if len(skills) < config.min_cluster_skills or len(skills) > config.max_cluster_skills:
            continue
        support = supporting_records(year_records, skills)
        if len(support) < config.min_cluster_support:
            continue
        density, cohesion = cluster_cohesion(skills, graph["adjacency"])
        jobs = sorted({
            str(r.get("standard_job_name")) for r in support
            if r.get("standard_job_name") and not r.get("job_is_pending")
        })
        companies = sorted({str(r.get("company")) for r in support if r.get("company")})
        clusters.append({
            "year": year,
            "cluster_id": "",
            "skills": sorted(skills),
            "duties": sorted(top_set(support, responsibility_ids, limit=12)),
            "support_jd_ids": sorted(str(r.get("jd_id")) for r in support),
            "support_count": len(support),
            "job_names": jobs,
            "company_names": companies,
            "density": round6(density),
            "cohesion": round6(cohesion),
            "cluster_method": "louvain",
            "community_split": was_split,
            "parent_community_size": parent_size,
            "split_resolution": split_resolution,
        })
    clusters.sort(key=lambda row: (-row["support_count"], -row["cohesion"], row["skills"]))
    for index, cluster in enumerate(clusters, start=1):
        cluster["cluster_id"] = f"CLUSTER_{year}_{index:03d}"
    return clusters


def discover_emerging_seed_clusters(
    year: int,
    year_records: Sequence[Dict[str, Any]],
    prior_records: Sequence[Dict[str, Any]],
    graph: Dict[str, Any],
    existing_clusters: Sequence[Dict[str, Any]],
    skill_names: Dict[str, str],
    config: DiscoveryConfig,
    duplicate_aware_statistics: bool = True,
) -> List[Dict[str, Any]]:
    """补充 Louvain 容易吞没的新兴技能局部簇。

    新兴技术往往与 Python、LLM 等大社区强连接。若只保留完整社区，它可能因为社区
    过大或核心技能占比不足而消失。这里先按目标窗口相对历史窗口的频率增幅选择通用
    “种子技能”，再构造以种子为锚点的局部邻域；不针对 Agent 写死候选。
    """
    if not config.enable_emerging_seed_clusters or not prior_records:
        return []
    if duplicate_aware_statistics:
        year_records, _ = duplicate_aware_records(year_records)
        prior_records, _ = duplicate_aware_records(prior_records)
    target_df: Counter[str] = Counter()
    prior_df: Counter[str] = Counter()
    for record in year_records:
        target_df.update(skill_ids(record))
    for record in prior_records:
        prior_df.update(skill_ids(record))
    target_total = max(len(year_records), 1)
    prior_total = max(len(prior_records), 1)
    ranked_seeds = []
    for seed in graph["nodes"]:
        count = target_df[seed]
        if count < config.emerging_seed_min_support:
            continue
        if skill_names.get(seed, seed) in GENERIC_SKILLS:
            continue
        target_rate = (count + 1.0) / (target_total + 100.0)
        prior_rate = (prior_df[seed] + 1.0) / (prior_total + 100.0)
        lift = target_rate / prior_rate
        if lift < config.emerging_seed_min_lift:
            continue
        emergence_score = math.log2(lift) * math.log1p(count)
        ranked_seeds.append((emergence_score, lift, count, seed))
    ranked_seeds.sort(key=lambda item: (-item[0], -item[2], item[3]))

    clusters: List[Dict[str, Any]] = []
    known_skill_sets = [set(row["skills"]) for row in existing_clusters]
    for emergence_score, lift, count, seed in ranked_seeds:
        neighbors = sorted(
            graph["adjacency"].get(seed, {}).items(),
            key=lambda item: (-item[1], item[0]),
        )[:config.emerging_seed_neighbors]
        skills = {seed, *(neighbor for neighbor, _ in neighbors)}
        if len(skills) < config.min_cluster_skills:
            continue
        if any(ordinary_jaccard(skills, known) >= 0.45 for known in known_skill_sets):
            continue
        # 以种子为锚：避免把“RAG+LLM但没有Agent”的记录计入Agent局部簇。
        support = [
            record for record in year_records
            if seed in skill_ids(record) and len(skill_ids(record) & skills) >= 2
        ]
        if len(support) < max(config.min_cluster_support, config.min_candidate_support):
            continue
        density, cohesion = cluster_cohesion(skills, graph["adjacency"])
        jobs = sorted({
            str(record.get("standard_job_name")) for record in support
            if record.get("standard_job_name") and not record.get("job_is_pending")
        })
        companies = sorted({str(record.get("company")) for record in support if record.get("company")})
        cluster = {
            "year": year,
            "cluster_id": f"EMERGING_{year}_{len(clusters) + 1:03d}",
            "skills": sorted(skills),
            "duties": sorted(top_set(support, responsibility_ids, limit=12)),
            "support_jd_ids": sorted(str(record.get("jd_id")) for record in support),
            "support_count": len(support),
            "job_names": jobs,
            "company_names": companies,
            "density": round6(density),
            "cohesion": round6(cohesion),
            "cluster_method": "emerging_seed_ego",
            "seed_skill_id": seed,
            "seed_skill_name": skill_names.get(seed, seed),
            "seed_target_df": count,
            "seed_prior_df": prior_df[seed],
            "seed_lift": round6(lift),
            "emergence_score": round6(emergence_score),
        }
        clusters.append(cluster)
        known_skill_sets.append(skills)
        if len(clusters) >= config.max_emerging_seed_clusters:
            break
    return clusters


def baseline_rows(records: Sequence[Dict[str, Any]], skill_names: Dict[str, str], duty_names: Dict[str, str]) -> List[Dict[str, Any]]:
    grouped: Dict[Tuple[int, str, str], List[Dict[str, Any]]] = defaultdict(list)
    for record in records:
        year = record_year(record)
        job_id = record.get("standard_job_id")
        job_name = record.get("standard_job_name")
        if year is not None and job_id and job_name and not record.get("job_is_pending"):
            grouped[(year, str(job_id), str(job_name))].append(record)
    rows = []
    for (year, job_id, job_name), group in sorted(grouped.items()):
        skill_counter: Counter[str] = Counter()
        duty_counter: Counter[str] = Counter()
        for record in group:
            skill_counter.update(skill_ids(record))
            duty_counter.update(responsibility_ids(record))
        rows.append({
            "year": year,
            "standard_job_id": job_id,
            "standard_job_name": job_name,
            "support_jd_count": len(group),
            "skill_ids": [item for item, _ in skill_counter.most_common(20)],
            "skill_names": [skill_names.get(item, item) for item, _ in skill_counter.most_common(20)],
            "responsibility_ids": [item for item, _ in duty_counter.most_common(15)],
            "responsibility_names": [duty_names.get(item, item) for item, _ in duty_counter.most_common(15)],
        })
    return rows


def comparison_baselines(records: Sequence[Dict[str, Any]], before_year: int) -> List[Dict[str, Any]]:
    eligible = [record for record in records if (record_year(record) or 9999) < before_year]
    # A target-window fallback is future/target leakage in a historical replay.
    # No baseline is preferable to silently comparing a candidate with itself.
    used_fallback = False
    grouped: Dict[Tuple[str, str], List[Dict[str, Any]]] = defaultdict(list)
    for record in eligible:
        if (
            record.get("standard_job_id")
            and record.get("standard_job_name")
            and not record.get("job_is_pending")
        ):
            grouped[(str(record["standard_job_id"]), str(record["standard_job_name"]))].append(record)
    baselines = []
    for (job_id, job_name), group in grouped.items():
        skill_counter: Counter[str] = Counter()
        duty_counter: Counter[str] = Counter()
        for record in group:
            skill_counter.update(skill_ids(record))
            duty_counter.update(responsibility_ids(record))
        minimum = max(1, math.ceil(len(group) * 0.20))
        skills = {item for item, count in skill_counter.items() if count >= minimum}
        duties = {item for item, count in duty_counter.items() if count >= minimum}
        if not skills:
            skills = {item for item, _ in skill_counter.most_common(12)}
        baselines.append({
            "job_id": job_id,
            "job_name": job_name,
            "skills": skills,
            "duties": duties,
            "support_count": len(group),
            "fallback_used": used_fallback,
        })
    return baselines


def cluster_temporal_metrics(
    cluster: Dict[str, Any],
    prior_records: Sequence[Dict[str, Any]],
    target_window_jd_count: int,
    duplicate_aware_statistics: bool = True,
) -> Dict[str, float]:
    prior_units = (
        duplicate_aware_records(prior_records)[0]
        if duplicate_aware_statistics else list(prior_records)
    )
    prior_support = supporting_records(prior_units, set(cluster["skills"]))
    target_support = int(cluster["support_count"])
    prior_total = len(prior_units)
    target_rate = (target_support + 1.0) / (max(target_window_jd_count, 1) + 100.0)
    prior_rate = (len(prior_support) + 1.0) / (max(prior_total, 1) + 100.0)
    lift = target_rate / prior_rate
    lift_component = clamp(math.log2(max(lift, 1.0)) / 2.0)
    share_component = max((target_rate - prior_rate) / target_rate, 0.0) if target_rate else 0.0
    return {
        "target_support_count": target_support,
        "prior_support_count": len(prior_support),
        "target_rate": round6(target_rate) or 0.0,
        "prior_rate": round6(prior_rate) or 0.0,
        "lift": round6(lift) or 0.0,
        "lift_component": round6(lift_component) or 0.0,
        "share_component": round6(share_component) or 0.0,
        "emergence_score": round6(0.6 * lift_component + 0.4 * share_component) or 0.0,
    }


def clean_title(title: str) -> str:
    title = re.sub(r"\([^)]*\)|（[^）]*）|\[[^]]*\]|【[^】]*】", "", title or "")
    title = re.sub(r"\s+", " ", title).strip(" -_/；，,")
    return title[:60]


def candidate_aliases(records: Sequence[Dict[str, Any]], limit: int = 5) -> List[str]:
    counter = Counter(clean_title(str(record.get("raw_job_title") or "")) for record in records)
    return [title for title, _ in counter.most_common(limit) if title]


def pending_role_title_evidence(records: Sequence[Dict[str, Any]]) -> Dict[str, Any]:
    """Measure independent title evidence for calling a skill cluster a new role.

    A skill co-occurrence community is an ability signal, not by itself a role.  A
    potential new role therefore needs repeated *unmapped* title evidence across
    companies.  Mapped titles are deliberately excluded: they are evidence for an
    existing role gaining skills.
    """

    title_jds: Dict[str, Set[str]] = defaultdict(set)
    title_companies: Dict[str, Set[str]] = defaultdict(set)
    title_display: Dict[str, Counter[str]] = defaultdict(Counter)
    pending_jd_ids: Set[str] = set()
    pending_companies: Set[str] = set()
    for record in records:
        if not record.get("job_is_pending"):
            continue
        title = clean_title(str(record.get("raw_job_title") or ""))
        if not title:
            continue
        title_key = title.casefold()
        title_display[title_key][title] += 1
        jd_id = str(record.get("jd_id") or "")
        company = str(record.get("company") or "").strip()
        if jd_id:
            pending_jd_ids.add(jd_id)
            title_jds[title_key].add(jd_id)
        if company:
            pending_companies.add(company)
            title_companies[title_key].add(company)

    repeated_titles = []
    repeated_generic_titles = []
    for title_key in title_jds:
        jd_count = len(title_jds[title_key])
        company_count = len(title_companies[title_key])
        if jd_count >= 3 and company_count >= 2:
            title = title_display[title_key].most_common(1)[0][0]
            row = {
                "title": title,
                "title_key": title_key,
                "support_jd_count": jd_count,
                "support_company_count": company_count,
            }
            if title_key in GENERIC_PENDING_ROLE_TITLES:
                repeated_generic_titles.append(row)
            else:
                repeated_titles.append(row)
    repeated_titles.sort(
        key=lambda row: (-row["support_company_count"], -row["support_jd_count"], row["title"])
    )
    return {
        "pending_support_jd_count": len(pending_jd_ids),
        "pending_support_company_count": len(pending_companies),
        "repeated_cross_company_titles": repeated_titles[:10],
        "rejected_generic_titles": repeated_generic_titles[:10],
        "role_title_evidence_passed": bool(repeated_titles),
        "rule": "同一非泛化未归一化岗位名至少3个JD且覆盖至少2家企业",
    }


def match_existing_position_title(
    role_title_evidence: Dict[str, Any],
    position_alias_index: Dict[str, str],
) -> Optional[Dict[str, Any]]:
    """Return an exact existing-position collision for repeated pending titles.

    Only repeated, cross-company *pending* titles participate.  Candidate
    aliases from already-normalized records are deliberately ignored because a
    broad capability cluster can legitimately span several existing jobs.
    """

    matches = []
    for row in role_title_evidence.get("repeated_cross_company_titles") or []:
        raw_title = str(row.get("title") or "").strip()
        existing_job = position_alias_index.get(normalize_position_name(raw_title))
        if not existing_job:
            continue
        matches.append({
            "matched_title": raw_title,
            "existing_standard_job": existing_job,
            "support_jd_count": int(row.get("support_jd_count") or 0),
            "support_company_count": int(row.get("support_company_count") or 0),
        })
    if not matches:
        return None
    matches.sort(key=lambda row: (
        -row["support_company_count"], -row["support_jd_count"], row["matched_title"]
    ))
    return matches[0]


def top_frequency_items(records: Sequence[Dict[str, Any]], getter: Any) -> Counter[str]:
    counter: Counter[str] = Counter()
    for record in records:
        counter.update(getter(record))
    return counter


def evidence_for_candidate(
    candidate_id: str,
    records: Sequence[Dict[str, Any]],
    required_skills: Sequence[str],
    core_duties: Sequence[str],
    limit: int = 8,
) -> List[Dict[str, Any]]:
    selected = []
    seen: Set[Tuple[str, str, str]] = set()
    required = set(required_skills)
    duties = set(core_duties)
    for record in sorted(records, key=lambda row: (-(record_year(row) or 0), str(row.get("jd_id")))):
        for item in record.get("normalized_skills") or []:
            if item.get("skill_id") not in required or not item.get("evidence"):
                continue
            key = (str(record.get("jd_id")), "技能", str(item.get("skill_id")))
            if key in seen:
                continue
            seen.add(key)
            selected.append({
                "evidence_id": f"{candidate_id}_EV{len(selected) + 1:02d}",
                "candidate_id": candidate_id,
                "jd_id": record.get("jd_id"),
                "year": record_year(record),
                "raw_job_title": record.get("raw_job_title"),
                "evidence_type": "技能",
                "standard_item": item.get("standard_name"),
                "evidence_text": item.get("evidence"),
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
            if len(selected) >= limit:
                return selected
        for item in record.get("normalized_responsibilities") or []:
            if item.get("responsibility_id") not in duties or not item.get("evidence"):
                continue
            key = (str(record.get("jd_id")), "职责", str(item.get("responsibility_id")))
            if key in seen:
                continue
            seen.add(key)
            selected.append({
                "evidence_id": f"{candidate_id}_EV{len(selected) + 1:02d}",
                "candidate_id": candidate_id,
                "jd_id": record.get("jd_id"),
                "year": record_year(record),
                "raw_job_title": record.get("raw_job_title"),
                "evidence_type": "职责",
                "standard_item": item.get("standard_name"),
                "evidence_text": item.get("evidence"),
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
            if len(selected) >= limit:
                return selected
    return selected


def score_candidate(
    cluster: Dict[str, Any],
    nearest_similarity: float,
    support_records: Sequence[Dict[str, Any]],
    evidence: Sequence[Dict[str, Any]],
    window_jd_count: int,
) -> Dict[str, float]:
    penetration = cluster["support_count"] / max(window_jd_count, 1)
    demand_strength = 0.5 * clamp(cluster["support_count"] / 20.0) + 0.5 * clamp(penetration / 0.10)
    novelty = clamp(1.0 - nearest_similarity)
    companies = {str(record.get("company")) for record in support_records if record.get("company")}
    jobs = {
        str(record.get("standard_job_name")) for record in support_records
        if record.get("standard_job_name") and not record.get("job_is_pending")
    }
    if companies:
        universality = 0.6 * clamp(len(jobs) / 5.0) + 0.4 * clamp(len(companies) / 10.0)
    else:
        universality = clamp(len(jobs) / 5.0)
    cohesion = clamp(float(cluster["cohesion"]))
    independence = clamp(0.5 * novelty + 0.5 * cohesion)
    extraction_values = [
        float(item["extraction_confidence"])
        for item in evidence
        if item.get("extraction_confidence") not in (None, "")
    ]
    extraction_quality = sum(extraction_values) / len(extraction_values) if extraction_values else 0.5
    sample_adequacy = clamp(cluster["support_count"] / 20.0)
    evidence_coverage = clamp(len({item["jd_id"] for item in evidence}) / 4.0)
    credibility = 0.4 * sample_adequacy + 0.3 * extraction_quality + 0.3 * evidence_coverage
    dimensions = {
        "demand_strength": demand_strength,
        "novelty": novelty,
        "cohesion": cohesion,
        "universality": universality,
        "independence": independence,
        "credibility": credibility,
    }
    dimensions["overall"] = sum(dimensions.values()) / 6.0
    return {key: round(value, 4) for key, value in dimensions.items()}


def effective_company_support(
    support_records: Sequence[Dict[str, Any]],
) -> Tuple[float, Dict[str, float], bool]:
    """Return copy-aware company support using the v3.0 fractional rule."""
    company_weights: Dict[str, float] = defaultdict(float)
    cross_company_copy_risk = False
    for record in support_records:
        companies = {
            str(value).strip()
            for value in (
                list(record.get("duplicate_member_companies") or [])
                + [record.get("company") or record.get("company_name") or ""]
            )
            if str(value).strip()
        }
        if not companies:
            continue
        if len(companies) > 1:
            cross_company_copy_risk = True
        contribution = 1.0 / len(companies)
        for company in companies:
            company_weights[company] = min(1.0, company_weights[company] + contribution)
    return sum(company_weights.values()), dict(company_weights), cross_company_copy_risk


def unified_score_v2(
    cluster: Dict[str, Any],
    nearest_skill_similarity: Optional[float],
    support_records: Sequence[Dict[str, Any]],
    evidence: Sequence[Dict[str, Any]],
    window_jd_count: int,
    temporal: Dict[str, float],
    historical_baseline_available: bool,
    config: DiscoveryConfig,
    include_diagnostics: bool = False,
) -> Any:
    """Five discovery dimensions; data-quality risks stay outside the score."""
    support = int(cluster["support_count"])
    penetration = support / max(window_jd_count, 1)
    demand = 0.5 * clamp(math.log1p(support) / math.log1p(config.demand_support_reference))
    demand += 0.5 * clamp(math.log1p(penetration * 1000.0) / math.log1p(config.demand_penetration_reference * 1000.0))
    emergence = float(temporal["emergence_score"])
    cohesion = clamp(float(cluster["cohesion"]))
    skill_novelty = (
        clamp(1.0 - float(nearest_skill_similarity))
        if historical_baseline_available and nearest_skill_similarity is not None
        else None
    )
    effective_support, company_weights, cross_company_copy_risk = effective_company_support(support_records)
    raw_companies = {
        str(value).strip()
        for record in support_records
        for value in (
            list(record.get("duplicate_member_companies") or [])
            + [record.get("company") or record.get("company_name") or ""]
        )
        if str(value).strip()
    }
    market_diffusion = clamp(
        math.log1p(effective_support) / math.log1p(config.market_diffusion_company_reference)
    )
    dimensions: Dict[str, Optional[float]] = {
        "demand": demand,
        "emergence": emergence,
        "cohesion": cohesion,
        "skill_novelty": skill_novelty,
        "market_diffusion": market_diffusion,
    }
    dimensions["overall"] = (
        sum(float(value) for value in dimensions.values()) / len(dimensions)
        if skill_novelty is not None else None
    )
    flags: List[str] = []
    if config.min_window_jds <= window_jd_count < config.low_confidence_window_jds:
        flags.append("LOW_WINDOW_SIZE")
    if config.min_candidate_support <= support <= config.low_independent_support_warning_max:
        flags.append("LOW_INDEPENDENT_SUPPORT")
    if effective_support < 2.0:
        flags.append("SINGLE_COMPANY_SUPPORT")
    if effective_support and max(company_weights.values(), default=0.0) / effective_support >= 0.75:
        flags.append("HIGH_COMPANY_CONCENTRATION")
    if cross_company_copy_risk:
        flags.append("CROSS_COMPANY_COPY_RISK")
    raw_support = sum(int(record.get("duplicate_member_count") or 1) for record in support_records)
    if raw_support >= max(2 * support, support + 3):
        flags.append("HIGH_COPY_INFLATION")
    if any(str(record.get("duplicate_relation") or "") == "SHARED_TEMPLATE_REVIEW" for record in support_records):
        flags.append("SHARED_TEMPLATE_RISK")
    if not historical_baseline_available:
        flags.append("NO_HISTORICAL_BASELINE")
    if temporal["prior_support_count"] == 0:
        flags.append("NO_PRIOR_SUPPORT_FOR_EMERGENCE")
    if any(not str(record.get("company") or record.get("company_name") or "").strip() for record in support_records):
        flags.append("MISSING_COMPANY_METADATA")
    sources = {
        str(record.get("source_name") or "").strip()
        for record in support_records if str(record.get("source_name") or "").strip()
    }
    if len(sources) == 1 and support >= config.min_candidate_support:
        flags.append("SOURCE_CONCENTRATED")
    if any(int(record.get("duplicate_member_count") or 1) > 1 for record in support_records):
        flags.append("REPOSTS_COLLAPSED_FOR_STATISTICS")
    confidences = [
        float(item.get("confidence"))
        for record in support_records
        for item in (record.get("normalized_skills") or [])
        if item.get("confidence") is not None
    ]
    if confidences and sum(confidences) / len(confidences) < 0.6:
        flags.append("LOW_EXTRACTION_CONFIDENCE")
    if len({item["jd_id"] for item in evidence}) < min(3, support):
        flags.append("LIMITED_EVIDENCE_COVERAGE")
    diagnostics = {
        "raw_support": raw_support,
        "independent_support": support,
        "penetration": round6(penetration),
        "p1000": round6(penetration * 1000.0),
        "legacy_demand": round6(0.5 * clamp(support / 20.0) + 0.5 * clamp(penetration / 0.10)),
        "v2_demand": round6(demand),
        "raw_company_count": len(raw_companies),
        "effective_company_support": round6(effective_support),
        "company_weights": {key: round6(value) for key, value in sorted(company_weights.items())},
        "cross_company_copy_risk": cross_company_copy_risk,
    }
    result = (
        {key: (None if value is None else round(float(value), 4)) for key, value in dimensions.items()},
        sorted(set(flags)),
    )
    return (*result, diagnostics) if include_diagnostics else result


def evaluate_cluster(
    cluster: Dict[str, Any],
    records: Sequence[Dict[str, Any]],
    record_lookup: Dict[str, Dict[str, Any]],
    idf: Dict[str, float],
    skill_names: Dict[str, str],
    duty_names: Dict[str, str],
    scenario_names: Dict[str, str],
    target_year: int,
    target_records: Sequence[Dict[str, Any]],
    config: DiscoveryConfig,
    candidate_index: int,
    position_alias_index: Optional[Dict[str, str]] = None,
    prior_records: Optional[Sequence[Dict[str, Any]]] = None,
    historical_role_baselines: Optional[Sequence[Dict[str, Any]]] = None,
    duplicate_aware_statistics: bool = True,
) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
    support_records = [record_lookup[jd_id] for jd_id in cluster["support_jd_ids"] if jd_id in record_lookup]
    aliases = candidate_aliases(support_records)

    cluster_skills = set(cluster["skills"])
    skill_frequency = top_frequency_items(
        support_records,
        lambda record: skill_ids(record) & cluster_skills,
    )
    duty_frequency = top_frequency_items(support_records, responsibility_ids)
    scenario_frequency = top_frequency_items(
        support_records,
        lambda record: {str(item) for item in (record.get("unique_scenario_ids") or []) if item},
    )
    support_count = max(len(support_records), 1)
    role_title_evidence = pending_role_title_evidence(support_records)
    existing_title_match = match_existing_position_title(
        role_title_evidence, position_alias_index or {}
    )
    required_skills = [item for item, count in skill_frequency.most_common() if count / support_count >= 0.50][:8]
    if len(required_skills) < 3:
        required_skills = [item for item, _ in skill_frequency.most_common(5)]
    bonus_skills = [item for item, count in skill_frequency.most_common() if item not in required_skills and count / support_count >= 0.20][:8]
    core_duties = [item for item, _ in duty_frequency.most_common(6)]
    scenarios = [item for item, _ in scenario_frequency.most_common(5)]

    top_skill_names = [skill_names.get(item, item) for item in required_skills[:3]]
    tentative_name = " + ".join(top_skill_names) + "能力簇（待审核命名）"
    candidate_id = f"CAND_AUTO_{candidate_index:03d}"
    evidence = evidence_for_candidate(candidate_id, support_records, required_skills, core_duties)

    baselines = list(historical_role_baselines) if historical_role_baselines is not None else comparison_baselines(records, target_year)
    comparisons = []
    cluster_duties = set(cluster["duties"])
    title_inputs = [tentative_name] + aliases
    for baseline in baselines:
        sim_skill = weighted_jaccard(cluster_skills, baseline["skills"], idf)
        coverage_denominator = sum(idf.get(item, 1.0) for item in cluster_skills)
        coverage = (
            sum(idf.get(item, 1.0) for item in cluster_skills & baseline["skills"]) / coverage_denominator
            if coverage_denominator else 0.0
        )
        sim_duty = ordinary_jaccard(cluster_duties, baseline["duties"])
        sim_title = title_similarity(title_inputs, baseline["job_name"])
        sim_final = 0.45 * sim_skill + 0.25 * coverage + 0.20 * sim_duty + 0.10 * sim_title
        skill_similarity = 0.64 * sim_skill + 0.36 * coverage
        comparisons.append({
            "job_id": baseline["job_id"],
            "job_name": baseline["job_name"],
            "sim_skill": sim_skill,
            "coverage_cluster": coverage,
            "sim_duty": sim_duty,
            "sim_title": sim_title,
            "sim_final": sim_final,
            "skill_similarity": skill_similarity,
            "baseline_fallback_used": baseline["fallback_used"],
        })
    comparisons.sort(key=lambda row: (-row["sim_final"], row["job_name"]))
    nearest = comparisons[0] if comparisons else {
        "job_id": "", "job_name": "无可用岗位基线", "sim_skill": 0.0,
        "coverage_cluster": 0.0, "sim_duty": 0.0, "sim_title": 0.0,
        "sim_final": 0.0, "skill_similarity": None, "baseline_fallback_used": True,
    }
    nearest_skill = min(
        comparisons,
        key=lambda row: (-row["skill_similarity"], row["job_name"]),
        default=nearest,
    )

    distinct_jobs = {
        str(record.get("standard_job_name")) for record in support_records
        if record.get("standard_job_name") and not record.get("job_is_pending")
    }
    all_jobs = {
        str(record.get("standard_job_name")) for record in target_records
        if record.get("standard_job_name") and not record.get("job_is_pending")
    }
    job_coverage_ratio = len(distinct_jobs) / max(len(all_jobs), 1)
    cluster_skill_names = {skill_names.get(item, item) for item in required_skills}
    anchored_existing = anchored_existing_job(cluster_skill_names)
    window_ok = len(target_records) >= config.min_window_jds
    support_ok = cluster["support_count"] >= config.min_candidate_support
    llm_required = False
    if not window_ok or not support_ok:
        classification = "证据不足/观察中"
        reason = "目标窗口样本量或能力簇独立支持量未达到硬门槛。"
        decision_source = "rule"
    elif existing_title_match:
        classification = "既有岗位能力更新"
        reason = (
            f"跨企业重复岗位名“{existing_title_match['matched_title']}”已是现有岗位"
            f"“{existing_title_match['existing_standard_job']}”的标准名或别名；"
            "该技能簇只能作为既有岗位能力更新，禁止进入新岗位判定。"
        )
        decision_source = "existing_position_alias_guardrail"
    elif job_coverage_ratio >= config.industry_job_coverage_threshold and len(distinct_jobs) >= 4:
        classification = "行业普遍能力趋势"
        reason = "能力簇分布在较多既有岗位中，尚未形成独立岗位边界。"
        decision_source = "rule"
    elif anchored_existing:
        classification = "既有岗位能力更新"
        reason = (
            f"能力簇命中既有岗位“{anchored_existing['job_name']}”的稳定技能锚点："
            + "、".join(anchored_existing["skills"])
        )
        decision_source = "skill_anchor_guardrail"
    elif nearest["sim_final"] >= config.evolution_similarity_threshold:
        classification = "既有岗位能力更新"
        reason = f"与既有岗位“{nearest['job_name']}”的综合相似度较高。"
        decision_source = "rule"
    else:
        classification = "待LLM语义判定"
        if nearest["sim_final"] <= config.new_job_similarity_threshold:
            reason = "已有岗位基线覆盖不足，但低相似度不能单独证明形成新岗位，需要LLM判断职责是否构成独立闭环。"
        else:
            reason = "与已有岗位的相似度位于模糊区间，需要结合职责和JD证据进行语义判断。"
        decision_source = "llm_pending"
        llm_required = True

    legacy_dimensions = score_candidate(
        cluster, nearest["sim_final"], support_records, evidence, len(target_records),
    )
    temporal = cluster_temporal_metrics(
        cluster,
        prior_records or [],
        len(target_records),
        duplicate_aware_statistics=duplicate_aware_statistics,
    )
    unified_dimensions, quality_flags, score_diagnostics = unified_score_v2(
        cluster, nearest_skill.get("skill_similarity"), support_records, evidence, len(target_records),
        temporal, bool(baselines), config, include_diagnostics=True,
    )
    window_low_confidence = len(target_records) < config.low_confidence_window_jds
    review_status = "等待LLM语义判定" if llm_required else "待人工审核"
    if not window_ok:
        review_status = "样本不足，不输出正式结论"
    top_baselines = [{
        "job_id": row["job_id"],
        "job_name": row["job_name"],
        "sim_skill": round6(row["sim_skill"]),
        "coverage_cluster": round6(row["coverage_cluster"]),
        "sim_duty": round6(row["sim_duty"]),
        "sim_title": round6(row["sim_title"]),
        "sim_final": round6(row["sim_final"]),
        "skill_similarity": round6(row["skill_similarity"]),
    } for row in comparisons[:config.baseline_top_k]]
    candidate_fingerprint = stable_candidate_fingerprint(
        target_year, cluster_skills, str(cluster.get("cluster_method") or "skill_graph")
    )
    candidate = {
        "candidate_id": candidate_id,
        "candidate_fingerprint": candidate_fingerprint,
        "stable_candidate_id": f"CAND_{target_year}_{candidate_fingerprint[:12].upper()}",
        "source_cluster_id": cluster["cluster_id"],
        "cluster_method": cluster.get("cluster_method", ""),
        "community_split": bool(cluster.get("community_split", False)),
        "parent_community_size": int(cluster.get("parent_community_size") or len(cluster_skills)),
        "split_resolution": cluster.get("split_resolution"),
        "target_window": target_year,
        "tentative_name": tentative_name,
        "aliases": aliases,
        "candidate_gate_passed": window_ok and support_ok,
        "classification": classification,
        "classification_reason": reason,
        "decision_source": decision_source,
        "llm_judgement_required": llm_required,
        "llm_decision_applied": False,
        "llm_confidence": None,
        "llm_model": "",
        "llm_evidence_ids": [],
        "core_responsibilities": [duty_names.get(item, item) for item in core_duties],
        "required_skills": [skill_names.get(item, item) for item in required_skills],
        "bonus_skills": [skill_names.get(item, item) for item in bonus_skills],
        "typical_scenarios": [scenario_names.get(item, item) for item in scenarios],
        "nearest_existing_job": nearest["job_name"],
        "sim_skill": round6(nearest["sim_skill"]),
        "coverage_cluster": round6(nearest["coverage_cluster"]),
        "sim_duty": round6(nearest["sim_duty"]),
        "sim_title": round6(nearest["sim_title"]),
        "sim_final": round6(nearest["sim_final"]),
        "novelty": round6(1.0 - nearest["sim_final"]),
        "nearest_existing_role_by_skill": nearest_skill["job_name"],
        "skill_similarity": round6(nearest_skill.get("skill_similarity")),
        "skill_novelty": unified_dimensions["skill_novelty"],
        "baseline_candidates": top_baselines,
        "anchored_existing_job": anchored_existing["job_name"] if anchored_existing else "",
        "anchored_skill_overlap": anchored_existing["skills"] if anchored_existing else [],
        "existing_position_title_match": existing_title_match or {},
        "difference_from_existing_job": (
            f"相对“{nearest['job_name']}”，该能力簇未被基线覆盖的代表技能包括："
            + "、".join(skill_names.get(item, item) for item in sorted(cluster_skills - next(
                (row["skills"] for row in baselines if row["job_id"] == nearest["job_id"]), set()
            ), key=lambda item: -idf.get(item, 1.0))[:6])
        ),
        "window_support": {
            "support_jd_count": cluster["support_count"],
            "window_jd_count": len(target_records),
            "penetration": round6(cluster["support_count"] / max(len(target_records), 1)),
            "support_job_count": len(cluster["job_names"]),
            "support_company_count": len(cluster["company_names"]),
        },
        "role_title_evidence": role_title_evidence,
        "score_version": "unified_v2",
        "legacy_v1": legacy_dimensions,
        "unified_v2": unified_dimensions,
        "score_diagnostics": score_diagnostics,
        "temporal_metrics": temporal,
        "quality_flags": quality_flags,
        "demand_strength_score": legacy_dimensions["demand_strength"],
        "novelty_score": legacy_dimensions["novelty"],
        "cohesion_score": legacy_dimensions["cohesion"],
        "universality_score": legacy_dimensions["universality"],
        "independence_score": legacy_dimensions["independence"],
        "credibility_score": legacy_dimensions["credibility"],
        "overall_score": unified_dimensions["overall"],
        "representative_jd_ids": sorted({str(item["jd_id"]) for item in evidence}),
        "evidence_ids": [item["evidence_id"] for item in evidence],
        "review_status": review_status,
        "low_confidence_due_to_window_size": window_low_confidence,
        "baseline_fallback_used": nearest["baseline_fallback_used"],
    }
    candidate["semantic_enrichment"] = build_candidate_semantic_trace(candidate, evidence)
    return candidate, evidence


LLM_CLASSIFICATIONS = {
    "潜在独立岗位候选",
    "既有岗位能力更新",
    "行业普遍能力趋势",
}


def load_llm_decisions(path: Optional[Path]) -> Dict[str, Dict[str, Any]]:
    if path is None:
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = data.get("decisions", []) if isinstance(data, dict) else data
    if not isinstance(rows, list):
        raise ValueError("LLM 判定结果必须是 JSON 数组或包含 decisions 数组的对象")
    decisions: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, dict) or not row.get("candidate_id"):
            raise ValueError("每条 LLM 判定必须包含 candidate_id")
        classification = row.get("classification")
        if classification not in LLM_CLASSIFICATIONS:
            raise ValueError(f"不支持的 LLM 分类：{classification}")
        decisions[str(row["candidate_id"])] = row
    return decisions


def apply_llm_decisions(
    candidates: Sequence[Dict[str, Any]],
    decisions: Dict[str, Dict[str, Any]],
    evidence_rows: Optional[Sequence[Dict[str, Any]]] = None,
) -> None:
    candidate_lookup = {candidate["candidate_id"]: candidate for candidate in candidates}
    unknown_candidates = set(decisions) - set(candidate_lookup)
    if unknown_candidates:
        raise ValueError(f"LLM 判定包含未知 candidate_id：{sorted(unknown_candidates)}")
    allowed_evidence: Dict[str, Set[str]] = defaultdict(set)
    for row in evidence_rows or []:
        allowed_evidence[str(row["candidate_id"])].add(str(row["evidence_id"]))
    for candidate in candidates:
        decision = decisions.get(candidate["candidate_id"])
        if not decision:
            continue
        if not candidate["llm_judgement_required"]:
            raise ValueError(f"候选 {candidate['candidate_id']} 不在 LLM 语义判定范围内，不能覆盖规则结论")
        cited_evidence = {str(item) for item in (decision.get("evidence_ids") or [])}
        if evidence_rows is not None:
            if not cited_evidence:
                raise ValueError(f"LLM 判定 {candidate['candidate_id']} 没有引用 evidence_ids")
            invalid = cited_evidence - allowed_evidence[candidate["candidate_id"]]
            if invalid:
                raise ValueError(f"LLM 判定 {candidate['candidate_id']} 引用了无效证据：{sorted(invalid)}")
        candidate["algorithm_classification_before_llm"] = candidate["classification"]
        requested_classification = decision["classification"]
        candidate["llm_requested_classification"] = requested_classification
        role_title_evidence = candidate.get("role_title_evidence") or {}
        if (
            requested_classification == "潜在独立岗位候选"
            and not role_title_evidence.get("role_title_evidence_passed")
        ):
            candidate["classification"] = "既有岗位能力更新"
            candidate["classification_reason"] = (
                "LLM认为能力组合可能独立，但技能簇没有满足跨企业重复的未归一化岗位名称证据；"
                "按岗位语义硬门槛降级为既有岗位能力更新，避免把技术栈误报为新岗位。"
            )
            candidate["decision_source"] = "llm+role_title_guardrail"
        else:
            candidate["classification"] = requested_classification
            candidate["classification_reason"] = str(
                decision.get("reason") or "LLM 已完成语义裁决，等待人工审核。"
            )
            candidate["decision_source"] = "llm"
        candidate["llm_decision_applied"] = True
        candidate["llm_confidence"] = round6(decision.get("confidence"))
        candidate["llm_model"] = str(decision.get("model") or "")
        candidate["llm_evidence_ids"] = sorted(cited_evidence)
        candidate["review_status"] = "待人工审核"


def apply_role_title_collision_guardrail(candidates: Sequence[Dict[str, Any]]) -> None:
    """Prevent one generic pending title from validating several skill communities."""

    title_candidates: Dict[str, Set[str]] = defaultdict(set)
    for candidate in candidates:
        if candidate.get("classification") != "潜在独立岗位候选":
            continue
        for row in (candidate.get("role_title_evidence") or {}).get(
            "repeated_cross_company_titles", []
        ):
            title = str(row.get("title_key") or row.get("title") or "").strip().casefold()
            if title:
                title_candidates[title].add(str(candidate["candidate_id"]))

    for candidate in candidates:
        if candidate.get("classification") != "潜在独立岗位候选":
            continue
        repeated = (candidate.get("role_title_evidence") or {}).get(
            "repeated_cross_company_titles", []
        )
        unique_titles = [
            row for row in repeated
            if len(title_candidates.get(
                str(row.get("title_key") or row.get("title") or "").strip().casefold(), set()
            )) == 1
        ]
        candidate["role_title_evidence"]["unique_candidate_titles"] = unique_titles
        if unique_titles:
            continue
        candidate["classification"] = "既有岗位能力更新"
        candidate["classification_reason"] = (
            "未归一化岗位名虽有跨企业重复，但同一岗位名同时支撑多个不同技能簇，"
            "不能证明任何单一技能簇已形成独立岗位；按名称碰撞硬门槛降级为既有岗位能力更新。"
        )
        candidate["decision_source"] = (
            str(candidate.get("decision_source") or "llm") + "+title_collision_guardrail"
        )
        candidate["review_status"] = "待人工审核（建议合并能力簇后再判定岗位）"


def build_llm_tasks(
    candidates: Sequence[Dict[str, Any]],
    evidence_rows: Sequence[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    evidence_by_candidate: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for row in evidence_rows:
        evidence_by_candidate[str(row["candidate_id"])].append(row)
    tasks = []
    for candidate in candidates:
        if not candidate["llm_judgement_required"] or candidate["llm_decision_applied"]:
            continue
        tasks.append({
            "task_type": "candidate_role_semantic_adjudication",
            "candidate_id": candidate["candidate_id"],
            "allowed_classifications": sorted(LLM_CLASSIFICATIONS),
            "candidate": {
                "tentative_name": candidate["tentative_name"],
                "required_skills": candidate["required_skills"],
                "bonus_skills": candidate["bonus_skills"],
                "core_responsibilities": candidate["core_responsibilities"],
                "typical_scenarios": candidate["typical_scenarios"],
                "window_support": candidate["window_support"],
            },
            "baseline_candidates": candidate["baseline_candidates"],
            "algorithm_observation": {
                "nearest_existing_job": candidate["nearest_existing_job"],
                "sim_final": candidate["sim_final"],
                "difference_from_existing_job": candidate["difference_from_existing_job"],
            },
            "evidence": [{
                "evidence_id": row["evidence_id"],
                "jd_id": row["jd_id"],
                "evidence_type": row["evidence_type"],
                "standard_item": row["standard_item"],
                "evidence_text": row["evidence_text"],
                "source_names": row.get("source_names") or [],
                "source_urls": row.get("source_urls") or [],
                "source_version_id": row.get("source_version_id"),
                "publish_time": row.get("publish_time"),
            } for row in evidence_by_candidate[candidate["candidate_id"]]],
            "instruction": (
                "仅依据给定能力、已有岗位候选和JD证据完成三分类；不得新增证据中不存在的技能或职责。"
                "输出 candidate_id、classification、reason、confidence 和引用的 evidence_ids。"
            ),
        })
    return tasks


def build_definition_tasks(
    candidates: Sequence[Dict[str, Any]],
    evidence_rows: Sequence[Dict[str, Any]],
) -> List[Dict[str, Any]]:
    evidence_by_candidate: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
    for row in evidence_rows:
        evidence_by_candidate[str(row["candidate_id"])].append(row)
    tasks = []
    for candidate in candidates:
        if candidate["classification"] != "潜在独立岗位候选":
            continue
        tasks.append({
            "task_type": "candidate_role_definition",
            "candidate_id": candidate["candidate_id"],
            "candidate": candidate,
            "evidence": evidence_by_candidate[candidate["candidate_id"]],
            "output_schema": {
                "candidate_id": "string",
                "proposed_job_name": "正式中文岗位名；不得含能力簇、待审核或加号",
                "aliases": ["string"],
                "definition": "string",
                "core_responsibilities": [{"responsibility": "string", "evidence_ids": ["输入中的evidence_id"]}],
                "required_skills": [{"skill": "string", "evidence_ids": ["输入中的evidence_id"]}],
                "bonus_skills": [{"skill": "string", "evidence_ids": ["输入中的evidence_id"]}],
                "typical_scenarios": [{"scenario": "string", "evidence_ids": ["输入中的evidence_id"]}],
                "difference_from_existing_job": "string",
            },
            "instruction": (
                "严格按output_schema生成正式岗位候选定义。岗位名必须体现独立职责边界，不得只是技能拼接。"
                "每项职责、技能和场景必须引用至少一个输入evidence_id，证据正文包含的岗位职责也可引用；"
                "无法由证据支持的项目必须省略，不得返回空evidence_ids。"
            ),
        })
    return tasks


def flatten_cluster_rows(clusters_by_year: Dict[int, List[Dict[str, Any]]], skill_names: Dict[str, str], duty_names: Dict[str, str]) -> List[Dict[str, Any]]:
    rows = []
    for year in sorted(clusters_by_year):
        for cluster in clusters_by_year[year]:
            rows.append({
                "cluster_id": cluster["cluster_id"],
                "year": year,
                "skill_count": len(cluster["skills"]),
                "skill_ids": cluster["skills"],
                "skill_names": [skill_names.get(item, item) for item in cluster["skills"]],
                "responsibility_ids": cluster["duties"],
                "responsibility_names": [duty_names.get(item, item) for item in cluster["duties"]],
                "support_jd_count": cluster["support_count"],
                "support_job_count": len(cluster["job_names"]),
                "support_company_count": len(cluster["company_names"]),
                "density": cluster["density"],
                "cohesion": cluster["cohesion"],
                "cluster_method": cluster.get("cluster_method", "louvain"),
                "seed_skill_name": cluster.get("seed_skill_name", ""),
                "seed_lift": cluster.get("seed_lift"),
                "support_jd_ids": cluster["support_jd_ids"],
            })
    return rows


def build_review_queue(candidates: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [{
        "candidate_id": candidate["candidate_id"],
        "tentative_name": candidate["tentative_name"],
        "classification": candidate["classification"],
        "decision_source": candidate["decision_source"],
        "llm_decision_applied": candidate["llm_decision_applied"],
        "overall_score": candidate["overall_score"],
        "nearest_existing_job": candidate["nearest_existing_job"],
        "sim_final": candidate["sim_final"],
        "review_action": "",
        "reviewed_name": "",
        "merge_target_candidate_id": "",
        "review_comment": "",
        "reviewer": "",
        "reviewed_at": "",
    } for candidate in candidates]


def result_readme(summary: Dict[str, Any]) -> str:
    metadata = summary["metadata"]
    classifications = summary["classification_counts"]
    if metadata["data_scope"] == "2026全量单窗口":
        scope_note = (
            "当前输入覆盖2026全量单窗口，可以用于当期能力簇发现和需求结构分析；但没有历史窗口，"
            "已有岗位比较使用同窗口回退基线，不能据此计算增长、稳定性或既有岗位跨年更新。"
        )
    elif "全量跨年" in metadata["data_scope"]:
        scope_note = (
            "当前输入为全量跨年窗口，目标年份用于当期能力簇发现，较早年份用于已有岗位能力基线；"
            "仍应把‘潜在独立岗位候选’与已经被市场确认的正式岗位区分开。"
        )
    else:
        scope_note = "当前小样本只能验证 Workflow 和输出结构。"
    return f"""# 单窗口新岗位发现 Workflow 结果说明

本目录由 `src/discovery/new_job_discovery.py` 自动生成。当前采用“图算法发现候选 +
规则硬门槛 + 不确定候选 LLM 语义裁决 + 证据复核”，跨年能力簇追踪不进入第一版主流程。

## 本次运行

- 输入记录：{metadata['record_count']} 条
- 目标窗口：{metadata['target_window']}
- 目标窗口 JD：{metadata['target_window_jd_count']} 条
- 数据口径：{metadata['data_scope']}
- 目标窗口能力簇：{summary['cluster_count']} 个
- 三分类：{json.dumps(classifications, ensure_ascii=False)}
- 待 LLM 语义判定：{summary['llm_task_count']} 个
- 待 LLM 生成定义：{summary['definition_task_count']} 个
- 证据：{summary['evidence_count']} 条
- 是否允许形成正式结论：{'是' if metadata['formal_conclusion_allowed'] else '否'}

## 结论口径

{scope_note}“潜在独立岗位候选”不等于正式新岗位；
LLM 只处理规则难以判断的语义边界以及岗位定义生成，所有数量、相似度和证据绑定仍由程序计算和校验。

## 主要文件

- `候选新岗位发现结果表.csv/json`：目标窗口候选、判定来源、六维排序分和已有岗位比较。
- `目标窗口技能共现图.json`：节点、共现、Jaccard、PMI、IDF 加权边。
- `目标窗口能力簇.csv/json`：目标窗口社区发现结果。
- `已有岗位能力基线.csv`：{metadata['baseline_scope']}的岗位技能与职责证据。
- `JD证据表.csv/json`：每项技能和职责对应的原文证据。
- `LLM语义判定任务.json`：仅包含规则无法确认独立岗位边界、需要 LLM 三分类的候选。
- `LLM岗位定义任务.json`：仅包含潜在独立岗位候选的证据包。
- `人工审核队列.csv`：确认、修改、驳回、合并的人工审核模板。

跨年能力簇追踪、连续窗口门槛、增长分和稳定分暂时退出第一版成果，后续再作为扩展加入。
"""


def run_pipeline(
    input_path: Path,
    output_dir: Path,
    config: DiscoveryConfig,
    target_year: Optional[int] = None,
    llm_decisions_path: Optional[Path] = None,
    candidate_experiment: bool = False,
    position_dictionary_path: Optional[Path] = None,
    discovery_only: bool = False,
    duplicate_aware_statistics: bool = True,
) -> Dict[str, Any]:
    assert_allowed_path(input_path, "新岗位发现")
    if llm_decisions_path:
        assert_allowed_path(llm_decisions_path, "新岗位发现裁决")
    raw_records = [record for record in load_records(input_path) if record_year(record) is not None]
    if not raw_records:
        raise ValueError("输入文件没有可用的带年份 JD")
    years = sorted({record_year(record) for record in raw_records if record_year(record) is not None})
    selected_year = target_year if target_year is not None else max(years)
    views = strict_data_views(raw_records, selected_year)
    if not views["target_records"]:
        raise ValueError(f"目标窗口 {selected_year} 不在输入年份中：{years}")
    statistical_view = duplicate_aware_records if duplicate_aware_statistics else raw_statistical_records
    as_of_records, as_of_audit = statistical_view(views["as_of_records"])
    target_records, target_audit = statistical_view(views["target_records"])
    prior_records, prior_audit = statistical_view(views["historical_baseline_records"])
    future_validation_records = views["future_validation_records"]
    year_records = {year: [record for record in as_of_records if record_year(record) == year] for year in years if year <= selected_year}
    year_totals = {year: len(items) for year, items in year_records.items()}
    skill_names, duty_names, scenario_names = build_vocab(as_of_records)
    global_idf = idf_weights(as_of_records)
    position_alias_index = (
        position_aliases(position_dictionary_path)
        if position_dictionary_path is not None else {}
    )

    graph = build_year_graph(
        target_records, global_idf, skill_names, config,
        duplicate_aware_statistics=duplicate_aware_statistics,
    )
    clusters = discover_year_clusters(
        selected_year, target_records, graph, config,
        duplicate_aware_statistics=duplicate_aware_statistics,
    )
    clusters.extend(discover_emerging_seed_clusters(
        selected_year, target_records, prior_records, graph, clusters, skill_names, config,
        duplicate_aware_statistics=duplicate_aware_statistics,
    ))
    graph_export = {
        "year": selected_year,
        "window_jd_count": year_totals[selected_year],
        "nodes": [{
            "skill_id": node,
            "skill_name": skill_names.get(node, node),
            "document_frequency": graph["skill_document_frequency"].get(node, 0),
            "idf": round6(global_idf.get(node, 1.0)),
        } for node in graph["nodes"]],
        "edges": graph["edges"],
    }

    record_lookup = {str(record.get("jd_id")): record for record in views["as_of_records"]}
    historical_role_baselines = comparison_baselines(as_of_records, selected_year)
    candidates = []
    evidence_rows = []
    for index, cluster in enumerate(clusters, start=1):
        candidate, evidence = evaluate_cluster(
            cluster, as_of_records, record_lookup, global_idf, skill_names, duty_names,
            scenario_names, selected_year, target_records, config, index,
            position_alias_index, prior_records, historical_role_baselines,
            duplicate_aware_statistics=duplicate_aware_statistics,
        )
        candidates.append(candidate)
        evidence_rows.extend(evidence)
    decisions = {} if discovery_only else load_llm_decisions(llm_decisions_path)
    if not discovery_only:
        apply_llm_decisions(candidates, decisions, evidence_rows)
        apply_role_title_collision_guardrail(candidates)
    candidates.sort(key=lambda row: (
        -(row["overall_score"] if row["overall_score"] is not None else -1.0),
        row["stable_candidate_id"],
    ))
    llm_tasks = [] if discovery_only else build_llm_tasks(candidates, evidence_rows)
    definition_tasks = [] if discovery_only else build_definition_tasks(candidates, evidence_rows)

    output_dir.mkdir(parents=True, exist_ok=True)
    for obsolete_name in (
        "年度技能共现图.json", "年度能力簇.json", "年度能力簇.csv",
        "跨年能力簇轨迹.json", "历史回测结果.json", "历史回测结果.csv",
        "岗位技能职责基线.csv",
    ):
        obsolete_path = output_dir / obsolete_name
        if obsolete_path.exists():
            obsolete_path.unlink()
    multi_year_full_input = len(as_of_records) > 1000 and len(year_records) >= 2
    metadata = {
        "input_file": str(input_path.resolve()),
        "record_count": len(raw_records),
        "as_of_record_count": len(views["as_of_records"]),
        "as_of_independent_jd_unit_count": len(as_of_records),
        "future_validation_record_count": len(future_validation_records),
        "duplicate_aware": {
            "as_of": as_of_audit,
            "target": target_audit,
            "historical_baseline": prior_audit,
        },
        "statistical_unit_mode": (
            "DUPLICATE_AWARE_INDEPENDENT_JD"
            if duplicate_aware_statistics else "RAW_JD_ABLATION_ONLY"
        ),
        "years": years,
        "year_totals": year_totals,
        "target_window": selected_year,
        "target_window_jd_count": len(target_records),
        "target_window_raw_jd_count": len(views["target_records"]),
        "data_views": {
            "as_of_records": "year <= target_window; the only view used for discovery statistics and IDF",
            "target_records": "year == target_window; duplicate-aware independent JD units",
            "future_validation_records": "year > target_window; excluded from discovery and ranking",
            "strict_historical_backtest": config.strict_historical_backtest,
            "future_records_present": bool(future_validation_records),
            "future_records_used_for_discovery": False,
        },
        "data_scope": (
            "2026全量单窗口" if len(as_of_records) > 1000 and years == [2026]
            else f"{years[0]}—{selected_year}全量跨年" if multi_year_full_input
            else "小样本演示"
        ),
        "community_algorithm": "Louvain第一阶段局部模块度优化 + 新兴种子技能锚定局部簇（均为标准库确定性实现）",
        "workflow": "Louvain社区与新兴种子局部簇双通道 -> 合并去重 -> 规则硬门槛 -> 不确定候选LLM语义裁决 -> 证据复核 -> 人工审核",
        "history_tracking_enabled": False,
        "baseline_scope": "目标窗口之前的岗位基线；无历史记录时不回退到目标窗口",
        "idf_scope": "as_of_records only; future_validation_records are excluded",
        "skill_novelty_scope": "candidate skills vs historically observed role skills only; no duty or title dependency",
        "sim_final": "0.45*Sim_skill + 0.25*Coverage_cluster + 0.20*Sim_duty + 0.10*Sim_title",
        "duty_similarity_fallback": "当前使用职责集合Jaccard；接入向量模型后可替换为Embedding余弦相似度",
        "llm_policy": "通过硬门槛且规则无法确认岗位边界的候选进入LLM三分类；岗位定义仅对确认后的潜在独立岗位候选生成；LLM不得修改程序统计值",
        "position_dictionary": (
            str(position_dictionary_path.resolve()) if position_dictionary_path else ""
        ),
        "position_alias_guardrail_entry_count": len(position_alias_index),
        "llm_decisions_file": str(llm_decisions_path.resolve()) if llm_decisions_path else "",
        "candidate_experiment": candidate_experiment,
        "discovery_only": discovery_only,
        "config": asdict(config),
        "formal_conclusion_allowed": (
            not candidate_experiment
            and
            len(as_of_records) > 1000
            and multi_year_full_input
            and len(target_records) >= config.min_window_jds
            and not llm_tasks
        ),
    }
    write_json(output_dir / "运行元数据.json", metadata)
    write_json(output_dir / "目标窗口技能共现图.json", graph_export)
    write_json(output_dir / "目标窗口能力簇.json", clusters)
    write_json(output_dir / "候选新岗位发现结果表.json", candidates)
    write_json(output_dir / "JD证据表.json", evidence_rows)
    write_json(output_dir / "LLM语义判定任务.json", llm_tasks)
    write_json(output_dir / "LLM岗位定义任务.json", definition_tasks)

    cluster_rows = flatten_cluster_rows({selected_year: clusters}, skill_names, duty_names)
    baseline = baseline_rows(prior_records, skill_names, duty_names)
    review_queue = build_review_queue(candidates)
    write_csv(output_dir / "目标窗口能力簇.csv", cluster_rows, [
        "cluster_id", "year", "skill_count", "skill_ids", "skill_names",
        "responsibility_ids", "responsibility_names", "support_jd_count",
        "support_job_count", "support_company_count", "density", "cohesion",
        "cluster_method", "seed_skill_name", "seed_lift", "support_jd_ids",
    ])
    write_csv(output_dir / "已有岗位能力基线.csv", baseline, [
        "year", "standard_job_id", "standard_job_name", "support_jd_count",
        "skill_ids", "skill_names", "responsibility_ids", "responsibility_names",
    ])
    write_csv(output_dir / "候选新岗位发现结果表.csv", candidates, [
        "candidate_id", "source_cluster_id", "target_window", "tentative_name", "aliases",
        "candidate_gate_passed", "classification", "classification_reason", "decision_source",
        "llm_judgement_required", "llm_decision_applied", "llm_confidence", "llm_model", "llm_evidence_ids",
        "core_responsibilities", "required_skills", "bonus_skills", "typical_scenarios",
        "nearest_existing_job", "sim_skill", "coverage_cluster", "sim_duty", "sim_title",
        "sim_final", "novelty", "baseline_candidates", "difference_from_existing_job", "window_support",
        "role_title_evidence", "stable_candidate_id", "candidate_fingerprint",
        "nearest_existing_role_by_skill", "skill_similarity", "skill_novelty",
        "score_version", "legacy_v1", "unified_v2", "score_diagnostics", "quality_flags",
        "demand_strength_score", "novelty_score", "cohesion_score", "universality_score", "independence_score",
        "credibility_score", "overall_score", "representative_jd_ids", "evidence_ids",
        "review_status", "low_confidence_due_to_window_size", "baseline_fallback_used",
    ])
    write_csv(output_dir / "JD证据表.csv", evidence_rows, [
        "evidence_id", "candidate_id", "jd_id", "year", "raw_job_title", "evidence_type",
        "standard_item", "evidence_text", "extraction_confidence", "source_names", "source_urls",
        "source_version_id", "content_hash", "publish_time", "fetched_at",
    ])
    write_csv(output_dir / "人工审核队列.csv", review_queue, [
        "candidate_id", "tentative_name", "classification", "decision_source", "llm_decision_applied", "overall_score",
        "nearest_existing_job", "sim_final", "review_action", "reviewed_name",
        "merge_target_candidate_id", "review_comment", "reviewer", "reviewed_at",
    ])
    summary = {
        "metadata": metadata,
        "graph_count": 1,
        "cluster_count": len(cluster_rows),
        "candidate_count": len(candidates),
        "classification_counts": dict(Counter(row["classification"] for row in candidates)),
        "evidence_count": len(evidence_rows),
        "llm_task_count": len(llm_tasks),
        "definition_task_count": len(definition_tasks),
        "llm_decision_count": len(decisions),
    }
    (output_dir / "结果说明.md").write_text(result_readme(summary), encoding="utf-8")
    return summary


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="单窗口图算法 + LLM 语义裁决的新岗位发现 Workflow")
    parser.add_argument("--input", default=str(DEFAULT_INPUT), help="归一化 JD JSON 或 JSONL")
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT), help="输出目录")
    parser.add_argument("--target-year", type=int, help="目标窗口年份；默认使用输入中的最新年份")
    parser.add_argument("--llm-decisions", help="可选：LLM 三分类结果 JSON，用于回填模糊候选")
    parser.add_argument(
        "--position-dictionary",
        default=str(DEFAULT_POSITION_DICTIONARY),
        help="用于候选入口标准岗位名/别名硬拦截的岗位字典",
    )
    parser.add_argument(
        "--candidate-experiment",
        action="store_true",
        help="标记为候选字典实验；即使流程完成也禁止输出正式结论",
    )
    parser.add_argument(
        "--discovery-only",
        action="store_true",
        help="仅执行 Louvain + Emerging-seed 与候选排序，不产生语义治理任务",
    )
    parser.add_argument("--min-skill-df", type=int, default=2)
    parser.add_argument("--min-edge-cooccurrence", type=int, default=2)
    parser.add_argument("--min-cluster-support", type=int, default=2)
    parser.add_argument("--min-candidate-support", type=int, default=3)
    parser.add_argument("--min-candidate-companies", type=int, default=2)
    parser.add_argument("--min-cluster-skills", type=int, default=3)
    parser.add_argument("--max-cluster-skills", type=int, default=30)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    config = DiscoveryConfig(
        min_skill_df=args.min_skill_df,
        min_edge_cooccurrence=args.min_edge_cooccurrence,
        min_cluster_support=args.min_cluster_support,
        min_candidate_support=args.min_candidate_support,
        min_candidate_companies=args.min_candidate_companies,
        min_cluster_skills=args.min_cluster_skills,
        max_cluster_skills=args.max_cluster_skills,
    )
    summary = run_pipeline(
        Path(args.input),
        Path(args.output_dir),
        config,
        target_year=args.target_year,
        llm_decisions_path=Path(args.llm_decisions) if args.llm_decisions else None,
        candidate_experiment=args.candidate_experiment,
        position_dictionary_path=Path(args.position_dictionary) if args.position_dictionary else None,
        discovery_only=args.discovery_only,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
