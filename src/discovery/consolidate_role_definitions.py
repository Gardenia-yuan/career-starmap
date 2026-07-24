#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把语义和技能高度重叠的新岗位定义合并为候选岗位族。"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Set


def load_list(path: Path) -> List[Dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"{path} 必须是JSON数组")
    return [row for row in data if isinstance(row, dict)]


def normalized_name(value: Any) -> str:
    text = re.sub(r"[\s\-_/（）()【】\[\]·]+", "", str(value or "")).lower()
    text = text.replace("工程师", "")
    return re.sub(r"^(?:ai|人工智能|大模型)", "", text)


def bigrams(value: str) -> Set[str]:
    return {value[index:index + 2] for index in range(max(0, len(value) - 1))}


def jaccard(left: Set[str], right: Set[str]) -> float:
    union = left | right
    return len(left & right) / len(union) if union else 0.0


def definition_skills(row: Dict[str, Any]) -> Set[str]:
    return {
        str(item.get("skill") or "").strip().lower()
        for item in row.get("required_skills") or []
        if str(item.get("skill") or "").strip()
    }


def duplicate(left: Dict[str, Any], right: Dict[str, Any]) -> tuple[bool, Dict[str, float]]:
    name_similarity = jaccard(
        bigrams(normalized_name(left.get("proposed_job_name"))),
        bigrams(normalized_name(right.get("proposed_job_name"))),
    )
    skill_similarity = jaccard(definition_skills(left), definition_skills(right))
    matched = skill_similarity >= 0.5 or (
        name_similarity >= 0.4 and skill_similarity >= 0.2
    )
    return matched, {
        "name_bigram_jaccard": round(name_similarity, 6),
        "required_skill_jaccard": round(skill_similarity, 6),
    }


def components(rows: List[Dict[str, Any]]) -> tuple[List[List[int]], List[Dict[str, Any]]]:
    parent = list(range(len(rows)))
    comparisons = []

    def find(value: int) -> int:
        while parent[value] != value:
            parent[value] = parent[parent[value]]
            value = parent[value]
        return value

    def union(left: int, right: int) -> None:
        left_root, right_root = find(left), find(right)
        if left_root != right_root:
            parent[right_root] = left_root

    for left in range(len(rows)):
        for right in range(left + 1, len(rows)):
            matched, scores = duplicate(rows[left], rows[right])
            if matched:
                union(left, right)
                comparisons.append({
                    "left_candidate_id": rows[left].get("candidate_id"),
                    "right_candidate_id": rows[right].get("candidate_id"),
                    **scores,
                })
    grouped: Dict[int, List[int]] = {}
    for index in range(len(rows)):
        grouped.setdefault(find(index), []).append(index)
    return list(grouped.values()), comparisons


def consolidate(rows: List[Dict[str, Any]]) -> tuple[List[Dict[str, Any]], Dict[str, Any]]:
    groups, comparisons = components(rows)
    output = []
    for group in groups:
        members = [rows[index] for index in group]
        representative = max(
            members,
            key=lambda row: (
                int((row.get("window_support") or {}).get("support_jd_count") or 0),
                float(row.get("overall_score") or 0),
            ),
        )
        value = dict(representative)
        value["candidate_family_id"] = f"ROLE_FAMILY_{len(output) + 1:03d}"
        value["merged_candidate_ids"] = sorted(str(row.get("candidate_id")) for row in members)
        value["merged_candidate_names"] = sorted(str(row.get("proposed_job_name")) for row in members)
        value["candidate_cluster_count"] = len(members)
        value["status"] = "候选岗位族，已完成程序去重，待业务专家确认"
        output.append(value)
    output.sort(key=lambda row: float(row.get("overall_score") or 0), reverse=True)
    report = {
        "input_candidate_clusters": len(rows),
        "output_candidate_role_families": len(output),
        "merged_cluster_count": len(rows) - len(output),
        "duplicate_comparisons": comparisons,
    }
    return output, report


def main() -> None:
    parser = argparse.ArgumentParser(description="合并重复的新岗位定义")
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--report", required=True)
    args = parser.parse_args()
    rows, report = consolidate(load_list(Path(args.input)))
    Path(args.output).write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
