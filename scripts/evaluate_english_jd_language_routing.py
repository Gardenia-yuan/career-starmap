#!/usr/bin/env python3
"""Compare the two requested JD language routers and freeze the winner."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys
from typing import Any, Iterable


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.preprocessing.multilingual_jd import (  # noqa: E402
    character_ratio_decision,
    semantic_clause_decision,
)


DEFAULT_FIXTURE = ROOT / "tests" / "fixtures" / "english_jd_language_routing_v1.json"


def display_path(path: Path) -> str:
    try:
        return path.resolve().relative_to(ROOT).as_posix()
    except ValueError:
        return path.name


DEFAULT_REPORT = ROOT / "docs" / "project_docs" / "current" / "evidence" / "english_jd_language_routing_evaluation_v1.json"
DEFAULT_SELECTION = ROOT / "config" / "english_jd_language_routing_selected_v1.json"


def read_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"JSON object required: {path}")
    return value


def external_english_cases(path: Path | None) -> list[dict[str, Any]]:
    if path is None:
        return []
    rows: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8-sig") as handle:
        for index, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            envelope = json.loads(line)
            candidate = envelope.get("candidate") if isinstance(envelope.get("candidate"), dict) else envelope
            title = str(candidate.get("title_raw") or candidate.get("raw_job_title") or "")
            description = str(candidate.get("full_text") or candidate.get("jd_text") or "")
            if title and description:
                rows.append({
                    "case_id": f"EXTERNAL_EN_{index:02d}",
                    "title": title,
                    "description": description,
                    "expected_language": "en",
                    "needs_translation": True,
                    "source": "existing_official_ats_snapshot",
                })
    return rows


def metrics(rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    values = list(rows)
    tp = sum(row["expected"] and row["predicted"] for row in values)
    tn = sum(not row["expected"] and not row["predicted"] for row in values)
    fp = sum(not row["expected"] and row["predicted"] for row in values)
    fn = sum(row["expected"] and not row["predicted"] for row in values)
    total = len(values)
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "case_count": total,
        "correct": tp + tn,
        "accuracy": round((tp + tn) / total, 6) if total else 0.0,
        "translation_precision": round(precision, 6),
        "translation_recall": round(recall, 6),
        "translation_f1": round(f1, 6),
        "true_positive": tp,
        "true_negative": tn,
        "false_positive": fp,
        "false_negative": fn,
        "misclassified_case_ids": [row["case_id"] for row in values if row["expected"] != row["predicted"]],
    }


def evaluate_character(cases: list[dict[str, Any]], threshold: float) -> dict[str, Any]:
    decisions = []
    for case in cases:
        result = character_ratio_decision(case["title"], case["description"], threshold=threshold)
        decisions.append({
            "case_id": case["case_id"],
            "expected": bool(case["needs_translation"]),
            "predicted": result.needs_translation,
            "predicted_language": result.language,
            "diagnostics": dict(result.diagnostics),
        })
    return {
        "method": "character_ratio",
        "policy": {"method": "character_ratio", "threshold": threshold, "min_latin_chars": 40},
        "metrics": metrics(decisions),
        "decisions": decisions,
    }


def evaluate_semantic(cases: list[dict[str, Any]]) -> dict[str, Any]:
    decisions = []
    for case in cases:
        result = semantic_clause_decision(case["title"], case["description"])
        decisions.append({
            "case_id": case["case_id"],
            "expected": bool(case["needs_translation"]),
            "predicted": result.needs_translation,
            "expected_language": case["expected_language"],
            "predicted_language": result.language,
            "diagnostics": dict(result.diagnostics),
        })
    return {
        "method": "semantic_clause",
        "policy": {"method": "semantic_clause", "technical_terms": "built_in_v1"},
        "metrics": metrics(decisions),
        "decisions": decisions,
    }


def score_key(result: dict[str, Any]) -> tuple[float, float, float]:
    values = result["metrics"]
    return (
        float(values["accuracy"]),
        float(values["translation_f1"]),
        float(values["translation_precision"]),
    )


def compact_result(result: dict[str, Any], *, include_decisions: bool = False) -> dict[str, Any]:
    value = {
        "method": result["method"],
        "policy": result["policy"],
        "metrics": result["metrics"],
    }
    if include_decisions:
        value["decisions"] = [
            {key: item[key] for key in item if key != "diagnostics"}
            for item in result["decisions"]
        ]
    return value


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate English JD language routing strategies")
    parser.add_argument("--fixture", default=str(DEFAULT_FIXTURE))
    parser.add_argument("--external-english-jsonl")
    parser.add_argument("--report", default=str(DEFAULT_REPORT))
    parser.add_argument("--selection", default=str(DEFAULT_SELECTION))
    args = parser.parse_args()

    fixture = read_json(Path(args.fixture).resolve())
    cases = list(fixture["cases"])
    external_path = Path(args.external_english_jsonl).resolve() if args.external_english_jsonl else None
    cases.extend(external_english_cases(external_path))
    thresholds = [0.5, 0.6, 0.7, 0.8, 0.9]
    character_runs = [evaluate_character(cases, threshold) for threshold in thresholds]
    best_character = max(character_runs, key=score_key)
    semantic = evaluate_semantic(cases)
    candidates = [best_character, semantic]
    winner = max(candidates, key=lambda row: (*score_key(row), row["method"] == "semantic_clause"))
    reason = "higher accuracy/F1/precision"
    if score_key(best_character) == score_key(semantic):
        reason = "metric tie; semantic-clause policy selected because it explicitly guards Chinese JDs containing English technical terms"

    report = {
        "schema_version": "english_jd_language_routing_evaluation_v1",
        "scope": "small final-stage functional routing evaluation; not a generalization or production accuracy claim",
        "fixture": display_path(Path(args.fixture)),
        "external_english_source_used": bool(external_path),
        "case_count": len(cases),
        "synthetic_case_count": len(fixture["cases"]),
        "existing_official_ats_case_count": len(cases) - len(fixture["cases"]),
        "character_ratio_threshold_runs": [compact_result(item) for item in character_runs],
        "best_character_ratio": compact_result(best_character, include_decisions=True),
        "semantic_clause": compact_result(semantic, include_decisions=True),
        "selected_method": winner["method"],
        "selected_policy": winner["policy"],
        "selection_reason": reason,
        "full_corpus_rerun": False,
        "external_model_calls": 0,
    }
    selection = {
        "schema_version": "english_jd_language_routing_selected_v1",
        "status": "selected_by_small_functional_evaluation",
        "policy": winner["policy"],
        "selection_metrics": winner["metrics"],
        "evaluation_report": "docs/project_docs/current/evidence/english_jd_language_routing_evaluation_v1.json",
        "full_corpus_rerun_required": False,
    }
    report_path = Path(args.report).resolve()
    selection_path = Path(args.selection).resolve()
    report_path.parent.mkdir(parents=True, exist_ok=True)
    selection_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    selection_path.write_text(json.dumps(selection, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": "passed",
        "selected_method": report["selected_method"],
        "selected_metrics": winner["metrics"],
        "report": str(report_path),
        "selection": str(selection_path),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
