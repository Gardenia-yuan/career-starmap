#!/usr/bin/env python3
"""Replace only the skill fields in structured predictions using a gold-free cached skill stage."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any


def read_jsonl(path: Path) -> list[dict[str, Any]]:
    with path.open("r", encoding="utf-8-sig") as handle:
        return [json.loads(line) for line in handle if line.strip()]


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--base", type=Path, required=True)
    parser.add_argument("--skills", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()

    base_rows = read_jsonl(args.base)
    skill_rows = read_jsonl(args.skills)
    skills_by_id = {str(row["task_id"]): row for row in skill_rows}
    if {str(row["jd_id"]) for row in base_rows} != set(skills_by_id):
        raise ValueError("基础预测与技能预测的JD ID集合不一致")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8", newline="\n") as handle:
        for row in base_rows:
            skill = skills_by_id[str(row["jd_id"])]
            normalized = skill.get("normalized_skills") or []
            open_entities = skill.get("skill_open_entities") or []
            row["normalized_skills"] = normalized
            row["skill_open_entities"] = open_entities
            row["skill_oov_or_unresolved"] = open_entities
            row["unique_skill_ids"] = sorted({
                str(item.get("skill_id")) for item in normalized if item.get("skill_id")
            })
            row["unique_skill_names"] = list(dict.fromkeys(
                str(item.get("standard_name"))
                for item in normalized
                if item.get("standard_name")
            ))
            row.setdefault("skill_extraction_route", {})["execution_mode"] = (
                "restored_v3_2_v3_3_flash_pro_no_overfilter_ascii_bge_guard"
            )
            handle.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    main()
