from sqlalchemy import create_engine

from app.core.migrations import to_sync_database_url
from app.models import RawJob, RawJobVersion, UploadBatch


def test_postgresql_alembic_url_uses_an_installed_sync_driver() -> None:
    url = to_sync_database_url("postgresql+asyncpg://example:example@postgres:5432/jd_source_hub")

    assert url == "postgresql+psycopg://example:example@postgres:5432/jd_source_hub"

    engine = create_engine(url)
    try:
        assert engine.dialect.driver == "psycopg"
    finally:
        engine.dispose()


def test_scale_metadata_is_part_of_the_orm_contract() -> None:
    assert {
        "availability_status",
        "missing_run_count",
        "last_seen_batch_id",
    } <= set(RawJob.__table__.columns.keys())
    assert {"role_families", "content_language"} <= set(RawJobVersion.__table__.columns.keys())
    assert {
        "file_sha256",
        "dataset_metadata",
        "created_count",
        "updated_count",
        "duplicate_count",
        "processed_count",
        "file_size_bytes",
        "queue_task_id",
        "attempt_count",
        "error_summary",
    } <= set(UploadBatch.__table__.columns.keys())
