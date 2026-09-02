"""Reference-free, source-grounded evaluation for ``ResumeData``.

The evaluator does not compare against a manually structured answer. It checks
whether extracted atomic fields are supported by ``ResumeData.raw_text`` and
whether known skills discoverable in that source were retained.

Input JSONL format (one parser output per line)::

    {"id": "resume-001", "resume": {"raw_text": "...", ...}}

The default quality gate is intentionally strict (100 samples and 0.90
threshold). Use ``--min-samples 1`` for a local smoke test only.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import unicodedata
from collections import defaultdict
from collections.abc import Iterable, Sequence
from pathlib import Path
from typing import Any

import jieba

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from app.models import ResumeData
from rag.config import SKILL_PATTERNS
from rag.skill_extraction import canonical_skill_name, contains_term


DEFAULT_THRESHOLD = 0.90
DEFAULT_MIN_SAMPLES = 100
SKILL_WEIGHT = 0.60
PROFILE_WEIGHT = 0.25
SCHEMA_WEIGHT = 0.15
GENERIC_SKILL_TERMS = {"agent"}
SKILL_SECTION_MARKERS = (
    "技能", "技术栈", "专业技能", "skill", "technical skill", "tool stack", "eda 工具"
)
SECTION_END_MARKERS = ("工作经历", "教育背景", "项目经历", "项目经验", "自我评价", "证书")


def _normalise(value: str) -> str:
    value = unicodedata.normalize("NFKC", value or "").casefold()
    return re.sub(r"[\s\W_]+", "", value, flags=re.UNICODE)


def _display_normalise(value: str) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", value or "")).strip()


def _canonical_skill(value: str) -> str:
    return _normalise(canonical_skill_name(_display_normalise(value)))


def _unique(values: Iterable[str]) -> set[str]:
    return {value for value in values if value}


def _token_overlap_supported(source_text: str, value: str, threshold: float = 0.75) -> bool:
    """Allow harmless Chinese word-order and punctuation variation."""
    tokens = {
        _normalise(token)
        for token in jieba.lcut(_display_normalise(value))
        if len(_normalise(token)) >= 2
    }
    if not tokens:
        return False
    source = _normalise(source_text)
    covered = sum(token in source for token in tokens)
    return covered / len(tokens) >= threshold


def _date_normalise(value: str) -> str:
    """Normalize common date ranges before searching source text."""
    value = _display_normalise(value)
    value = re.sub(r"[\u2012\u2013\u2014\u2212]", "-", value)
    value = re.sub(r"\s*[-/]\s*", " - ", value)
    return _normalise(value)


def _source_candidates(source_text: str) -> dict[str, set[str]]:
    """Extract high-precision, dictionary-backed candidates from raw text.

    This is deliberately a *discoverable candidate inventory*, not a hidden
    substitute for human ground truth. Out-of-taxonomy skills are reported as
    out of scope instead of being silently counted as false negatives.
    """
    candidates: set[str] = set()
    skill_source = _extract_skill_section(source_text)
    for canonical, aliases in SKILL_PATTERNS.items():
        canonical_key = _canonical_skill(canonical)
        if canonical_key in GENERIC_SKILL_TERMS:
            continue
        if any(contains_term(skill_source, alias) for alias in (canonical, *aliases)):
            candidates.add(_canonical_skill(canonical))
    return {"skill_elements": candidates}


def _extract_skill_section(source_text: str) -> str:
    """Return likely skill/tool sections, avoiding summary-only platform terms.

    The fallback to the full source keeps plain-text resumes evaluable. In a
    headed Markdown resume, scanning only the skill section prevents words such
    as ``MCU``/``SoC`` from the summary or project prose being treated as
    mandatory skill omissions.
    """
    lines = source_text.splitlines()
    started = False
    collected: list[str] = []
    for line in lines:
        compact = _display_normalise(line).lstrip("#*- ").casefold()
        if any(marker.casefold() in compact for marker in SECTION_END_MARKERS):
            if started:
                break
        if any(marker.casefold() in compact for marker in SKILL_SECTION_MARKERS):
            started = True
        if started:
            collected.append(line)
    return "\n".join(collected) if collected else source_text


def _skill_values(resume: ResumeData) -> list[tuple[str, str]]:
    values: list[tuple[str, str]] = [("technical_skills", item) for item in resume.technical_skills]
    values.extend(
        ("projects.technologies", technology)
        for project in resume.projects
        for technology in project.technologies
    )
    return [(field, value) for field, value in values if _display_normalise(value)]


def _profile_values(resume: ResumeData) -> list[tuple[str, str]]:
    values: list[tuple[str, str]] = []
    for index, item in enumerate(resume.work_experience):
        for field, value in (
            ("work_experience.company", item.company),
            ("work_experience.role", item.role),
            ("work_experience.years", item.years),
        ):
            if _display_normalise(value):
                values.append((f"{field}[{index}]", value))
    for index, item in enumerate(resume.education):
        for field, value in (
            ("education.institution", item.institution),
            ("education.degree", item.degree),
            ("education.field", item.field),
            ("education.years", item.years),
        ):
            if _display_normalise(value):
                values.append((f"{field}[{index}]", value))
    for index, item in enumerate(resume.projects):
        if _display_normalise(item.name):
            values.append((f"projects.name[{index}]", item.name))
    values.extend(
        ("certifications", value)
        for value in resume.certifications
        if _display_normalise(value)
    )
    return values


def _find_span(source_text: str, value: str, *, skill: bool = False) -> tuple[bool, str, str]:
    """Return support status, match type, and a short source evidence span."""
    if not value:
        return False, "empty", ""
    if skill:
        canonical = canonical_skill_name(_display_normalise(value))
        aliases = (canonical, *SKILL_PATTERNS.get(canonical, ()))
        for alias in aliases:
            if contains_term(source_text, alias):
                position = source_text.casefold().find(alias.casefold())
                return True, "alias" if alias.casefold() != canonical.casefold() else "exact", _span(source_text, position, len(alias))
        # Skills outside the controlled catalog still count as supported when
        # their normalized literal text is present in the source.
        normalized_source = _normalise(source_text)
        normalized_value = _normalise(value)
        if normalized_value and normalized_value in normalized_source:
            return True, "exact_normalized", _span(source_text, 0, len(value))
        if _token_overlap_supported(source_text, value):
            return True, "token_overlap", _span(source_text, 0, len(value))
        return False, "unsupported", ""

    normalized_source = _normalise(source_text)
    normalized_value = _normalise(value)
    if re.fullmatch(r"[A-Za-z0-9+.#/& -]+", _display_normalise(value)):
        if contains_term(source_text, _display_normalise(value)):
            position = source_text.casefold().find(_display_normalise(value).casefold())
            return True, "exact_boundary", _span(source_text, position, len(value))
    if normalized_value and normalized_value in normalized_source:
        position = source_text.casefold().find(_display_normalise(value).casefold())
        if position < 0:
            position = 0
        return True, "exact_normalized", _span(source_text, position, len(value))
    if _date_normalise(value) and _date_normalise(value) in _date_normalise(source_text):
        return True, "date_normalized", _span(source_text, 0, min(len(source_text), 160))
    return False, "unsupported", ""


def _span(source_text: str, position: int, length: int, width: int = 100) -> str:
    if position < 0:
        return ""
    start = max(0, position - width // 2)
    end = min(len(source_text), position + max(length, 1) + width // 2)
    return _display_normalise(source_text[start:end])


def _metric(tp: int, fp: int, fn: int) -> dict[str, Any]:
    total = tp + fp + fn
    if total == 0:
        return {"available": False, "tp": 0, "fp": 0, "fn": 0, "precision": None, "recall": None, "f1": None}
    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0
    return {
        "available": True,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
    }


def _comprehensive_score(
    skill_f1: float | None,
    profile_precision: float | None,
    schema_consistency: float | None,
) -> float | None:
    """Calculate the normalized 0-1 comprehensive source-alignment score."""
    available = [
        (SKILL_WEIGHT, skill_f1),
        (PROFILE_WEIGHT, profile_precision),
        (SCHEMA_WEIGHT, schema_consistency),
    ]
    available = [(weight, float(value)) for weight, value in available if value is not None]
    weight_sum = sum(weight for weight, _ in available)
    return sum(weight * value for weight, value in available) / weight_sum if weight_sum else None


def _schema_checks(resume: ResumeData) -> tuple[int, int, list[str]]:
    checks: list[tuple[bool, str]] = []
    # The same skill may legitimately appear in the global skill inventory and
    # in a project's technology list. Only duplicates within one list are
    # structural errors.
    skill_keys = [_canonical_skill(value) for value in resume.technical_skills]
    checks.append((len(skill_keys) == len(set(skill_keys)), "duplicate technical skills"))
    for group_name, records in (
        ("work_experience", resume.work_experience),
        ("education", resume.education),
        ("projects", resume.projects),
    ):
        keys = []
        for record in records:
            if group_name == "work_experience":
                keys.append((_normalise(record.company), _normalise(record.role), _date_normalise(record.years)))
            elif group_name == "education":
                keys.append((_normalise(record.institution), _normalise(record.degree), _normalise(record.field), _date_normalise(record.years)))
            else:
                keys.append((_normalise(record.name), tuple(sorted(_canonical_skill(value) for value in record.technologies))))
        checks.append((len(keys) == len(set(keys)), f"duplicate {group_name}"))
    for index, project in enumerate(resume.projects):
        technology_keys = [_canonical_skill(value) for value in project.technologies]
        checks.append((len(technology_keys) == len(set(technology_keys)), f"duplicate project technologies[{index}]"))
    for item in resume.work_experience:
        years = re.findall(r"(?:19|20)\d{2}", item.years)
        if len(years) >= 2:
            checks.append((int(years[0]) <= int(years[-1]), f"invalid work date: {item.years}"))
    for item in resume.education:
        years = re.findall(r"(?:19|20)\d{2}", item.years)
        if len(years) >= 2:
            checks.append((int(years[0]) <= int(years[-1]), f"invalid education date: {item.years}"))
    passed = sum(valid for valid, _ in checks)
    return passed, len(checks), [message for valid, message in checks if not valid]


def evaluate_resume_source(resume: ResumeData, *, max_evidence_items: int = 200) -> dict[str, Any]:
    """Evaluate one parsed resume against its own preserved source text."""
    source_text = resume.raw_text or ""
    if not source_text.strip():
        raise ValueError("ResumeData.raw_text is required for source alignment evaluation")

    skill_totals = {"tp": 0, "fp": 0, "fn": 0}
    profile_totals = {"tp": 0, "fp": 0, "fn": 0}
    evidence_items: list[dict[str, Any]] = []
    predicted_skills = _unique(_canonical_skill(value) for _, value in _skill_values(resume))
    source_skills = _source_candidates(source_text)["skill_elements"]
    for field, value in _skill_values(resume):
        supported, match_type, span = _find_span(source_text, value, skill=True)
        if supported:
            skill_totals["tp"] += 1
        else:
            skill_totals["fp"] += 1
        if len(evidence_items) < max_evidence_items:
            evidence_items.append({"field": field, "value": value, "supported": supported, "match_type": match_type, "source_span": span})
    skill_totals["fn"] = len(source_skills - predicted_skills)

    for field, value in _profile_values(resume):
        supported, match_type, span = _find_span(source_text, value)
        if supported:
            profile_totals["tp"] += 1
        else:
            profile_totals["fp"] += 1
        if len(evidence_items) < max_evidence_items:
            evidence_items.append({"field": field, "value": value, "supported": supported, "match_type": match_type, "source_span": span})

    schema_passed, schema_total, schema_errors = _schema_checks(resume)
    skill_metric = _metric(**skill_totals)
    profile_metric = _metric(**profile_totals)
    schema_score = round(schema_passed / schema_total, 4) if schema_total else None
    comprehensive = _comprehensive_score(skill_metric["f1"], profile_metric["precision"], schema_score)
    return {
        "source_characters": len(source_text),
        "source_sha256": hashlib.sha256(source_text.encode("utf-8")).hexdigest(),
        "source_candidate_counts": {"skill_elements": len(source_skills)},
        "source_candidate_hits": len(source_skills & predicted_skills),
        "components": {
            "skill_evidence": skill_metric,
            "profile_evidence": profile_metric,
            "skill_discoverable_recall": round(
                len(source_skills & predicted_skills) / len(source_skills), 4
            ) if source_skills else None,
            "schema_consistency": schema_score,
        },
        "comprehensive_score": round(comprehensive, 4) if comprehensive is not None else None,
        "comprehensive_score_percent": round(comprehensive * 100, 2) if comprehensive is not None else None,
        "schema_errors": schema_errors,
        "evidence_items": evidence_items,
    }


def _aggregate(reports: Sequence[dict[str, Any]], threshold: float, min_samples: int) -> dict[str, Any]:
    totals = defaultdict(lambda: {"tp": 0, "fp": 0, "fn": 0})
    recall_hits = 0
    recall_candidates = 0
    schema_passed = 0
    schema_total = 0
    for report in reports:
        for name in ("skill_evidence", "profile_evidence"):
            metric = report["components"][name]
            for key in ("tp", "fp", "fn"):
                totals[name][key] += metric[key]
        source_count = report["source_candidate_counts"]["skill_elements"]
        if source_count:
            recall_hits += report["source_candidate_hits"]
            recall_candidates += source_count
        checks = report["components"]["schema_consistency"]
        if checks is not None:
            schema_passed += checks
            schema_total += 1
    components = {
        name: _metric(values["tp"], values["fp"], values["fn"])
        for name, values in totals.items()
    }
    skill_f1 = components.get("skill_evidence", {}).get("f1")
    profile_precision = components.get("profile_evidence", {}).get("precision")
    discoverable_recall = recall_hits / recall_candidates if recall_candidates else None
    schema_score = schema_passed / schema_total if schema_total else None
    overall = _comprehensive_score(skill_f1, profile_precision, schema_score)
    sample_count = len(reports)
    quality_gate = {
        "minimum_samples_passed": sample_count >= min_samples,
        "skill_source_f1_passed": skill_f1 is not None and skill_f1 >= threshold,
        "skill_discoverable_recall_passed": discoverable_recall is not None and discoverable_recall >= threshold,
        "source_extraction_score_passed": overall is not None and overall >= threshold,
        "schema_consistency_passed": schema_score is not None and schema_score >= 0.95,
    }
    quality_gate["passed"] = all(quality_gate.values())
    return {
        "sample_count": sample_count,
        "minimum_samples": min_samples,
        "threshold": threshold,
        "components": components,
        "skill_discoverable_recall": round(discoverable_recall, 4) if discoverable_recall is not None else None,
        "schema_consistency": round(schema_score, 4) if schema_score is not None else None,
        "source_extraction_score": round(overall, 4) if overall is not None else None,
        "comprehensive_score": round(overall, 4) if overall is not None else None,
        "comprehensive_score_percent": round(overall * 100, 2) if overall is not None else None,
        "quality_gate": quality_gate,
        "sample_reports": list(reports),
    }


def load_resumes(path: Path) -> list[tuple[str, ResumeData]]:
    resumes: list[tuple[str, ResumeData]] = []
    seen: set[str] = set()
    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"Line {line_number}: invalid JSON") from exc
            if not isinstance(item, dict) or not isinstance(item.get("id"), str) or not item["id"].strip():
                raise ValueError(f"Line {line_number}: id is required")
            case_id = item["id"].strip()
            if case_id in seen:
                raise ValueError(f"Line {line_number}: duplicate id '{case_id}'")
            payload = item.get("resume", item)
            if not isinstance(payload, dict):
                raise ValueError(f"Line {line_number}: resume must be an object")
            resumes.append((case_id, ResumeData.model_validate(payload)))
            seen.add(case_id)
    return resumes


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate ResumeData against its preserved source text.")
    parser.add_argument("input", type=Path, help="JSONL parser outputs with id and resume/raw_text")
    parser.add_argument("--threshold", type=float, default=DEFAULT_THRESHOLD)
    parser.add_argument("--min-samples", type=int, default=DEFAULT_MIN_SAMPLES)
    parser.add_argument("--max-evidence-items", type=int, default=200)
    parser.add_argument(
        "--include-evidence",
        action="store_true",
        help="Include potentially sensitive field values and source spans in the report",
    )
    parser.add_argument("--output", type=Path, help="Optional JSON report path")
    args = parser.parse_args()
    if not 0.0 < args.threshold <= 1.0:
        parser.error("--threshold must be in (0, 1]")
    if args.min_samples < 1:
        parser.error("--min-samples must be at least 1")
    inputs = load_resumes(args.input)
    reports = []
    for case_id, resume in inputs:
        report = evaluate_resume_source(resume, max_evidence_items=args.max_evidence_items)
        if not args.include_evidence:
            report.pop("evidence_items", None)
        report["id"] = case_id
        reports.append(report)
    result = _aggregate(reports, args.threshold, args.min_samples)
    output = json.dumps(result, ensure_ascii=False, indent=2)
    print(output)
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(output + "\n", encoding="utf-8")
    return 0 if result["quality_gate"]["passed"] else 2


if __name__ == "__main__":
    raise SystemExit(main())
