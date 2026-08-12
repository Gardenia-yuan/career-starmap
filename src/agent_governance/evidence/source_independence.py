"""Deterministic multi-source support accounting without new embeddings."""

from __future__ import annotations

from collections import Counter
from typing import Any, Iterable, Mapping

from ..schemas import CopyRisk, SourceSupportVector, SupportLevel


def _text(value: Any) -> str:
    return str(value or "").strip()


def _sources(row: Mapping[str, Any]) -> set[str]:
    values = {_text(value) for value in row.get("source_names") or [] if _text(value)}
    if _text(row.get("source_name")):
        values.add(_text(row.get("source_name")))
    for source in row.get("source_provenance") or []:
        if isinstance(source, Mapping) and _text(source.get("source_name")):
            values.add(_text(source.get("source_name")))
    return values


def _company(row: Mapping[str, Any]) -> str:
    return _text(row.get("company_id") or row.get("company") or row.get("company_name")).casefold()


def _cluster(row: Mapping[str, Any]) -> str:
    return _text(
        row.get("duplicate_cluster_id")
        or row.get("content_hash")
        or row.get("jd_id")
    )


def calculate_source_support(
    records: Iterable[Mapping[str, Any]],
    thresholds: Mapping[str, Any],
    extra_risk_flags: Iterable[str] = (),
) -> SourceSupportVector:
    """Calculate support from one row per canonical JD where possible."""

    by_jd: dict[str, Mapping[str, Any]] = {}
    for index, row in enumerate(records):
        jd_id = _text(row.get("jd_id")) or f"ROW_{index:08d}"
        by_jd.setdefault(jd_id, row)
    values = list(by_jd.values())
    clusters = {_cluster(row) for row in values if _cluster(row)}
    companies = {_company(row) for row in values if _company(row)}
    source_counts: Counter[str] = Counter()
    all_sources: set[str] = set()
    years: list[int] = []
    flags = {str(value) for value in extra_risk_flags if str(value)}
    raw_count = 0
    for row in values:
        raw_count += max(
            1,
            int(row.get("cross_source_near_duplicate_count") or 0),
            int(row.get("cross_source_exact_duplicate_count") or 0),
        )
        sources = _sources(row)
        all_sources.update(sources)
        source_counts.update(sources)
        for flag in row.get("source_quality_flags") or []:
            flags.add(str(flag))
        try:
            year = int(row.get("year"))
        except (TypeError, ValueError):
            year = 0
        if year > 0:
            years.append(year)

    canonical_count = len(values)
    denominator = max(canonical_count, 1)
    concentration = max(source_counts.values(), default=0) / denominator
    concentration = min(max(concentration, 0.0), 1.0)
    duplicate_ratio = len(clusters) / max(raw_count, 1)
    high_risk_marker = bool(flags & {
        "cross_company_copy_risk", "copy_cluster_dominated", "COPY_CLUSTER_DOMINATED"
    })
    if high_risk_marker or duplicate_ratio < 0.5:
        copy_risk = CopyRisk.HIGH
    elif raw_count > len(clusters) or concentration >= float(thresholds["source_concentration_warning"]):
        copy_risk = CopyRisk.MEDIUM
    else:
        copy_risk = CopyRisk.LOW

    low = (
        len(clusters) < int(thresholds["low_min_clusters"])
        or len(companies) < int(thresholds["low_min_companies"])
        or len(clusters) <= 1
    )
    high = (
        len(clusters) >= int(thresholds["high_min_clusters"])
        and len(companies) >= int(thresholds["high_min_companies"])
        and len(all_sources) >= int(thresholds["high_min_sources"])
        and copy_risk is not CopyRisk.HIGH
        and concentration < float(thresholds["source_concentration_warning"])
    )
    level = SupportLevel.LOW if low else SupportLevel.HIGH if high else SupportLevel.MEDIUM
    limitations: list[str] = []
    if not all_sources:
        limitations.append("SOURCE_IDENTITY_MISSING")
    if not companies:
        limitations.append("COMPANY_IDENTITY_MISSING")
    if concentration >= float(thresholds["source_concentration_warning"]):
        limitations.append("SOURCE_CONCENTRATION_HIGH")
    if copy_risk is CopyRisk.HIGH:
        limitations.append("COPY_RISK_HIGH")
    if years and max(years) == min(years):
        limitations.append("EMERGING_SHORT_WINDOW")

    earliest = min(years) if years else None
    latest = max(years) if years else None
    return SourceSupportVector(
        raw_jd_count=raw_count,
        deduplicated_cluster_count=len(clusters),
        independent_company_count=len(companies),
        independent_source_count=len(all_sources),
        earliest_year=earliest,
        latest_year=latest,
        time_span_years=(latest - earliest) if earliest is not None and latest is not None else 0,
        source_concentration=round(concentration, 6),
        copy_risk=copy_risk,
        effective_support_level=level,
        limitations=limitations,
    )

