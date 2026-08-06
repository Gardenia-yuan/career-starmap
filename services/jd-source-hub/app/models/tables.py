from datetime import UTC, date, datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import (
    JSON,
    Boolean,
    Date,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def utcnow() -> datetime:
    return datetime.now(UTC)


def new_id(prefix: str) -> str:
    return f"{prefix}_{uuid4().hex}"


JSON_TYPE = JSON().with_variant(JSONB, "postgresql")


class Base(DeclarativeBase):
    pass


class TimestampMixin:
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, onupdate=utcnow
    )


class AgentRun(Base):
    __tablename__ = "agent_runs"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("run"))
    task_id: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    agent_name: Mapped[str] = mapped_column(String(64))
    action: Mapped[str] = mapped_column(String(64))
    status: Mapped[str] = mapped_column(String(32), default="queued")
    parameters: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE, default=dict)
    result: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE, default=dict)
    error_summary: Mapped[str | None] = mapped_column(Text)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class DataSource(Base, TimestampMixin):
    __tablename__ = "data_sources"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("src"))
    source_name: Mapped[str] = mapped_column(String(128), unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String(255))
    source_type: Mapped[str] = mapped_column(String(32))
    data_kind: Mapped[str] = mapped_column(String(32), default="jd", index=True)
    base_url: Mapped[str | None] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, default=False)
    adapter_name: Mapped[str] = mapped_column(String(128))
    adapter_version: Mapped[str] = mapped_column(String(32), default="1.0")
    crawl_interval_seconds: Mapped[int] = mapped_column(Integer, default=21600)
    rate_limit_per_minute: Mapped[int] = mapped_column(Integer, default=20)
    max_concurrency: Mapped[int] = mapped_column(Integer, default=2)
    config: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE, default=dict)
    auth_mode: Mapped[str] = mapped_column(String(32), default="none")
    robots_policy: Mapped[str] = mapped_column(String(32), default="respect")
    last_success_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_failure_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    consecutive_failure_count: Mapped[int] = mapped_column(Integer, default=0)
    health_status: Mapped[str] = mapped_column(String(32), default="unknown")


class SourceCheckpoint(Base, TimestampMixin):
    __tablename__ = "source_checkpoints"
    __table_args__ = (UniqueConstraint("source_id", "checkpoint_key"),)
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("cp"))
    source_id: Mapped[str] = mapped_column(ForeignKey("data_sources.id", ondelete="CASCADE"))
    checkpoint_key: Mapped[str] = mapped_column(String(128))
    checkpoint_value: Mapped[str | None] = mapped_column(Text)
    cursor_data: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE, default=dict)
    etag: Mapped[str | None] = mapped_column(Text)
    last_modified: Mapped[str | None] = mapped_column(Text)
    last_source_job_id: Mapped[str | None] = mapped_column(String(255))
    last_publish_time_raw: Mapped[str | None] = mapped_column(String(255))


