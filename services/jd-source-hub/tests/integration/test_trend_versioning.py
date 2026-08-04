from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select

from app.domain.trend_signal import TrendSignalCandidate
from app.models import DataSource, OutboxEvent, TrendSignal, TrendSignalVersion
from app.services.trend_versioning import TrendVersioningService


def candidate(popularity: float = 10) -> TrendSignalCandidate:
    return TrendSignalCandidate.build(
        signal_type="github_repository",
        title="example/repo",
        summary="Machine learning repository",
        keywords=["machine-learning"],
        authors_or_org=["example"],
        published_at=datetime(2025, 1, 1, tzinfo=UTC),
        updated_at=datetime(2026, 8, 1, tzinfo=UTC),
        categories=["人工智能"],
        popularity=popularity,
        source_url="https://github.com/example/repo",
        source="github",
        source_record_id="42",
        fetched_at=datetime.now(UTC),
        raw_payload_uri="local://github/42",
    )


@pytest.mark.asyncio
async def test_trend_created_duplicate_updated_and_event(session):
    source = DataSource(
        source_name="github",
        display_name="GitHub",
        source_type="api",
        data_kind="trend_signal",
        adapter_name="github_search",
    )
    session.add(source)
    await session.flush()
    service = TrendVersioningService()

    created = await service.persist(session, source.id, candidate())
    duplicate = await service.persist(session, source.id, candidate())
    updated = await service.persist(session, source.id, candidate(11))
    await session.commit()

    assert created.operation == "created"
    assert duplicate.operation == "duplicate"
    assert updated.operation == "updated"
    assert updated.version_number == 2
    assert await session.scalar(select(func.count()).select_from(TrendSignal)) == 1
    assert await session.scalar(select(func.count()).select_from(TrendSignalVersion)) == 2
    events = list(
        (
            await session.scalars(
                select(OutboxEvent).where(OutboxEvent.event_type == "trend_signal.collected")
            )
        ).all()
    )
    assert len(events) == 2
    assert all(event.stream_name == "trend_signal.collected.events" for event in events)
    assert events[0].payload["schema_version"] == "1.0"
