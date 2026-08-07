#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把与既有岗位标准名/别名碰撞的“新岗位定义”降级为能力更新。"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Any, Dict, List


def load_list(path: Path) -> List[Dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError(f"{path} 必须是JSON数组")
    return [row for row in data if isinstance(row, dict)]


def normalize_name(value: Any) -> str:
    return re.sub(r"[\s\-_/（）()【】\[\]·]+", "", str(value or "")).lower()


def position_aliases(path: Path) -> Dict[str, str]:
    data = json.loads(path.read_text(encoding="utf-8"))
    result: Dict[str, str] = {}
    # Legacy dictionaries expose ``position_standard`` as
    # {standard_name: [aliases]}; the active V1.6 dictionary exposes a
    # ``standards`` array.  Governance must understand both or the final name
    # collision gate silently becomes empty after a dictionary upgrade.
    for standard, aliases in (data.get("position_standard") or {}).items():
        for value in [standard, *(aliases or [])]:
            key = normalize_name(value)
            if key:
                result.setdefault(key, str(standard))
    for row in data.get("standards") or []:
        if not isinstance(row, dict):
            continue
        standard = str(
            row.get("standard_position_name")
            or row.get("standard_name")
            or row.get("position_name")
            or ""
        ).strip()
        if not standard:
            continue
        for value in [standard, *(row.get("aliases") or [])]:
            key = normalize_name(value)
            if key:
                result.setdefault(key, standard)
    return result


def apply_guardrail(
    decisions: List[Dict[str, Any]],
    definitions: List[Dict[str, Any]],
    aliases: Dict[str, str],
) -> tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    definitions_by_id = {str(row.get("candidate_id")): row for row in definitions}
    adjusted = []
    collisions = []
    for source in decisions:
        decision = dict(source)
        candidate_id = str(decision.get("candidate_id") or "")
        definition = definitions_by_id.get(candidate_id, {})
        proposed_name = str(definition.get("proposed_job_name") or "").strip()
        existing_job = aliases.get(normalize_name(proposed_name))
        if decision.get("classification") == "潜在独立岗位候选" and existing_job:
            previous = str(decision.get("reason") or "").strip()
            decision["classification"] = "既有岗位能力更新"
            decision["reason"] = (
                f"岗位定义名称“{proposed_name}”与既有标准岗位或别名“{existing_job}”完全碰撞，"
                "不满足独立岗位边界，按程序门槛降级为既有岗位能力更新。"
                + (f" 原语义审核理由：{previous}" if previous else "")
            )
            decision["decision_basis"] = (
                str(decision.get("decision_basis") or "llm_decision")
                + "+existing_position_name_collision_guardrail"
            )
            decision["definition_name_collision"] = {
                "proposed_job_name": proposed_name,
                "existing_standard_job": existing_job,
            }
            collisions.append({
                "candidate_id": candidate_id,
                "proposed_job_name": proposed_name,
                "existing_standard_job": existing_job,
                "action": "downgraded_to_existing_job_update",
            })
        adjusted.append(decision)
    return adjusted, collisions


def main() -> None:
    parser = argparse.ArgumentParser(description="应用新岗位定义名称碰撞门槛")
    parser.add_argument("--decisions", required=True)
    parser.add_argument("--definitions", required=True)
    parser.add_argument("--position-dictionary", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--report", required=True)
    args = parser.parse_args()
    guarded, collisions = apply_guardrail(
        load_list(Path(args.decisions)),
        load_list(Path(args.definitions)),
        position_aliases(Path(args.position_dictionary)),
    )
    output = Path(args.output)
    output.write_text(json.dumps(guarded, ensure_ascii=False, indent=2), encoding="utf-8")
    report = {
        "input_decisions": len(guarded),
        "collision_count": len(collisions),
        "collisions": collisions,
        "output": str(output.resolve()),
    }
    Path(args.report).write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
