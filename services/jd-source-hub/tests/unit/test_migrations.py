from sqlalchemy import create_engine

from app.core.migrations import to_sync_database_url


def test_postgresql_alembic_url_uses_an_installed_sync_driver() -> None:
    url = to_sync_database_url(
        "postgresql+asyncpg://example:example@postgres:5432/jd_source_hub"
    )

    assert url == "postgresql+psycopg://example:example@postgres:5432/jd_source_hub"

    engine = create_engine(url)
    try:
        assert engine.dialect.driver == "psycopg"
    finally:
        engine.dispose()
