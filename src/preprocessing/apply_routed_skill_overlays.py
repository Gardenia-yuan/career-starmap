#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Stream routed semantic skill outputs back into a new full-corpus JSONL."""

from __future__ import annotations

import argparse
import hashlib
import json
import sqlite3
from pathlib import Path
from typing import Any, Dict

try:
    from ..common.dictionary_paths import dictionary_dir
except ImportError:
    import sys

    ROOT_FOR_IMPORT = Path(__file__).resolve().parents[2]
    sys.path.insert(0, str(ROOT_FOR_IMPORT / "src"))
    from common.dictionary_paths import dictionary_dir  # type: ignore


ROOT = Path(__file__).resolve().parents[2]


def skill_id(name: str) -> str:
    return "SKILL_" + hashlib.sha1(name.encode("utf-8")).hexdigest()[:10].upper()


def apply_overlays(
    *,
    input_path: Path,
    overlay_path: Path,
    output_path: Path,
    skill_data: Dict[str, Any],
) -> Dict[str, Any]:
    """Apply overlays without loading the corpus or overlay set into memory."""

    output_path.parent.mkdir(parents=True, exist_ok=True)
    sqlite_path = output_path.parent / ".routed_skill_overlays.tmp.sqlite3"
    if sqlite_path.exists():
        sqlite_path.unlink()
    connection = sqlite3.connect(sqlite_path)
    try:
        connection.execute(
            "CREATE TABLE overlay (task_id TEXT PRIMARY KEY, payload TEXT NOT NULL)"
        )
        overlay_rows = 0
        with overlay_path.open("r", encoding="utf-8-sig") as source:
            for line in source:
                if not line.strip():
                    continue
                row = json.loads(line)
                task_id = str(row.get("task_id") or "")
                if not task_id:
                    continue
                connection.execute(
                    "INSERT OR REPLACE INTO overlay(task_id,payload) VALUES (?,?)",
                    (
                        task_id,
                        json.dumps(row, ensure_ascii=False, separators=(",", ":")),
                    ),
                )
                overlay_rows += 1
        connection.commit()

        definitions = skill_data.get("skills", {})
        counts = {
            "input_rows": 0,
            "overlay_rows": overlay_rows,
            "overlays_applied": 0,
            "normalized_skills_added": 0,
            "oov_entities_retained": 0,
        }
        with (
            input_path.open("r", encoding="utf-8-sig") as source,
            output_path.open("w", encoding="utf-8", newline="\n") as output,
        ):
            for line in source:
                if not line.strip():
                    continue
                record = json.loads(line)
                counts["input_rows"] += 1
                task_id = str(record.get("jd_id") or "")
                stored = connection.execute(
                    "SELECT payload FROM overlay WHERE task_id=?", (task_id,)
                ).fetchone()
                if stored:
                    overlay = json.loads(stored[0])
                    record["open_skill_entities"] = (
                        overlay.get("extracted_entities") or []
                    )
                    record["oov_or_unresolved_skill_entities"] = (
                        overlay.get("oov_or_unresolved_entities") or []
                    )
                    record["keyword_skill_candidates"] = (
                        overlay.get("keyword_candidates") or []
                    )
                    known = set(record.get("unique_skill_names") or [])
                    for item in overlay.get("normalized_skills") or []:
                        name = str(item.get("standard_name") or "")
                        if not name or name in known or name not in definitions:
                            continue
                        definition = definitions[name]
                        normalized = {
                            "raw_skill": str(item.get("raw_span") or name),
                            "skill_id": skill_id(name),
                            "standard_name": name,
                            "category": definition.get("category"),
                            "parent_skill": definition.get("layer"),
                            "skill_level": None,
                            "source_type": "semantic_validated",
                            "evidence": item.get("evidence"),
                            "confidence": float(
                                item.get("normalization_confidence") or 0
                            ),
                            "is_pending": False,
                        }
                        record.setdefault("normalized_skills", []).append(normalized)
                        record.setdefault("unique_skill_names", []).append(name)
                        record.setdefault("unique_skill_ids", []).append(
                            normalized["skill_id"]
                        )
                        known.add(name)
                        counts["normalized_skills_added"] += 1
                    record["unique_skill_names"] = sorted(
                        set(record.get("unique_skill_names") or [])
                    )
                    record["unique_skill_ids"] = sorted(
                        set(record.get("unique_skill_ids") or [])
                    )
                    record["skill_semantic_pipeline_applied"] = True
                    counts["overlays_applied"] += 1
                    counts["oov_entities_retained"] += len(
                        record["oov_or_unresolved_skill_entities"]
                    )
                output.write(
                    json.dumps(record, ensure_ascii=False, separators=(",", ":"))
                    + "\n"
                )
        return {
            **counts,
            "output": str(output_path.resolve()),
            "policy": "new_file_only; mapped additions merged; OOV retained separately",
        }
    finally:
        connection.close()
        sqlite_path.unlink(missing_ok=True)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="回填分级语义技能结果")
    parser.add_argument("--input", required=True)
    parser.add_argument("--overlays", required=True)
    parser.add_argument("--output", required=True)
    parser.add_argument("--dictionary-version", default="candidate")
    parser.add_argument("--dictionary-dir")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    selected_dir = (
        Path(args.dictionary_dir)
        if args.dictionary_dir
        else dictionary_dir(args.dictionary_version)
    )
    skill_data = json.loads(
        (selected_dir / "skill_dict.reviewed.json").read_text(encoding="utf-8")
    )
    report = apply_overlays(
        input_path=Path(args.input),
        overlay_path=Path(args.overlays),
        output_path=Path(args.output),
        skill_data=skill_data,
    )
    report_path = Path(args.output).with_suffix(".report.json")
    report_path.write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
