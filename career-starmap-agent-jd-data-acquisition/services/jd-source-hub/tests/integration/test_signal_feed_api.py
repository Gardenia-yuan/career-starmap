from collections.abc import AsyncIterator
from datetime import UTC, datetime

import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from app.core.database import get_session
from app.domain.trend_signal import TrendSignalCandidate
from app.main import app
from app.models import Base, DataSource
from app.services.trend_versioning import TrendVersioningService


@pytest.fixture
async def signal_client(tmp_path) -> AsyncIterator[httpx.AsyncClient]:
    engine = create_async_engine(f"sqlite+aiosqlite:///{tmp_path / 'signals.db'}")
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    async with factory() as session:
        github = DataSource(
            source_name="github",
            display_name="GitHub",
            source_type="api",
            data_kind="trend_signal",
            adapter_name="github_search",
        )
        arxiv = DataSource(
            source_name="arxiv",
            display_name="arXiv",
            source_type="api",
            data_kind="trend_signal",
            adapter_name="arxiv",
        )
        session.add_all([github, arxiv])
        await session.flush()
        service = TrendVersioningService()
        base = {
            "authors_or_org": ["Example"],
            "published_at": datetime(2026, 1, 1, tzinfo=UTC),
            "updated_at": datetime(2026, 8, 1, tzinfo=UTC),
            "fetched_at": datetime.now(UTC),
        }
        await service.persist(
            session,
            github.id,
            TrendSignalCandidate.build(
                **base,
                signal_type="github_repository",
                title="example/ai-repo",
                summary="AI repository",
                keywords=["machine-learning"],
                categories=["人工智能"],
                popularity=100,
                source_url="https://github.com/example/ai-repo",
                source="github",
                source_record_id="1",
                raw_payload_uri="local://github/1",
            ),
        )
        await service.persist(
            session,
            arxiv.id,
            TrendSignalCandidate.build(
                **base,
                signal_type="paper",
                title="IoT Paper",
                summary="Paper summary",
                keywords=["iot"],
                categories=["物联网"],
                popularity=None,
                source_url="https://arxiv.org/abs/1",
                source="arxiv",
                source_record_id="1",
                raw_payload_uri="local://arxiv/1",
            ),
        )
        await session.commit()

    async def session_override():
        async with factory() as session:
            yield session

    app.dependency_overrides[get_session] = session_override
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client
    app.dependency_overrides.clear()
    await engine.dispose()


@pytest.mark.asyncio
async def test_signal_channels_are_separate(signal_client):
    github = await signal_client.get("/api/v1/signals/github")
    papers = await signal_client.get("/api/v1/signals/papers")
    assert github.status_code == 200 and github.json()["total"] == 1
    assert papers.status_code == 200 and papers.json()["total"] == 1
    assert github.json()["items"][0]["signal_type"] == "github_repository"
    assert papers.json()["items"][0]["signal_type"] == "paper"
    assert github.json()["items"][0]["raw_payload_uri"] == "local://github/1"


@pytest.mark.asyncio
async def test_signal_export(signal_client):
    response = await signal_client.get("/api/v1/signals/papers/export?format=jsonl")
    assert response.status_code == 200
    assert '"source": "arxiv"' in response.text
    csv_response = await signal_client.get("/api/v1/signals/github/export?format=csv")
    assert csv_response.status_code == 200
    assert csv_response.content.startswith(b"\xef\xbb\xbf")
