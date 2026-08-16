"""Evidence catalog tools restricted by an immutable EvidenceScope."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections import Counter
from typing import Any, Mapping, Sequence

from pydantic import Field

from ..schemas import EvidenceRecord, EvidenceScope, EvidenceType, GovernanceBundle, StrictModel


class EvidenceIdInput(StrictModel):
    evidence_id: str = Field(min_length=1)


class CandidateEvidenceInput(StrictModel):
    subject_id: str = Field(min_length=1)
    evidence_type: EvidenceType
    limit: int = Field(default=5, ge=1, le=20)


class DuplicateClusterInput(StrictModel):
    duplicate_cluster_id: str = Field(min_length=1)
    limit: int = Field(default=10, ge=1, le=20)


def _text(value: Any) -> str:
    return str(value or "").strip()


def _company_id(record: Mapping[str, Any]) -> str | None:
    company = unicodedata.normalize(
        "NFKC", _text(record.get("company") or record.get("company_name"))
    ).casefold()
    company = re.sub(r"\s+", "", company)
    return "COMP_" + hashlib.sha256(company.encode("utf-8")).hexdigest()[:16].upper() if company else None


def _sources(record: Mapping[str, Any]) -> tuple[list[str], list[str]]:
    names = {_text(record.get("source_name"))} if _text(record.get("source_name")) else set()
    locators = {_text(record.get("source_url"))} if _text(record.get("source_url")) else set()
    for source in record.get("source_provenance") or []:
        if not isinstance(source, Mapping):
            continue
        if _text(source.get("source_name")):
            names.add(_text(source.get("source_name")))
        for key in ("source_url", "version_id", "raw_payload_uri"):
            if _text(source.get(key)):
                locators.add(_text(source.get(key)))
    return sorted(names), sorted(locators)


def _quality_flags(record: Mapping[str, Any]) -> list[str]:
    quality = record.get("collection_quality") or {}
    flags = set()
    if isinstance(quality, Mapping):
        flags.update(str(value) for value in quality.get("fetch_warnings") or [] if str(value))
        if quality.get("cross_source_validated"):
            flags.add("cross_source_validated")
        if _text(quality.get("fetch_status")) == "partial":
            flags.add("partial_fetch")
    return sorted(flags)


def _record_base(
    bundle: GovernanceBundle,
    record: Mapping[str, Any],
    evidence_type: EvidenceType,
    evidence_text: str,
    suffix: str,
    standard_item: str | None = None,
    confidence: float | None = None,
) -> EvidenceRecord:
    jd_id = _text(record.get("jd_id"))
    content_hash = _text(record.get("content_hash")) or hashlib.sha256(
        _text(record.get("jd_text")).encode("utf-8")
    ).hexdigest()
    names, locators = _sources(record)
    try:
        year = int(record.get("year")) if record.get("year") not in (None, "") else None
    except (TypeError, ValueError):
        year = None
    subject = {
        "candidate_id": bundle.subject_id if bundle.task_type.value == "new_job" else None,
        "change_id": bundle.subject_id if bundle.task_type.value == "ability_change" else None,
    }
    stable = hashlib.sha256(f"{jd_id}\x1f{suffix}\x1f{evidence_text}".encode("utf-8")).hexdigest()[:16].upper()
    return EvidenceRecord(
        evidence_id=f"{bundle.subject_id}_AUTO_{stable}",
        **subject,
        jd_id=jd_id,
        source_names=names,
        source_locators=locators,
        company_id=_company_id(record),
        published_at=_text(record.get("publish_time")) or None,
        year=year,
        evidence_type=evidence_type,
        evidence_text=evidence_text,
        standard_item=standard_item,
        extraction_confidence=confidence,
        duplicate_cluster_id="CONTENT_" + content_hash.lower(),
        content_hash=content_hash,
        source_quality_flags=_quality_flags(record),
        raw_job_title=_text(record.get("raw_job_title")) or None,
    )


def build_evidence_catalog(
    bundle: GovernanceBundle,
    scope: EvidenceScope,
    structured_records: Sequence[Mapping[str, Any]],
) -> list[EvidenceRecord]:
    if bundle.subject_id != scope.subject_id:
        raise ValueError("EvidenceScope与GovernanceBundle subject不一致")
    allowed_jds = set(scope.authorized_jd_ids)
    catalog = {row.evidence_id: row for row in bundle.allowed_evidence if row.jd_id in allowed_jds}
    for record in structured_records:
        jd_id = _text(record.get("jd_id"))
        if jd_id not in allowed_jds:
            continue
        if scope.allow_raw_jd_title and EvidenceType.RAW_JD_TITLE in scope.allowed_evidence_types:
            title = _text(record.get("raw_job_title"))
            if title:
                row = _record_base(bundle, record, EvidenceType.RAW_JD_TITLE, title, "title")
                catalog.setdefault(row.evidence_id, row)
        if scope.allow_raw_jd_text and EvidenceType.RAW_JD_TEXT in scope.allowed_evidence_types:
            text = _text(record.get("jd_text"))
            if text:
                row = _record_base(bundle, record, EvidenceType.RAW_JD_TEXT, text, "text")
                catalog.setdefault(row.evidence_id, row)
        specifications = (
            ("normalized_skills", "skill_id", EvidenceType.SKILL),
            ("normalized_responsibilities", "responsibility_id", EvidenceType.RESPONSIBILITY),
            ("normalized_scenarios", "scenario_id", EvidenceType.SCENARIO),
        )
        for list_key, id_key, evidence_type in specifications:
            if evidence_type not in scope.allowed_evidence_types:
                continue
            for item in record.get(list_key) or []:
                text = _text(item.get("evidence") or item.get("standard_name"))
                if not text:
                    continue
                try:
                    confidence = float(item.get("confidence")) if item.get("confidence") not in (None, "") else None
                except (TypeError, ValueError):
                    confidence = None
                row = _record_base(
                    bundle,
                    record,
                    evidence_type,
                    text,
                    f"{id_key}:{_text(item.get(id_key))}",
                    standard_item=_text(item.get("standard_name")) or None,
                    confidence=confidence,
                )
                catalog.setdefault(row.evidence_id, row)
    return sorted(catalog.values(), key=lambda row: (row.jd_id, row.evidence_type.value, row.evidence_id))


def get_evidence(catalog: Sequence[EvidenceRecord], request: EvidenceIdInput) -> EvidenceRecord | None:
    return next((row for row in catalog if row.evidence_id == request.evidence_id), None)


def search_candidate_evidence(
    catalog: Sequence[EvidenceRecord],
    scope: EvidenceScope,
    request: CandidateEvidenceInput,
) -> list[EvidenceRecord]:
    if request.subject_id != scope.subject_id:
        raise PermissionError("请求subject不在EvidenceScope中")
    limit = min(request.limit, scope.max_records_per_call)
    return [row for row in catalog if row.evidence_type is request.evidence_type][:limit]


def get_duplicate_cluster(
    catalog: Sequence[EvidenceRecord], request: DuplicateClusterInput
) -> list[EvidenceRecord]:
    return [
        row for row in catalog if row.duplicate_cluster_id == request.duplicate_cluster_id
    ][:request.limit]


def get_time_distribution(catalog: Sequence[EvidenceRecord]) -> dict[str, Any]:
    counts = Counter(row.year for row in catalog if row.year is not None)
    return {"year_counts": dict(sorted(counts.items())), "evidence_count": len(catalog)}

