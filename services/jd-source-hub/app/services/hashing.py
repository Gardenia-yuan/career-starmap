import hashlib
import json
import re
import unicodedata
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from app.domain.raw_jd import RawJDCandidate

DEFAULT_TRACKING_PARAMS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "fbclid",
    "gclid",
}


def normalize_text(value: str | None) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", value or "").strip()).lower()


def canonicalize_url(url: str | None, tracking_params: set[str] | None = None) -> str:
    if not url:
        return ""
    parts = urlsplit(url)
    ignored = tracking_params or DEFAULT_TRACKING_PARAMS
    query = sorted(
        (key, value)
        for key, value in parse_qsl(parts.query, keep_blank_values=True)
        if key.lower() not in ignored
    )
    return urlunsplit(
        (parts.scheme.lower(), parts.netloc.lower(), parts.path, urlencode(query), "")
    )


def stable_json(value: Any) -> str:
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def identity_hash(
    source_name: str,
    source_job_id: str | None = None,
    source_url: str | None = None,
    company_raw: str | None = None,
    title_raw: str | None = None,
    location_raw: str | None = None,
) -> str:
    source = normalize_text(source_name)
    if source_job_id:
        identity = [source, "id", normalize_text(source_job_id)]
    elif source_url:
        identity = [source, "url", canonicalize_url(source_url)]
    else:
        identity = [
            source,
            "fields",
            normalize_text(company_raw),
            normalize_text(title_raw),
            normalize_text(location_raw),
        ]
    return digest(stable_json(identity))


def content_hash(candidate: RawJDCandidate | dict[str, Any]) -> str:
    values = (
        candidate.model_dump(mode="json") if isinstance(candidate, RawJDCandidate) else candidate
    )
    fields = {
        key: values.get(key)
        for key in (
            "title_raw",
            "company_raw",
            "location_raw",
            "salary_raw",
            "publish_time_raw",
            "full_text",
            "structured_data",
            "business_fields",
            "salary_currency",
            "salary_interval",
            "matched_categories",
        )
    }
    for key in fields:
        if isinstance(fields[key], str):
            fields[key] = normalize_text(fields[key])
    return digest(stable_json(fields))