class CrawlBatch(Base):
    __tablename__ = "crawl_batches"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("batch"))
    source_id: Mapped[str] = mapped_column(ForeignKey("data_sources.id"), index=True)
    agent_run_id: Mapped[str | None] = mapped_column(ForeignKey("agent_runs.id"))
    status: Mapped[str] = mapped_column(String(32), default="queued", index=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    discovered_count: Mapped[int] = mapped_column(Integer, default=0)
    success_count: Mapped[int] = mapped_column(Integer, default=0)
    partial_count: Mapped[int] = mapped_column(Integer, default=0)
    failed_count: Mapped[int] = mapped_column(Integer, default=0)
    duplicate_count: Mapped[int] = mapped_column(Integer, default=0)
    created_count: Mapped[int] = mapped_column(Integer, default=0)
    updated_count: Mapped[int] = mapped_column(Integer, default=0)
    blocked_count: Mapped[int] = mapped_column(Integer, default=0)
    error_summary: Mapped[str | None] = mapped_column(Text)
    discovery_complete: Mapped[bool] = mapped_column(Boolean, default=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    tasks: Mapped[list["CrawlTask"]] = relationship(back_populates="batch")


class CrawlTask(Base):
    __tablename__ = "crawl_tasks"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("task"))
    batch_id: Mapped[str] = mapped_column(
        ForeignKey("crawl_batches.id", ondelete="CASCADE"), index=True
    )
    source_id: Mapped[str] = mapped_column(ForeignKey("data_sources.id"), index=True)
    target: Mapped[str] = mapped_column(Text)
    task_type: Mapped[str] = mapped_column(String(32), default="fetch")
    status: Mapped[str] = mapped_column(String(32), default="queued", index=True)
    idempotency_key: Mapped[str] = mapped_column(String(128), unique=True)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    max_retries: Mapped[int] = mapped_column(Integer, default=3)
    scheduled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    error_code: Mapped[str | None] = mapped_column(String(64))
    error_message: Mapped[str | None] = mapped_column(Text)
    task_metadata: Mapped[dict[str, Any]] = mapped_column("metadata", JSON_TYPE, default=dict)
    batch: Mapped[CrawlBatch] = relationship(back_populates="tasks")


class RawJob(Base, TimestampMixin):
    __tablename__ = "raw_jobs"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("job"))
    source_id: Mapped[str] = mapped_column(ForeignKey("data_sources.id"), index=True)
    source_job_id: Mapped[str | None] = mapped_column(String(255))
    source_url: Mapped[str | None] = mapped_column(Text)
    identity_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    latest_version_id: Mapped[str | None] = mapped_column(String(64))
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    availability_status: Mapped[str] = mapped_column(String(32), default="active", index=True)
    missing_run_count: Mapped[int] = mapped_column(Integer, default=0)
    last_seen_batch_id: Mapped[str | None] = mapped_column(String(64), index=True)
    versions: Mapped[list["RawJobVersion"]] = relationship(
        back_populates="raw_job",
        foreign_keys="RawJobVersion.raw_job_id",
        order_by="RawJobVersion.version_number",
    )


class RawJobVersion(Base):
    __tablename__ = "raw_job_versions"
    __table_args__ = (
        UniqueConstraint("raw_job_id", "version_number"),
        UniqueConstraint("raw_job_id", "content_hash"),
    )
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("version"))
    raw_job_id: Mapped[str] = mapped_column(
        ForeignKey("raw_jobs.id", ondelete="CASCADE"), index=True
    )
    version_number: Mapped[int] = mapped_column(Integer)
    schema_version: Mapped[str] = mapped_column(String(16), default="1.0")
    content_hash: Mapped[str] = mapped_column(String(64))
    title_raw: Mapped[str | None] = mapped_column(Text)
    company_raw: Mapped[str | None] = mapped_column(Text)
    location_raw: Mapped[str | None] = mapped_column(Text)
    salary_raw: Mapped[str | None] = mapped_column(Text)
    publish_time_raw: Mapped[str | None] = mapped_column(Text)
    full_text: Mapped[str | None] = mapped_column(Text)
    job_keyword: Mapped[str | None] = mapped_column(Text)
    company_name: Mapped[str | None] = mapped_column(Text)
    job_title: Mapped[str | None] = mapped_column(Text)
    work_city: Mapped[str | None] = mapped_column(String(255), index=True)
    work_district: Mapped[str | None] = mapped_column(String(255))
    salary_min_monthly: Mapped[float | None] = mapped_column(Float)
    salary_max_monthly: Mapped[float | None] = mapped_column(Float)
    job_description: Mapped[str | None] = mapped_column(Text)
    education_required: Mapped[str | None] = mapped_column(Text)
    experience_required: Mapped[str | None] = mapped_column(Text)
    headcount: Mapped[int | None] = mapped_column(Integer)
    recruitment_type: Mapped[str | None] = mapped_column(String(255))
    primary_category: Mapped[str | None] = mapped_column(String(64), index=True)
    company_location: Mapped[str | None] = mapped_column(Text)
    work_location: Mapped[str | None] = mapped_column(Text)
    published_date: Mapped[date | None] = mapped_column(Date)
    closing_date: Mapped[date | None] = mapped_column(Date)
    published_year: Mapped[int | None] = mapped_column(Integer, index=True)
    closing_year: Mapped[int | None] = mapped_column(Integer)
    source: Mapped[str | None] = mapped_column(String(128), index=True)
    salary_currency: Mapped[str | None] = mapped_column(String(16))
    salary_interval: Mapped[str | None] = mapped_column(String(32))
    matched_categories: Mapped[list[str]] = mapped_column(JSON_TYPE, default=list)
    role_families: Mapped[list[str]] = mapped_column(JSON_TYPE, default=list)
    content_language: Mapped[str | None] = mapped_column(String(32), index=True)
    field_mapping_warnings: Mapped[list[str]] = mapped_column(JSON_TYPE, default=list)
    raw_payload_uri: Mapped[str | None] = mapped_column(Text)
    sections: Mapped[list[dict[str, Any]]] = mapped_column(JSON_TYPE, default=list)
    structured_data: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE, default=dict)
    source_metadata: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE, default=dict)
    fetch_status: Mapped[str] = mapped_column(String(32))
    missing_fields: Mapped[list[str]] = mapped_column(JSON_TYPE, default=list)
    fetch_warnings: Mapped[list[str]] = mapped_column(JSON_TYPE, default=list)
    adapter_version: Mapped[str] = mapped_column(String(32))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    raw_job: Mapped[RawJob] = relationship(back_populates="versions", foreign_keys=[raw_job_id])


