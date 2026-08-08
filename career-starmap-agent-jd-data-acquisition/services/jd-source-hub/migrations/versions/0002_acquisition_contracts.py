"""Add acquisition contracts, uploads, signals, and stream routing.

Revision ID: 0002
Revises: 0001
"""

from collections.abc import Iterable

import sqlalchemy as sa
from alembic import op

from app.models import TrendSignal, TrendSignalVersion, UploadBatch
from app.models.tables import JSON_TYPE

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def _column_names(table: str) -> set[str]:
    return {column["name"] for column in sa.inspect(op.get_bind()).get_columns(table)}


def _add_missing_columns(table: str, columns: Iterable[sa.Column]) -> None:
    existing = _column_names(table)
    for column in columns:
        if column.name not in existing:
            op.add_column(table, column)


def upgrade() -> None:
    tables = set(sa.inspect(op.get_bind()).get_table_names())
    _add_missing_columns(
        "data_sources",
        [sa.Column("data_kind", sa.String(length=32), nullable=True, server_default="jd")],
    )
    _add_missing_columns(
        "outbox_events",
        [
            sa.Column(
                "stream_name",
                sa.String(length=128),
                nullable=True,
                server_default="jd.raw.events",
            )
        ],
    )
    _add_missing_columns(
        "raw_job_versions",
        [
            sa.Column("job_keyword", sa.Text(), nullable=True),
            sa.Column("company_name", sa.Text(), nullable=True),
            sa.Column("job_title", sa.Text(), nullable=True),
            sa.Column("work_city", sa.String(length=255), nullable=True),
            sa.Column("work_district", sa.String(length=255), nullable=True),
            sa.Column("salary_min_monthly", sa.Float(), nullable=True),
            sa.Column("salary_max_monthly", sa.Float(), nullable=True),
            sa.Column("job_description", sa.Text(), nullable=True),
            sa.Column("education_required", sa.Text(), nullable=True),
            sa.Column("experience_required", sa.Text(), nullable=True),
            sa.Column("headcount", sa.Integer(), nullable=True),
            sa.Column("recruitment_type", sa.String(length=255), nullable=True),
            sa.Column("primary_category", sa.String(length=64), nullable=True),
            sa.Column("company_location", sa.Text(), nullable=True),
            sa.Column("work_location", sa.Text(), nullable=True),
            sa.Column("published_date", sa.Date(), nullable=True),
            sa.Column("closing_date", sa.Date(), nullable=True),
            sa.Column("published_year", sa.Integer(), nullable=True),
            sa.Column("closing_year", sa.Integer(), nullable=True),
            sa.Column("source", sa.String(length=128), nullable=True),
            sa.Column("salary_currency", sa.String(length=16), nullable=True),
            sa.Column("salary_interval", sa.String(length=32), nullable=True),
            sa.Column("matched_categories", JSON_TYPE, nullable=True),
            sa.Column("field_mapping_warnings", JSON_TYPE, nullable=True),
        ],
    )
    for table in (TrendSignal.__table__, TrendSignalVersion.__table__, UploadBatch.__table__):
        if table.name not in tables:
            table.create(bind=op.get_bind(), checkfirst=True)

    inspector = sa.inspect(op.get_bind())
    index_specs = (
        ("data_sources", "ix_data_sources_data_kind", ["data_kind"]),
        ("outbox_events", "ix_outbox_events_stream_name", ["stream_name"]),
        ("raw_job_versions", "ix_raw_job_versions_work_city", ["work_city"]),
        (
            "raw_job_versions",
            "ix_raw_job_versions_primary_category",
            ["primary_category"],
        ),
        ("raw_job_versions", "ix_raw_job_versions_published_year", ["published_year"]),
        ("raw_job_versions", "ix_raw_job_versions_source", ["source"]),
    )
    for table_name, index_name, columns in index_specs:
        existing_indexes = {item["name"] for item in inspector.get_indexes(table_name)}
        if index_name not in existing_indexes:
            op.create_index(index_name, table_name, columns, unique=False)


def downgrade() -> None:
    for table in ("upload_batches", "trend_signal_versions", "trend_signals"):
        if table in set(sa.inspect(op.get_bind()).get_table_names()):
            op.drop_table(table)

    raw_columns = [
        "field_mapping_warnings",
        "matched_categories",
        "salary_interval",
        "salary_currency",
        "source",
        "closing_year",
        "published_year",
        "closing_date",
        "published_date",
        "work_location",
        "company_location",
        "primary_category",
        "recruitment_type",
        "headcount",
        "experience_required",
        "education_required",
        "job_description",
        "salary_max_monthly",
        "salary_min_monthly",
        "work_district",
        "work_city",
        "job_title",
        "company_name",
        "job_keyword",
    ]
    existing = _column_names("raw_job_versions")
    for column in raw_columns:
        if column in existing:
            op.drop_column("raw_job_versions", column)
    if "stream_name" in _column_names("outbox_events"):
        op.drop_column("outbox_events", "stream_name")
    if "data_kind" in _column_names("data_sources"):
        op.drop_column("data_sources", "data_kind")
