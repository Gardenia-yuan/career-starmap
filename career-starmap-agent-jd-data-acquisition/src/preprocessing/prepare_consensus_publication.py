#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把双模型共识表转换成保守、可追溯的字典发布表。"""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List


REVIEW_FIELDS = [
    "candidate_id", "candidate_type", "raw_term", "frequency", "company_count", "years",
    "evidence_summary", "decision", "suggested_standard_name", "category", "layer",
    "aliases", "definition", "reason", "confidence", "evidence_ids", "validation_errors",
    "human_decision", "human_comment", "publication_decision", "approval_basis",
]


def create_publication_review(
    consensus_path: Path,
    output_path: Path,
    allowed_statuses: set[str] | None = None,
) -> Dict[str, Any]:
    """仅发布无校验错误、双模型动作和目标一致的高置信候选。"""
    allowed = allowed_statuses or {"strong_action_consensus"}
    rows: List[Dict[str, str]] = []
    counts: Counter[str] = Counter()
    with consensus_path.open("r", encoding="utf-8-sig", newline="") as handle:
        for source in csv.DictReader(handle):
            status = str(source.get("consensus_status") or "")
            approved = status in allowed
            decision = str(source.get("pro_decision") or "observe")
            if decision not in {"add", "merge_alias"}:
                approved = False
            row = {
                "candidate_id": source.get("candidate_id", ""),
                "candidate_type": source.get("candidate_type", ""),
                "raw_term": source.get("raw_term", ""),
                "frequency": source.get("frequency", ""),
                "company_count": source.get("company_count", ""),
                "years": source.get("years", "[]"),
                "evidence_summary": source.get("evidence_summary", "[]"),
                "decision": decision,
                "suggested_standard_name": source.get("pro_standard_name", ""),
                "category": source.get("pro_category", ""),
                "layer": source.get("pro_layer", ""),
                "aliases": source.get("pro_aliases", "[]"),
                "definition": source.get("pro_definition", ""),
                "reason": source.get("pro_reason", ""),
                "confidence": source.get("pro_confidence", ""),
                "evidence_ids": source.get("pro_evidence_ids", "[]"),
                "validation_errors": source.get("pro_validation_errors", "[]"),
                "human_decision": "",
                "human_comment": "",
                "publication_decision": "approve" if approved else "hold",
                "approval_basis": (
                    "dual_model_high_confidence_consensus_and_program_validation"
                    if approved else f"not_published:{status}"
                ),
            }
            rows.append(row)
            counts["approved" if approved else "held"] += 1
            if approved:
                counts[f"approved_{row['candidate_type']}"] += 1
                counts[f"approved_{decision}"] += 1

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=REVIEW_FIELDS)
        writer.writeheader()
        writer.writerows(rows)
    report = {
        "input": str(consensus_path.resolve()),
        "output": str(output_path.resolve()),
        "allowed_statuses": sorted(allowed),
        "automatic_publication_is_conservative": True,
        **dict(counts),
    }
    report_path = output_path.with_suffix(".report.json")
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="生成双模型高置信共识字典发布表")
    parser.add_argument("--consensus", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()
    report = create_publication_review(Path(args.consensus), Path(args.output))
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
