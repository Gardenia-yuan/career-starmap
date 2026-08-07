import pytest
from sqlalchemy import select

from app.models import CrawlBatch, CrawlTask, DataSource, RawJob
from app.services.batch_finalizer import BatchFinalizer
from app.services.presence import PresenceService


async def _source(session, name: str, threshold: int = 3) -> DataSource:
    source = DataSource(
        source_name=name,
        display_name=name,
        source_type="api",
        adapter_name="lever",
        config={"missing_offline_threshold": threshold},
    )
    session.add(source)
    await session.flush()
    return source


def _job(source_id: str, identity: str, batch_id: str | None, missing: int = 0) -> RawJob:
    return RawJob(
        source_id=source_id,
        source_job_id=identity,
        identity_hash=identity.ljust(64, "0")[:64],
        last_seen_batch_id=batch_id,
        missing_run_count=missing,
        availability_status="active",
    )


@pytest.mark.asyncio
async def test_presence_closes_only_jobs_missing_from_a_complete_run(session) -> None:
    source = await _source(session, "presence")
    batch = CrawlBatch(source_id=source.id, status="running", discovery_complete=True)
    session.add(batch)
    await session.flush()
    seen = _job(source.id, "seen", batch.id)
    missing = _job(source.id, "missing", "older-batch", missing=2)
    session.add_all([seen, missing])
    await session.flush()

    changed = await PresenceService().reconcile(session, source.id, batch.id, threshold=3)

    assert changed == 1
    assert seen.availability_status == "active" and seen.missing_run_count == 0
    assert missing.availability_status == "possibly_closed"
    assert missing.missing_run_count == 3


@pytest.mark.asyncio
async def test_finalizer_reconciles_once_and_incomplete_failure_never_closes(session) -> None:
    source = await _source(session, "finalize_presence", threshold=1)
    complete = CrawlBatch(source_id=source.id, status="running", discovery_complete=True)
    incomplete = CrawlBatch(source_id=source.id, status="failed", discovery_complete=False)
    session.add_all([complete, incomplete])
    await session.flush()
    job = _job(source.id, "job", "older-batch")
    session.add(job)
    session.add(
        CrawlTask(
            batch_id=complete.id,
            source_id=source.id,
            target="another-job",
            idempotency_key="presence-task",
            status="duplicate",
        )
    )
    await session.flush()

    finalized = await BatchFinalizer().finalize(session, complete.id)
    assert finalized.status == "success"
    assert job.availability_status == "possibly_closed"
    assert job.missing_run_count == 1

    await BatchFinalizer().finalize(session, complete.id)
    assert job.missing_run_count == 1

    before = job.missing_run_count
    changed = await PresenceService().reconcile(
        session, source.id, incomplete.id, threshold=1, complete=False
    )
    assert changed == 0
    assert job.missing_run_count == before

    persisted = await session.scalar(select(RawJob).where(RawJob.id == job.id))
    assert persisted is job
