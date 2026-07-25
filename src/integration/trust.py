"""Explainable multi-source trust assessment kept separate from core extraction."""

from __future__ import annotations

import hashlib
import re
from dataclasses import asdict, dataclass
from datetime import date, datetime, timezone
from typing import Any, Iterable, Mapping


def _first(record: Mapping[str, Any], *keys: str) -> Any:
    for key in keys:
        value = record.get(key)
        if value not in (None, ""):
            return value
    return None


def _date(value: Any) -> date | None:
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    match = re.search(r"(20\d{2})[-/.年](\d{1,2})[-/.月](\d{1,2})", str(value or ""))
    if not match:
        return None
    try:
        return date(*(int(item) for item in match.groups()))
    except ValueError:
        return None


def _content_hash(record: Mapping[str, Any]) -> str:
    existing = _first(record, "content_hash", "source_content_hash")
    if existing:
        return str(existing)
    text = str(_first(record, "full_text", "description", "cleaned_description") or "")
    normalized = re.sub(r"\s+", " ", text).strip().lower()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


@dataclass(frozen=True)
class TrustAssessment:
    schema_version: str
    record_count: int
    unique_content_count: int
    source_count: int
    company_count: int
    completeness: float
    recency: float
    source_diversity: float
    cross_source_corroboration: float
    duplicate_independence: float
    overall_score: float
    flags: list[str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def assess_evidence_group(
    records: Iterable[Mapping[str, Any]],
    *,
    reference_date: date | None = None,
) -> TrustAssessment:
    rows = list(records)
    if not rows:
        raise ValueError("at least one evidence record is required")
    reference_date = reference_date or datetime.now(timezone.utc).date()
    required_fields = (
        ("title_raw", "title", "raw_job_title"),
        ("company_raw", "company", "company_name"),
        ("full_text", "description", "cleaned_description"),
        ("source_name", "provider", "source_platform", "data_source"),
        ("publish_time_raw", "published_at", "publish_date"),
    )
    completeness_values = [
        sum(bool(_first(row, *aliases)) for aliases in required_fields) / len(required_fields)
        for row in rows
    ]
    sources = {
        str(_first(row, "source_name", "provider", "source_platform", "data_source"))
        for row in rows
        if _first(row, "source_name", "provider", "source_platform", "data_source")
    }
    companies = {
        str(_first(row, "company_raw", "company", "company_name"))
        for row in rows
        if _first(row, "company_raw", "company", "company_name")
    }
    hashes = {_content_hash(row) for row in rows}
    ages: list[int] = []
    for row in rows:
        published = _date(_first(row, "publish_time_raw", "published_at", "publish_date"))
        if published:
            ages.append(max(0, (reference_date - published).days))
    average_age = sum(ages) / len(ages) if ages else None
    if average_age is None:
        recency = 0.5
    elif average_age <= 180:
        recency = 1.0
    elif average_age <= 365:
        recency = 0.85
    elif average_age <= 730:
        recency = 0.65
    else:
        recency = 0.4
    source_diversity = min(1.0, len(sources) / 3)
    corroboration = min(1.0, min(len(sources), len(companies)) / 2)
    duplicate_independence = len(hashes) / len(rows)
    completeness = sum(completeness_values) / len(completeness_values)
    score = (
        completeness * 0.25
        + recency * 0.20
        + source_diversity * 0.20
        + corroboration * 0.25
        + duplicate_independence * 0.10
    )
    flags: list[str] = []
    if duplicate_independence < 0.75:
        flags.append("疑似复制JD占比较高")
    if len(sources) < 2:
        flags.append("缺少跨来源交叉验证")
    if len(companies) < 2:
        flags.append("证据集中于单一企业")
    if recency < 0.6:
        flags.append("数据可能存在明显时滞")
    if completeness < 0.8:
        flags.append("关键来源字段不完整")
    return TrustAssessment(
        schema_version="1.0",
        record_count=len(rows),
        unique_content_count=len(hashes),
        source_count=len(sources),
        company_count=len(companies),
        completeness=round(completeness, 4),
        recency=round(recency, 4),
        source_diversity=round(source_diversity, 4),
        cross_source_corroboration=round(corroboration, 4),
        duplicate_independence=round(duplicate_independence, 4),
        overall_score=round(score, 4),
        flags=flags,
    )
