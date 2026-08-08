from datetime import UTC, date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

from app.services.hashing import digest, identity_hash, stable_json


def parse_signal_datetime(value: Any) -> datetime | None:
    if value in (None, ""):
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=value.tzinfo or UTC)
    if isinstance(value, date):
        return datetime(value.year, value.month, value.day, tzinfo=UTC)
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return parsed.replace(tzinfo=parsed.tzinfo or UTC)


class TrendSignalCandidate(BaseModel):
    schema_version: str = "1.0"
    signal_type: str
    title: str
    summary: str | None = None
    keywords: list[str] = Field(default_factory=list)
    authors_or_org: list[str] = Field(default_factory=list)
    published_at: datetime | None = None
    updated_at: datetime | None = None
    categories: list[str] = Field(default_factory=list)
    popularity: float | None = None
    source_url: str | None = None
    source: str
    source_record_id: str
    fetched_at: datetime
    raw_payload_uri: str
    identity_hash: str
    content_hash: str
    fetch_warnings: list[str] = Field(default_factory=list)

    @field_validator("fetched_at")
    @classmethod
    def timezone_required(cls, value: datetime) -> datetime:
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("fetched_at must be timezone-aware")
        return value

    @classmethod
    def build(cls, **values: Any) -> "TrendSignalCandidate":
        values["published_at"] = parse_signal_datetime(values.get("published_at"))
        values["updated_at"] = parse_signal_datetime(values.get("updated_at"))
        values["identity_hash"] = identity_hash(
            str(values["source"]),
            str(values["source_record_id"]),
            values.get("source_url"),
        )
        content_fields = {
            key: values.get(key)
            for key in (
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
            )
        }
        values["content_hash"] = digest(stable_json(content_fields))
        return cls.model_validate(values)


class PersistedTrendSignal(BaseModel):
    trend_signal_id: str
    version_id: str | None = None
    version_number: int | None = None
    previous_version_id: str | None = None
    operation: Literal["created", "updated", "duplicate"]
