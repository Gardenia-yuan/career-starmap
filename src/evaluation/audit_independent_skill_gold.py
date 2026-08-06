#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Audit dictionary-blind surface skill gold invariants."""

from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from pathlib import Path


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--output", required=True)
    args = parser.parse_args()

    with Path(args.input).open("r", encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    failures = []
    reasons: Counter[str] = Counter()
    accepted_count = observe_count = rejected_count = 0
    zero_rows = 0
    for index, row in enumerate(rows):
        jd_text = row.get("职位描述", "")
        accepted = json.loads(row.get("独立技能实体金标JSON") or "[]")
        observed = json.loads(row.get("独立技能实体观察池JSON") or "[]")
        rejected = json.loads(row.get("独立技能实体拒绝项JSON") or "[]")
        accepted_count += len(accepted)
        observe_count += len(observed)
        rejected_count += len(rejected)
        zero_rows += not accepted
        seen = set()
        for item in accepted:
            raw = str(item.get("raw_span") or "")
            evidence = str(item.get("evidence") or "")
            key = (raw.casefold(), str(item.get("label_type") or ""))
            reasons[str(item.get("reason") or "")] += 1
            row_failures = []
            if not raw or raw not in jd_text:
                row_failures.append("raw_span_not_literal")
            if not evidence or evidence not in jd_text or raw not in evidence:
                row_failures.append("invalid_evidence")
            if item.get("requirement_status") not in {
                "required", "preferred", "mentioned"
            }:
                row_failures.append("invalid_status")
            if item.get("label_type") not in {
                "hard_skill", "method_capability"
            }:
                row_failures.append("invalid_type")
            if key in seen:
                row_failures.append("duplicate_surface_type")
            seen.add(key)
            if row_failures:
                failures.append({
                    "row_index": index,
                    "招聘岗位": row.get("招聘岗位", ""),
                    "raw_span": raw,
                    "failures": row_failures,
                })
    report = {
        "rows": len(rows),
        "accepted_entity_count": accepted_count,
        "observe_entity_count": observe_count,
        "rejected_entity_count": rejected_count,
        "rows_without_accepted_skill": zero_rows,
        "literal_or_schema_failure_count": len(failures),
        "accepted_by_reason": dict(reasons),
        "passed": not failures and zero_rows == 0,
        "failures": failures,
        "dictionary_used": False,
    }
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if not report["passed"]:
        raise SystemExit(1)


if __name__ == "__main__":
    main()
