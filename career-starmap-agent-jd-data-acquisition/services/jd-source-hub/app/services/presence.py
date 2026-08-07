from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CrawlTask, RawJob


class PresenceService:
    async def reconcile(
        self,
        session: AsyncSession,
        source_id: str,
        batch_id: str,
        threshold: int,
        *,
        complete: bool = True,
    ) -> int:
        if not complete:
            return 0
        threshold = max(1, threshold)
        tasks = list(
            (
                await session.scalars(
                    select(CrawlTask).where(
                        CrawlTask.source_id == source_id,
                        CrawlTask.batch_id == batch_id,
                    )
                )
            ).all()
        )
        discovered_ids = {
            str(task.task_metadata.get("source_job_id") or task.target)
            for task in tasks
            if task.task_metadata.get("source_job_id") or task.target
        }
        jobs = list(
            (await session.scalars(select(RawJob).where(RawJob.source_id == source_id))).all()
        )
        changed = 0
        for job in jobs:
            if job.last_seen_batch_id == batch_id or str(job.source_job_id) in discovered_ids:
                job.availability_status = "active"
                job.missing_run_count = 0
                job.last_seen_batch_id = batch_id
                continue
            job.missing_run_count += 1
            if job.missing_run_count >= threshold:
                job.availability_status = "possibly_closed"
            changed += 1
        await session.flush()
        return changed
