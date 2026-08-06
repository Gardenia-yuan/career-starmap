#!/usr/bin/env python3
"""Build the reviewed-JSON adapter required by the routed open-skill stage.

The source of truth remains the reviewed V3.2 CSV bundle copied into
``data/dictionaries/versions/main_pipeline_candidate_v1/skill``.  This script
performs a deterministic schema conversion; it does not evaluate any JD.
"""

from __future__ import annotations

import csv
import json
from collections import defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SKILL_DIR = (
    ROOT / "data" / "dictionaries" / "versions"
    / "main_pipeline_candidate_v1" / "skill"
)


def read_csv(name: str) -> list[dict[str, str]]:
    with (SKILL_DIR / name).open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def main() -> None:
    standards = read_csv("standard_skills.csv")
    aliases = read_csv("skill_aliases.csv")
    names_by_id = {
        row["standard_id"]: row["standard_name"].strip()
        for row in standards
        if row.get("standard_id") and row.get("standard_name", "").strip()
    }
    skills: dict[str, dict[str, object]] = {}
    synonyms: dict[str, list[str]] = defaultdict(list)
    for row in standards:
        name = row.get("standard_name", "").strip()
        if not name:
            continue
        skills[name] = {
            "standard_id": row.get("standard_id", ""),
            "category": row.get("category_name", ""),
            "label_type": row.get("label_type", ""),
            "definition": row.get("definition", ""),
            "boundary_notes": row.get("boundary_notes", ""),
            "direct_match_enabled": True,
            "source_version": "v3_2_contextual_match_policy_candidate",
        }
    for row in aliases:
        if row.get("status") != "active":
            continue
        name = names_by_id.get(row.get("standard_id", ""))
        alias = row.get("alias_name", "").strip()
        if name and alias and alias != name and alias not in synonyms[name]:
            synonyms[name].append(alias)
    document = {
        "dictionary_version": "main_pipeline_candidate_v1_skill_v3_2_adapter",
        "source_version": "v3_2_contextual_match_policy_candidate",
        "candidate_status": "candidate_not_production_frozen",
        "skills": skills,
        "skill_synonyms": dict(synonyms),
        "skill_implications": {},
        "skill_semantic_only_aliases": {},
    }
    output = SKILL_DIR / "skill_dict.reviewed.json"
    output.write_text(
        json.dumps(document, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps({"output": str(output), "standards": len(skills)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
