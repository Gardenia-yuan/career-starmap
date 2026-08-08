from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CrawlBatch, CrawlTask, DataSource
from app.services.presence import PresenceService

TERMINAL = {
    "success",
    "partial",
    "failed",
    "duplicate",
    "created",
    "updated",
    "blocked",
    "cancelled",
}


class BatchFinalizer:
    async def finalize(self, session: AsyncSession, batch_id: str) -> CrawlBatch:
        batch = await session.scalar(
            select(CrawlBatch).where(CrawlBatch.id == batch_id).with_for_update()
        )
        if batch is None:
            raise KeyError(f"batch not found: {batch_id}")
        if batch.finished_at is not None and batch.status in {
            "success",
            "partial_success",
            "failed",
        }:
            return batch
        rows = (
            await session.execute(
                select(CrawlTask.status, func.count())
                .where(CrawlTask.batch_id == batch_id)
                .group_by(CrawlTask.status)
            )
        ).all()
        counts = {status: count for status, count in rows}
        if any(status not in TERMINAL for status in counts):
            return batch
        batch.success_count = counts.get("success", 0)
        batch.partial_count = counts.get("partial", 0)
        batch.failed_count = counts.get("failed", 0)
        batch.duplicate_count = counts.get("duplicate", 0)
        batch.created_count = counts.get("created", 0)
        batch.updated_count = counts.get("updated", 0)
        batch.blocked_count = counts.get("blocked", 0)
        success_like = (
            batch.success_count + batch.duplicate_count + batch.created_count + batch.updated_count
        )
        failures = batch.failed_count + batch.blocked_count
        if failures == 0:
            batch.status = "success"
        elif success_like + batch.partial_count == 0:
            batch.status = "failed"
        else:
            batch.status = "partial_success"
        now = datetime.now(UTC)
        batch.finished_at = now
        source = await session.get(DataSource, batch.source_id)
        if source:
            if batch.discovery_complete:
                threshold = int(source.config.get("missing_offline_threshold", 3))
                await PresenceService().reconcile(
                    session,
                    source.id,
                    batch.id,
                    threshold,
                    complete=True,
                )
            if batch.status == "success":
                source.last_success_at, source.consecutive_failure_count, source.health_status = (
                    now,
                    0,
                    "healthy",
                )
            else:
                source.last_failure_at = now
                source.consecutive_failure_count += 1
                source.health_status = "unhealthy" if batch.status == "failed" else "degraded"
        await session.flush()
        return batch
