import json
from typing import Any, Literal

from app.domain.jd_record import JD_FIELDS_EN, JDBusinessFields
from app.models import DataSource, RawJob, RawJobVersion, TrendSignal, TrendSignalVersion
from app.services.lightweight_mapping import serialize_business_fields

SIGNAL_FIELDS = [
    "signal_id",
    "signal_type",
    "title",
    "summary",
    "keywords",
    "authors_or_org",
    "published_at",
    "updated_at",
    "categories",
    "popularity",
    "source_url",
    "source",
    "source_record_id",
    "fetched_at",
    "raw_payload_uri",
]


def serialize_jd(
    version: RawJobVersion,
    raw_job: RawJob,
    source: DataSource,
    field_style: Literal["en", "zh"] = "en",
) -> dict[str, Any]:
    values = {field: getattr(version, field) for field in JD_FIELDS_EN}
    values["source"] = values["source"] or source.source_name
    fields = JDBusinessFields.model_validate(values)
    serialized = serialize_business_fields(fields, field_style)
    missing = [field for field, value in fields.model_dump().items() if value is None]
    serialized["_meta"] = {
        "record_id": version.id,
        "raw_job_id": raw_job.id,
        "source_job_id": raw_job.source_job_id,
        "source_url": raw_job.source_url,
        "source_name": source.source_name,
        "salary_currency": version.salary_currency,
        "salary_interval": version.salary_interval,
        "matched_categories": version.matched_categories,
        "raw_payload_uri": version.raw_payload_uri,
        "version_number": version.version_number,
        "fetched_at": version.fetched_at.isoformat(),
        "identity_hash": raw_job.identity_hash,
        "content_hash": version.content_hash,
        "missing_fields": sorted(set(version.missing_fields + missing)),
        "fetch_warnings": sorted(set(version.fetch_warnings + version.field_mapping_warnings)),
    }
    return serialized


def serialize_signal(
    version: TrendSignalVersion, signal: TrendSignal, source: DataSource
) -> dict[str, Any]:
    return {
        "signal_id": version.id,
        "signal_type": version.signal_type,
        "title": version.title,
        "summary": version.summary,
        "keywords": version.keywords,
        "authors_or_org": version.authors_or_org,
        "published_at": version.published_at.isoformat() if version.published_at else None,
        "updated_at": version.updated_at.isoformat() if version.updated_at else None,
        "categories": version.categories,
        "popularity": version.popularity,
        "source_url": signal.source_url,
        "source": version.source_name or source.source_name,
        "source_record_id": signal.source_record_id,
        "fetched_at": version.fetched_at.isoformat(),
        "raw_payload_uri": version.raw_payload_uri,
    }


def csv_safe_record(record: dict[str, Any], fields: list[str]) -> dict[str, Any]:
    return {
        field: (
            json.dumps(record[field], ensure_ascii=False)
            if isinstance(record[field], (list, dict))
            else record[field]
        )
        for field in fields
    }
