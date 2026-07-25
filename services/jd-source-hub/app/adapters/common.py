import re
from datetime import UTC, datetime
from typing import Any

from app.domain.raw_jd import RawJDCandidate
from app.services.hashing import content_hash, identity_hash


def text_from_html(value: str | None) -> str | None:
    if not value:
        return None
    from bs4 import BeautifulSoup

    text = BeautifulSoup(value, "html.parser").get_text(" ", strip=True)
    return re.sub(r"\s+", " ", text) or None


def make_candidate(
    *,
    source_name: str,
    source_type: str,
    batch_id: str,
    adapter_version: str,
    source_job_id: str | None,
    source_url: str | None,
    raw_payload_uri: str,
    title: str | None = None,
    company: str | None = None,
    location: str | None = None,
    salary: str | None = None,
    publish_time: str | None = None,
    full_text: str | None = None,
    structured_data: dict[str, Any] | None = None,
    metadata: dict[str, Any] | None = None,
) -> RawJDCandidate:
    base: dict[str, Any] = dict(
        source_name=source_name,
        source_type=source_type,
        source_job_id=source_job_id,
        source_url=source_url,
        fetched_at=datetime.now(UTC),
        fetch_batch_id=batch_id,
        adapter_version=adapter_version,
        fetch_status="success",
        title_raw=title,
        company_raw=company,
        location_raw=location,
        salary_raw=salary,
        publish_time_raw=publish_time,
        full_text=full_text,
        raw_payload_uri=raw_payload_uri,
        structured_data=structured_data or {},
        source_metadata=metadata or {},
    )
    base["identity_hash"] = identity_hash(
        source_name, source_job_id, source_url, company, title, location
    )
    base["content_hash"] = content_hash(base)
    return RawJDCandidate.model_validate(base)
