import pytest

from app.domain.errors import SourceAlreadyRunningError
from app.models import CrawlBatch, CrawlTask, DataSource
from app.services.batch_finalizer import BatchFinalizer
from app.services.checkpoints import CheckpointValue, SourceCheckpointService
from app.services.source_lock import InMemorySourceLock


@pytest.mark.asyncio
async def test_checkpoint_etag_cursor(session):
    source = DataSource(
        source_name="cp", display_name="CP", source_type="api", adapter_name="greenhouse"
    )
    session.add(source)
    await session.flush()
    service = SourceCheckpointService()
    await service.save(
        session, source.id, "listing", CheckpointValue(cursor_data={"page": 2}, etag="abc")
    )
    await session.commit()
    row = await service.get(session, source.id, "listing")
    assert row and row.etag == "abc" and row.cursor_data == {"page": 2}


@pytest.mark.asyncio
async def test_source_lock_rejects_concurrent_and_releases_exception():
    lock = InMemorySourceLock()
    async with lock.acquire("x"):
        with pytest.raises(SourceAlreadyRunningError):
            async with lock.acquire("x"):
                pass
    with pytest.raises(RuntimeError):
        async with lock.acquire("x"):
            raise RuntimeError("boom")
    async with lock.acquire("x"):
        pass


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "states,expected",
    [
        (["success", "created"], "success"),
        (["created", "failed"], "partial_success"),
        (["failed", "blocked"], "failed"),
    ],
)
async def test_batch_finalization(session, states, expected):
    source = DataSource(
        source_name=f"batch_{expected}",
        display_name="Batch",
        source_type="html",
        adapter_name="generic",
    )
    session.add(source)
    await session.flush()
    batch = CrawlBatch(source_id=source.id, status="running")
    session.add(batch)
    await session.flush()
    for index, state in enumerate(states):
        session.add(
            CrawlTask(
                batch_id=batch.id,
                source_id=source.id,
                target=str(index),
                idempotency_key=f"{batch.id}-{index}",
                status=state,
            )
        )
    await session.flush()
    result = await BatchFinalizer().finalize(session, batch.id)
    assert result.status == expected
    again = await BatchFinalizer().finalize(session, batch.id)
    assert again.status == expected


@pytest.mark.asyncio
async def test_batch_not_finalized_while_queued(session):
    source = DataSource(
        source_name="pending", display_name="P", source_type="html", adapter_name="generic"
    )
    session.add(source)
    await session.flush()
    batch = CrawlBatch(source_id=source.id, status="running")
    session.add(batch)
    await session.flush()
    session.add(
        CrawlTask(
            batch_id=batch.id,
            source_id=source.id,
            target="x",
            idempotency_key="pending-x",
            status="queued",
        )
    )
    await session.flush()
    assert (await BatchFinalizer().finalize(session, batch.id)).status == "running"