class OutboxEvent(Base):
    __tablename__ = "outbox_events"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("outbox"))
    event_id: Mapped[str] = mapped_column(String(64), unique=True, default=lambda: new_id("evt"))
    event_type: Mapped[str] = mapped_column(String(64), index=True)
    aggregate_type: Mapped[str] = mapped_column(String(64))
    aggregate_id: Mapped[str] = mapped_column(String(64), index=True)
    stream_name: Mapped[str] = mapped_column(String(128), default="jd.raw.events", index=True)
    payload: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE)
    status: Mapped[str] = mapped_column(String(32), default="pending", index=True)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    next_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_error: Mapped[str | None] = mapped_column(Text)


class TrendSignal(Base, TimestampMixin):
    __tablename__ = "trend_signals"
    __table_args__ = (UniqueConstraint("source_id", "source_record_id"),)
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("signal"))
    source_id: Mapped[str] = mapped_column(ForeignKey("data_sources.id"), index=True)
    source_record_id: Mapped[str] = mapped_column(String(512))
    source_url: Mapped[str | None] = mapped_column(Text)
    identity_hash: Mapped[str] = mapped_column(String(64), unique=True, index=True)
    latest_version_id: Mapped[str | None] = mapped_column(String(64))
    first_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    versions: Mapped[list["TrendSignalVersion"]] = relationship(
        back_populates="trend_signal",
        foreign_keys="TrendSignalVersion.trend_signal_id",
        order_by="TrendSignalVersion.version_number",
    )


