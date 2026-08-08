#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Materialize evidence-first entity and normalization layers from cached runs."""

from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from pathlib import Path


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from tools.evaluation.build_independent_skill_gold_v4 import load_annotations  # noqa: E402
from tools.evaluation.evaluate_full_semantic_pipeline_surface import (  # noqa: E402
    load_normalized_chain,
)
from preprocessing.hybrid_skill_output import (  # noqa: E402
    assemble_hybrid_skill_output,
)
from preprocessing.prepare_cross_year_data import SkillMatcher  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--dictionary-dir", required=True)
    parser.add_argument("--flash-pro-dir", required=True)
    parser.add_argument("--output-jsonl", required=True)
    parser.add_argument("--output-report", required=True)
    parser.add_argument("--extraction-min", type=float, default=0.9)
    parser.add_argument("--normalization-min", type=float, default=0.9)
    args = parser.parse_args()

    with Path(args.input).open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    directory = Path(args.flash_pro_dir)
    tasks = json.loads(
        (directory / "open_extraction_tasks.json").read_text(encoding="utf-8")
    )
    if len(tasks) != len(rows):
        raise ValueError("Input rows and cached tasks are not aligned")
    annotations = load_annotations(directory)
    mapped, non_output, decisions = load_normalized_chain(
        directory,
        extraction_min=args.extraction_min,
        normalization_min=args.normalization_min,
    )
    skill_data = json.loads(
        (Path(args.dictionary_dir) / "skill_dict.reviewed.json").read_text(
            encoding="utf-8"
        )
    )
    matcher = SkillMatcher(skill_data)
    output_path = Path(args.output_jsonl)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    totals: Counter[str] = Counter()
    with output_path.open("w", encoding="utf-8", newline="\n") as handle:
        for row, task in zip(rows, tasks):
            task_id = str(task["task_id"])
            assembled = assemble_hybrid_skill_output(
                open_spans=annotations.get(task_id, []),
                normalized_rows=[
                    *mapped.get(task_id, []),
                    *non_output.get(task_id, []),
                ],
                keyword_rows=matcher.match(row.get("职位描述", "")),
                extraction_min=args.extraction_min,
                normalization_min=args.normalization_min,
            )
            totals.update(assembled["counts"])
            handle.write(json.dumps({
                "task_id": task_id,
                "招聘岗位": row.get("招聘岗位", ""),
                **assembled,
            }, ensure_ascii=False, separators=(",", ":")) + "\n")
    report = {
        "rows": len(rows),
        "dictionary_dir": str(Path(args.dictionary_dir).resolve()),
        "architecture": (
            "Flash open literal extraction -> BGE top-5 -> Pro evidence "
            "normalization; OOV retained; uncorroborated keywords candidate-only"
        ),
        "thresholds": {
            "extraction": args.extraction_min,
            "normalization": args.normalization_min,
        },
        "totals": dict(totals),
        "normalization_raw_decisions": dict(decisions),
        "api_called": False,
        "source": "validated cached Flash/Pro run",
    }
    Path(args.output_report).write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
