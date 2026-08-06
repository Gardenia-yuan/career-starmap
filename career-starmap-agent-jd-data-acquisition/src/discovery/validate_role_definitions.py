#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""校验并清洗潜在新岗位定义中的证据引用。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, List


def load_list(path: Path) -> List[Dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"{path} 必须是JSON数组")
    return [row for row in data if isinstance(row, dict)]


def clean_items(values: Any, key: str, allowed: set[str]) -> tuple[List[Dict[str, Any]], int]:
    accepted: List[Dict[str, Any]] = []
    rejected = 0
    for value in values or []:
        if not isinstance(value, dict) or not str(value.get(key) or "").strip():
            rejected += 1
            continue
        cited = {str(item) for item in value.get("evidence_ids") or []}
        if not cited or not cited.issubset(allowed):
            rejected += 1
            continue
        accepted.append({key: str(value[key]).strip(), "evidence_ids": sorted(cited)})
    return accepted, rejected


def validate(tasks: List[Dict[str, Any]], results: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    tasks_by_id = {str(row["candidate_id"]): row for row in tasks}
    validated = []
    for result in results:
        candidate_id = str(result.get("candidate_id") or "")
        task = tasks_by_id.get(candidate_id)
        if not task or result.get("error"):
            continue
        allowed = {str(row.get("evidence_id")) for row in task.get("evidence") or []}
        name = str(result.get("proposed_job_name") or "").strip()
        name_valid = bool(name) and all(token not in name for token in ("能力簇", "待审核", "+"))
        responsibilities, rejected_responsibilities = clean_items(
            result.get("core_responsibilities"), "responsibility", allowed
        )
        required, rejected_required = clean_items(result.get("required_skills"), "skill", allowed)
        bonus, rejected_bonus = clean_items(result.get("bonus_skills"), "skill", allowed)
        scenarios, rejected_scenarios = clean_items(result.get("typical_scenarios"), "scenario", allowed)
        validated.append({
            "candidate_id": candidate_id,
            "proposed_job_name": name if name_valid else task["candidate"]["tentative_name"],
            "name_validation_passed": name_valid,
            "aliases": [str(item) for item in result.get("aliases") or [] if str(item).strip()],
            "definition": str(result.get("definition") or "").strip(),
            "core_responsibilities": responsibilities,
            "required_skills": required,
            "bonus_skills": bonus,
            "typical_scenarios": scenarios,
            "difference_from_existing_job": str(result.get("difference_from_existing_job") or "").strip(),
            "window_support": task["candidate"].get("window_support"),
            "six_dimension_scores": {
                key: task["candidate"].get(f"{key}_score")
                for key in ("demand_strength", "novelty", "cohesion", "universality", "independence", "credibility")
            },
            "overall_score": task["candidate"].get("overall_score"),
            "nearest_existing_job": task["candidate"].get("nearest_existing_job"),
            "sim_final": task["candidate"].get("sim_final"),
            "evidence_validation": {
                "allowed_evidence_count": len(allowed),
                "rejected_responsibilities": rejected_responsibilities,
                "rejected_required_skills": rejected_required,
                "rejected_bonus_skills": rejected_bonus,
                "rejected_scenarios": rejected_scenarios,
            },
            "model": result.get("model"),
            "status": "潜在独立岗位候选，待业务专家确认",
        })
    return validated


def main() -> None:
    parser = argparse.ArgumentParser(description="校验潜在新岗位定义")
    parser.add_argument("--tasks", required=True)
    parser.add_argument("--results", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    rows = validate(load_list(Path(args.tasks)), load_list(Path(args.results)))
    output = Path(args.output)
    output.write_text(json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"validated_definitions": len(rows), "output": str(output)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
