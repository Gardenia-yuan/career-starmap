from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, HttpUrl, field_validator

from app.domain.jd_record import JDBusinessFields


class RawSection(BaseModel):
    section_id: str
    heading: str | None = None
    text: str
    html: str | None = None


class RawJDCandidate(BaseModel):
    schema_version: str = "2.0"
    source_name: str
    source_type: Literal["api", "html", "browser", "file"]
    source_job_id: str | None = None
    source_url: HttpUrl | None = None
    fetched_at: datetime
    fetch_batch_id: str
    adapter_version: str
    fetch_status: Literal["success", "partial", "failed"]
    title_raw: str | None = None
    company_raw: str | None = None
    location_raw: str | None = None
    salary_raw: str | None = None
    publish_time_raw: str | None = None
    full_text: str | None = None
    raw_payload_uri: str | None = None
    sections: list[RawSection] = Field(default_factory=list)
    structured_data: dict[str, Any] = Field(default_factory=dict)
    source_metadata: dict[str, Any] = Field(default_factory=dict)
    business_fields: JDBusinessFields = Field(default_factory=JDBusinessFields)
    salary_currency: str | None = None
    salary_interval: str | None = None
    matched_categories: list[str] = Field(default_factory=list)
    field_mapping_warnings: list[str] = Field(default_factory=list)
    identity_hash: str
    content_hash: str
    missing_fields: list[str] = Field(default_factory=list)
    fetch_warnings: list[str] = Field(default_factory=list)

    @field_validator("fetched_at")
    @classmethod
    def timezone_required(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("fetched_at must be timezone-aware")
        return value


class PersistedRawJD(BaseModel):
    raw_job_id: str
    version_id: str | None = None
    version_number: int | None = None
    previous_version_id: str | None = None
    operation: Literal["created", "updated", "duplicate"]