class TrendSignalVersion(Base):
    __tablename__ = "trend_signal_versions"
    __table_args__ = (
        UniqueConstraint("trend_signal_id", "version_number"),
        UniqueConstraint("trend_signal_id", "content_hash"),
    )
    id: Mapped[str] = mapped_column(
        String(64), primary_key=True, default=lambda: new_id("signal_version")
    )
    trend_signal_id: Mapped[str] = mapped_column(
        ForeignKey("trend_signals.id", ondelete="CASCADE"), index=True
    )
    version_number: Mapped[int] = mapped_column(Integer)
    schema_version: Mapped[str] = mapped_column(String(16), default="1.0")
    content_hash: Mapped[str] = mapped_column(String(64))
    signal_type: Mapped[str] = mapped_column(String(64), index=True)
    title: Mapped[str] = mapped_column(Text)
    summary: Mapped[str | None] = mapped_column(Text)
    keywords: Mapped[list[str]] = mapped_column(JSON_TYPE, default=list)
    authors_or_org: Mapped[list[str]] = mapped_column(JSON_TYPE, default=list)
    published_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True)
    updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    categories: Mapped[list[str]] = mapped_column(JSON_TYPE, default=list)
    popularity: Mapped[float | None] = mapped_column(Float)
    source_name: Mapped[str | None] = mapped_column(String(128), index=True)
    raw_payload_uri: Mapped[str | None] = mapped_column(Text)
    fetch_warnings: Mapped[list[str]] = mapped_column(JSON_TYPE, default=list)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)
    trend_signal: Mapped[TrendSignal] = relationship(
        back_populates="versions", foreign_keys=[trend_signal_id]
    )


class UploadBatch(Base):
    __tablename__ = "upload_batches"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("upload"))
    source_id: Mapped[str] = mapped_column(ForeignKey("data_sources.id"), index=True)
    filename: Mapped[str] = mapped_column(String(512))
    raw_payload_uri: Mapped[str] = mapped_column(Text)
    file_sha256: Mapped[str] = mapped_column(String(64), default="", index=True)
    dataset_metadata: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE, default=dict)
    status: Mapped[str] = mapped_column(String(32), default="queued", index=True)
    total_count: Mapped[int] = mapped_column(Integer, default=0)
    accepted_count: Mapped[int] = mapped_column(Integer, default=0)
    rejected_count: Mapped[int] = mapped_column(Integer, default=0)
    created_count: Mapped[int] = mapped_column(Integer, default=0)
    updated_count: Mapped[int] = mapped_column(Integer, default=0)
    duplicate_count: Mapped[int] = mapped_column(Integer, default=0)
    processed_count: Mapped[int] = mapped_column(Integer, default=0)
    file_size_bytes: Mapped[int] = mapped_column(Integer, default=0)
    queue_task_id: Mapped[str | None] = mapped_column(String(64), index=True)
    attempt_count: Mapped[int] = mapped_column(Integer, default=0)
    error_summary: Mapped[str | None] = mapped_column(Text)
    errors: Mapped[list[dict[str, Any]]] = mapped_column(JSON_TYPE, default=list)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


class DeadLetter(Base, TimestampMixin):
    __tablename__ = "dead_letters"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("dlq"))
    task_id: Mapped[str | None] = mapped_column(String(64), index=True)
    batch_id: Mapped[str | None] = mapped_column(String(64), index=True)
    source_id: Mapped[str | None] = mapped_column(String(64), index=True)
    target: Mapped[str | None] = mapped_column(Text)
    operation: Mapped[str] = mapped_column(String(64))
    error_code: Mapped[str] = mapped_column(String(64))
    error_message: Mapped[str] = mapped_column(Text)
    safe_context: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE, default=dict)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    max_retries: Mapped[int] = mapped_column(Integer, default=3)
    next_retry_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    status: Mapped[str] = mapped_column(String(32), default="pending")


class ParserDiagnostic(Base):
    __tablename__ = "parser_diagnostics"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=lambda: new_id("diag"))
    source_id: Mapped[str | None] = mapped_column(String(64), index=True)
    batch_id: Mapped[str | None] = mapped_column(String(64), index=True)
    target: Mapped[str] = mapped_column(Text)
    adapter_name: Mapped[str] = mapped_column(String(128))
    adapter_version: Mapped[str] = mapped_column(String(32))
    diagnostic_type: Mapped[str] = mapped_column(String(64))
    safe_details: Mapped[dict[str, Any]] = mapped_column(JSON_TYPE, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=utcnow)


Index("ix_batches_source_status", CrawlBatch.source_id, CrawlBatch.status)
