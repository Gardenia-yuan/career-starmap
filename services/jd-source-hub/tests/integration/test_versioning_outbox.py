import pytest
from sqlalchemy import func, select

from app.adapters.common import make_candidate
from app.api.v1.raw_jobs import normalization_record, reprocess
from app.models import DataSource, OutboxEvent, RawJob, RawJobVersion
from app.services.versioning import VersioningService


def candidate(
    text="Original description",
    *,
    title="Engineer",
    batch_id="batch-a",
):
    return make_candidate(
        source_name="demo",
        source_type="html",
        batch_id=batch_id,
        adapter_version="1",
        source_job_id="1",
        source_url="https://example.test/1",
        raw_payload_uri="local://payload",
        title=title,
        company="ACME",
        location="Remote",
        full_text=text,
    )


@pytest.mark.asyncio
async def test_created_duplicate_updated_history_and_outbox(session):
    source = DataSource(
        source_name="demo", display_name="Demo", source_type="html", adapter_name="generic"
    )
    session.add(source)
    await session.flush()
    service = VersioningService()
    created = await service.persist(session, source.id, candidate())
    await session.commit()
    assert created.operation == "created" and created.version_number == 1
    duplicate = await service.persist(session, source.id, candidate())
    await session.commit()
    assert duplicate.operation == "duplicate"
    updated = await service.persist(session, source.id, candidate("Changed description"))
    await session.commit()
    assert updated.operation == "updated" and updated.previous_version_id == created.version_id
    assert await session.scalar(select(func.count()).select_from(RawJob)) == 1
    assert await session.scalar(select(func.count()).select_from(RawJobVersion)) == 2
    assert await session.scalar(select(func.count()).select_from(OutboxEvent)) == 4
    history = list(
        (await session.scalars(select(RawJobVersion).order_by(RawJobVersion.version_number))).all()
    )
    assert [item.full_text for item in history] == ["Original description", "Changed description"]
    assert [item.schema_version for item in history] == ["2.0", "2.0"]
    collected = list(
        (
            await session.scalars(
                select(OutboxEvent).where(OutboxEvent.event_type == "jd.collected")
            )
        ).all()
    )
    assert len(collected) == 2
    assert all(item.stream_name == "jd.collected.events" for item in collected)


@pytest.mark.asyncio
async def test_persist_records_job_family_language_and_presence(session):
    source = DataSource(
        source_name="scale", display_name="Scale", source_type="api", adapter_name="lever"
    )
    session.add(source)
    await session.flush()

    created = await VersioningService().persist(
        session,
        source.id,
        candidate("负责智能体和向量检索", title="AI Agent RAG 工程师", batch_id="batch-1"),
    )
    await session.commit()
    raw_job = await session.get(RawJob, created.raw_job_id)
    version = await session.get(RawJobVersion, created.version_id)
    assert raw_job is not None
    assert raw_job.availability_status == "active"
    assert raw_job.missing_run_count == 0
    assert raw_job.last_seen_batch_id == "batch-1"
    assert version is not None
    assert version.role_families == ["ai_agent", "rag"]
    assert version.content_language == "mixed"

    raw_job.availability_status = "possibly_closed"
    raw_job.missing_run_count = 3
    await session.commit()
    duplicate = await VersioningService().persist(
        session,
        source.id,
        candidate("负责智能体和向量检索", title="AI Agent RAG 工程师", batch_id="batch-2"),
    )
    await session.commit()
    await session.refresh(raw_job)
    assert duplicate.operation == "duplicate"
    assert raw_job.availability_status == "active"
    assert raw_job.missing_run_count == 0
    assert raw_job.last_seen_batch_id == "batch-2"


@pytest.mark.asyncio
async def test_version_transaction_rollback_rolls_back_outbox(session):
    source = DataSource(
        source_name="rollback", display_name="Rollback", source_type="html", adapter_name="generic"
    )
    session.add(source)
    await session.commit()
    await VersioningService().persist(session, source.id, candidate())
    await session.rollback()
    assert await session.scalar(select(func.count()).select_from(RawJobVersion)) == 0
    assert await session.scalar(select(func.count()).select_from(OutboxEvent)) == 0


@pytest.mark.asyncio
async def test_normalization_record_and_reprocess_event_are_real(session):
    source = DataSource(
        source_name="normalization",
        display_name="Normalization",
        source_type="html",
        adapter_name="generic",
    )
    session.add(source)
    await session.flush()
    created = await VersioningService().persist(session, source.id, candidate())
    await session.commit()

    value = await normalization_record(str(created.version_id), session)
    assert value["candidate"]["identity_hash"]
    assert value["candidate"]["full_text"] == "Original description"
    assert value["persisted"]["raw_job_id"] == created.raw_job_id

    queued = await reprocess(str(created.version_id), session)
    assert queued["status"] == "queued" and queued["outbox_event_id"]
    events = list((await session.scalars(select(OutboxEvent))).all())
    assert len(events) == 3
    assert events[-1].payload["force"] is True


class FakeRedis:
    def __init__(self):
        self.messages = []

    async def xadd(self, stream, fields):
        self.messages.append((stream, fields))
        return "1-0"


@pytest.mark.asyncio
async def test_redis_stream_publisher(session):
    from app.services.outbox import RedisStreamPublisher

    event = OutboxEvent(
        event_type="raw_job.created",
        aggregate_type="raw_job",
        aggregate_id="j",
        payload={"raw_job_id": "j"},
    )
    session.add(event)
    await session.commit()
    redis = FakeRedis()
    assert await RedisStreamPublisher(redis).publish_pending(session) == 1
    await session.commit()
    assert event.status == "published"
    assert redis.messages[0][0] == "jd.raw.events"
    assert redis.messages[0][1]["outbox_event_id"] == event.id
