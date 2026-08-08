"""Add scale, presence, family, language, and upload provenance fields.

Revision ID: 0003
Revises: 0002
"""

from collections.abc import Iterable

import sqlalchemy as sa
from alembic import op

from app.models.tables import JSON_TYPE

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def _column_names(table: str) -> set[str]:
    return {column["name"] for column in sa.inspect(op.get_bind()).get_columns(table)}


def _add_missing_columns(table: str, columns: Iterable[sa.Column]) -> None:
    existing = _column_names(table)
    for column in columns:
        if column.name not in existing:
            op.add_column(table, column)


def _create_missing_index(table: str, name: str, columns: list[str]) -> None:
    existing = {item["name"] for item in sa.inspect(op.get_bind()).get_indexes(table)}
    if name not in existing:
        op.create_index(name, table, columns, unique=False)


def upgrade() -> None:
    _add_missing_columns(
        "crawl_batches",
        [sa.Column("discovery_complete", sa.Boolean(), nullable=False, server_default=sa.false())],
    )
    _add_missing_columns(
        "raw_jobs",
        [
            sa.Column(
                "availability_status", sa.String(length=32), nullable=False, server_default="active"
            ),
            sa.Column("missing_run_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("last_seen_batch_id", sa.String(length=64), nullable=True),
        ],
    )
    _add_missing_columns(
        "raw_job_versions",
        [
            sa.Column("role_families", JSON_TYPE, nullable=False, server_default="[]"),
            sa.Column("content_language", sa.String(length=32), nullable=True),
        ],
    )
    _add_missing_columns(
        "upload_batches",
        [
            sa.Column("file_sha256", sa.String(length=64), nullable=False, server_default=""),
            sa.Column("dataset_metadata", JSON_TYPE, nullable=False, server_default="{}"),
            sa.Column("created_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("updated_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("duplicate_count", sa.Integer(), nullable=False, server_default="0"),
        ],
    )
    _create_missing_index(
        "raw_jobs", "ix_raw_jobs_availability_status", ["availability_status"]
    )
    _create_missing_index("raw_jobs", "ix_raw_jobs_last_seen_batch_id", ["last_seen_batch_id"])
    _create_missing_index(
        "raw_job_versions", "ix_raw_job_versions_content_language", ["content_language"]
    )
    _create_missing_index("upload_batches", "ix_upload_batches_file_sha256", ["file_sha256"])


def downgrade() -> None:
    index_specs = (
        ("upload_batches", "ix_upload_batches_file_sha256"),
        ("raw_job_versions", "ix_raw_job_versions_content_language"),
        ("raw_jobs", "ix_raw_jobs_last_seen_batch_id"),
        ("raw_jobs", "ix_raw_jobs_availability_status"),
    )
    inspector = sa.inspect(op.get_bind())
    for table, name in index_specs:
        if name in {item["name"] for item in inspector.get_indexes(table)}:
            op.drop_index(name, table_name=table)
    columns = {
        "crawl_batches": ["discovery_complete"],
        "upload_batches": [
            "duplicate_count",
            "updated_count",
            "created_count",
            "dataset_metadata",
            "file_sha256",
        ],
        "raw_job_versions": ["content_language", "role_families"],
        "raw_jobs": ["last_seen_batch_id", "missing_run_count", "availability_status"],
    }
    for table, names in columns.items():
        existing = _column_names(table)
        for name in names:
            if name in existing:
                op.drop_column(table, name)
