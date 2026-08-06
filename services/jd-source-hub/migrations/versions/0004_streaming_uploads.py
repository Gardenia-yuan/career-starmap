"""Add resumable streaming upload state.

Revision ID: 0004
Revises: 0003
"""

from collections.abc import Iterable

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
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
    _add_missing_columns(
        "upload_batches",
        [
            sa.Column("processed_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("file_size_bytes", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("queue_task_id", sa.String(length=64), nullable=True),
            sa.Column("attempt_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("error_summary", sa.Text(), nullable=True),
        ],
    )
    indexes = {item["name"] for item in sa.inspect(op.get_bind()).get_indexes("upload_batches")}
    if "ix_upload_batches_queue_task_id" not in indexes:
        op.create_index(
            "ix_upload_batches_queue_task_id", "upload_batches", ["queue_task_id"], unique=False
        )


def downgrade() -> None:
    indexes = {item["name"] for item in sa.inspect(op.get_bind()).get_indexes("upload_batches")}
    if "ix_upload_batches_queue_task_id" in indexes:
        op.drop_index("ix_upload_batches_queue_task_id", table_name="upload_batches")
    existing = _column_names("upload_batches")
    for name in (
        "error_summary",
        "attempt_count",
        "queue_task_id",
        "file_size_bytes",
        "processed_count",
    ):
        if name in existing:
            op.drop_column("upload_batches", name)
