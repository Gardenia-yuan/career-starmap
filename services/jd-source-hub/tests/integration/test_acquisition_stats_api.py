from collections.abc import AsyncIterator
from datetime import UTC, date, datetime

import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.database import get_session
from app.main import app
from app.models import Base, CrawlBatch, DataSource, RawJob, RawJobVersion


@pytest.fixture
async def stats_client(tmp_path) -> AsyncIterator[tuple[httpx.AsyncClient, async_sessionmaker]]:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'stats.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    async def session_override():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_session] = session_override
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client, factory
    app.dependency_overrides.clear()
    await engine.dispose()


async def _add_job(
    session,
    source: DataSource,
    identity: str,
    *,
    company: str,
    published: date | None,
    status: str = "active",
    families: list[str] | None = None,
    language: str = "zh",
    versions: int = 1,
) -> RawJob:
    job = RawJob(
        source_id=source.id,
        source_job_id=identity,
        identity_hash=identity.ljust(64, "0")[:64],
        availability_status=status,
    )
    session.add(job)
    await session.flush()
    for number in range(1, versions + 1):
        version = RawJobVersion(
            raw_job_id=job.id,
            version_number=number,
            content_hash=f"{identity}-{number}".ljust(64, "0")[:64],
            company_name=company,
            job_title="AI Agent RAG 工程师",
            published_date=published,
            published_year=published.year if published else None,
            source=source.source_name,
            role_families=families or [],
            content_language=language,
            fetch_status="success",
            adapter_version="2.0",
            fetched_at=datetime(2026, 8, number, tzinfo=UTC),
        )
        session.add(version)
        await session.flush()
        job.latest_version_id = version.id
    return job


@pytest.mark.asyncio
async def test_acquisition_stats_separates_current_recent_from_history(stats_client) -> None:
    client, factory = stats_client
    async with factory() as session:
        lever = DataSource(
            source_name="lever_cn",
            display_name="Lever CN",
            source_type="api",
            data_kind="jd",
            adapter_name="lever",
            enabled=True,
            last_success_at=datetime(2026, 8, 5, tzinfo=UTC),
        )
        local = DataSource(
            source_name="local_upload",
            display_name="Local",
            source_type="file",
            data_kind="jd",
            adapter_name="file_import",
            enabled=True,
        )
        session.add_all([lever, local])
        await session.flush()
        await _add_job(
            session,
            lever,
            "online-active",
            company="A",
            published=date(2020, 1, 1),
            families=["ai_agent"],
            versions=2,
        )
        await _add_job(
            session,
            lever,
            "online-closed",
            company="B",
            published=date(2026, 8, 1),
            status="possibly_closed",
        )
        await _add_job(
            session,
            local,
            "import-recent",
            company="C",
            published=date(2026, 1, 1),
            families=["ai_agent", "rag"],
        )
        await _add_job(
            session,
            local,
            "import-old",
            company="D",
            published=date(2024, 1, 1),
        )
        await _add_job(
            session,
            local,
            "import-undated",
            company="E",
            published=None,
        )
        session.add(
            CrawlBatch(
                source_id=lever.id,
                status="success",
                created_count=2,
                updated_count=1,
                duplicate_count=3,
                failed_count=1,
                finished_at=datetime(2026, 8, 5, tzinfo=UTC),
            )
        )
        await session.commit()

    response = await client.get("/api/v1/stats/acquisition")

    assert response.status_code == 200
    payload = response.json()
    assert payload["totals"] == {
        "unique_jds": 5,
        "historical_versions": 6,
        "current_or_recent_jds": 2,
        "companies": 5,
        "enabled_sources": 2,
    }
    assert payload["by_role_family"]["ai_agent"] == 2
    assert payload["by_role_family"]["rag"] == 1
    assert payload["by_status"] == {"active": 4, "possibly_closed": 1}
    assert payload["targets"]["current_or_recent_gap"] == 2998
    assert payload["targets"]["historical_versions_gap"] == 9994
    assert payload["recent_batch"]["duplicate_count"] == 3
