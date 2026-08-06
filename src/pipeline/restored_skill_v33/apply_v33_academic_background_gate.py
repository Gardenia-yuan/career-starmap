"""Remove predictions supported only by degree/major background clauses."""

from __future__ import annotations

import argparse
import csv
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any

try:
    from .apply_v33_requirement_section_gate import clean, occurrence_positions
except ImportError:  # Support direct script execution.
    from apply_v33_requirement_section_gate import clean, occurrence_positions


ROOT = Path(__file__).resolve().parent
DEFAULT_TEST = ROOT / "outputs" / "semantic_normalization_v3_0" / "NEWTEST_skill_entity_gold_v5_repaired.csv"
DEFAULT_PREDICTIONS = ROOT / "outputs" / "v3_3_entity_verifier_dev200" / "flash_accept" / "tiered_predictions.json"
DEFAULT_OUT = ROOT / "outputs" / "v3_3_entity_verifier_dev200" / "flash_accept_academic_gate"

CLAUSE_BOUNDARY = re.compile(r"[\n\r。；;，,！？!?：:]")
ACADEMIC_BACKGROUND = re.compile(
    r"(?:相关专业|专业背景|专业优先|专业毕业|专业本科|专业硕士|专业博士|"
    r"本科专业|硕士专业|博士专业|学历|学位|本科及以上|硕士及以上|博士及以上|"
    r"计算机类|理工科|工科背景)",
    re.IGNORECASE,
)


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def local_clause(text: str, position: int) -> str:
    left = 0
    right = len(text)
    for match in CLAUSE_BOUNDARY.finditer(text):
        if match.end() <= position:
            left = match.end()
            continue
        right = match.start()
        break
    return clean(text[left:right])[:240]


def decide_academic_background(text: str, span: str) -> dict[str, str]:
    clauses = [local_clause(text, position) for position in occurrence_positions(text, span)]
    clauses = list(dict.fromkeys(clause for clause in clauses if clause))
    if not clauses:
        return {"action": "keep", "decision": "span_not_located_recall_safe", "evidence": ""}
    academic = [clause for clause in clauses if ACADEMIC_BACKGROUND.search(clause)]
    if len(academic) == len(clauses):
        return {
            "action": "remove",
            "decision": "academic_background_only",
            "evidence": academic[0],
        }
    return {
        "action": "keep",
        "decision": "has_non_academic_evidence",
        "evidence": next(clause for clause in clauses if clause not in academic),
    }


def run(test_path: Path, predictions_path: Path, output_dir: Path) -> dict[str, Any]:
    tests = {clean(row.get("测试ID")): row for row in read_csv(test_path)}
    payload = json.loads(predictions_path.read_text(encoding="utf-8"))
    audit = []
    items = []
    for item in payload.get("items", []):
        test_id = clean(item.get("test_id"))
        source = tests[test_id]
        text = clean(source.get("职位描述"))
        kept = []
        for skill in item.get("skills", []):
            span = clean(skill.get("raw_span"))
            decision = decide_academic_background(text, span)
            audit.append(
                {
                    "test_id": test_id,
                    "title": clean(source.get("招聘岗位")),
                    "raw_span": span,
                    "label_type": clean(skill.get("label_type")),
                    "source": clean(skill.get("source")),
                    "confidence": skill.get("confidence", ""),
                    **decision,
                }
            )
            if decision["action"] == "keep":
                kept.append({**skill, "academic_background_gate": decision["decision"]})
        items.append({**item, "skills": kept})
    output_dir.mkdir(parents=True, exist_ok=True)
    result = {
        **payload,
        "pipeline": payload.get("pipeline", "") + " -> v3_3_academic_background_gate",
        "academic_background_gate": {"version": "v3_3_academic_background_gate_1", "gold_consulted": False},
        "items": items,
    }
    (output_dir / "tiered_predictions.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    fields = ["action", "decision", "test_id", "title", "raw_span", "label_type", "source", "confidence", "evidence"]
    with (output_dir / "academic_background_gate_audit.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(audit)
    counts = Counter(row["decision"] for row in audit)
    report = {
        "version": "v3_3_academic_background_gate_1",
        "source_prediction_count": len(audit),
        "final_prediction_count": sum(len(item["skills"]) for item in items),
        "removed_count": sum(row["action"] == "remove" for row in audit),
        "decision_counts": dict(sorted(counts.items())),
        "gold_consulted": False,
    }
    (output_dir / "academic_background_gate_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", default=str(DEFAULT_TEST))
    parser.add_argument("--predictions", default=str(DEFAULT_PREDICTIONS))
    parser.add_argument("--output", default=str(DEFAULT_OUT))
    args = parser.parse_args()
    print(json.dumps(run(Path(args.input), Path(args.predictions), Path(args.output)), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
