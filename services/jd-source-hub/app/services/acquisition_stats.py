from collections import Counter
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import CrawlBatch, DataSource, RawJob, RawJobVersion


class AcquisitionStatsService:
    def __init__(
        self,
        *,
        current_recent_days: int = 365,
        current_target: int = 3000,
        history_target: int = 10000,
    ) -> None:
        self.current_recent_days = max(1, current_recent_days)
        self.current_target = current_target
        self.history_target = history_target

    async def snapshot(
        self, session: AsyncSession, now: datetime | None = None
    ) -> dict[str, Any]:
        now = now or datetime.now(UTC)
        latest_rows = (
            await session.execute(
                select(RawJob, RawJobVersion, DataSource)
                .join(RawJobVersion, RawJob.latest_version_id == RawJobVersion.id)
                .join(DataSource, RawJob.source_id == DataSource.id)
                .where(DataSource.data_kind == "jd")
            )
        ).all()
        historical_versions = int(
            await session.scalar(
                select(func.count())
                .select_from(RawJobVersion)
                .join(RawJob, RawJobVersion.raw_job_id == RawJob.id)
                .join(DataSource, RawJob.source_id == DataSource.id)
                .where(DataSource.data_kind == "jd")
            )
            or 0
        )
        enabled_sources = int(
            await session.scalar(
                select(func.count())
                .select_from(DataSource)
                .where(DataSource.data_kind == "jd", DataSource.enabled.is_(True))
            )
            or 0
        )
        cutoff = now.date() - timedelta(days=self.current_recent_days)
        by_source: Counter[str] = Counter()
        by_ats: Counter[str] = Counter()
        by_role: Counter[str] = Counter()
        by_language: Counter[str] = Counter()
        by_year: Counter[str] = Counter()
        by_status: Counter[str] = Counter()
        companies: set[str] = set()
        current_or_recent = 0
        for job, version, source in latest_rows:
            by_source[source.source_name] += 1
            by_ats[source.adapter_name.lower()] += 1
            by_status[job.availability_status] += 1
            for family in version.role_families:
                by_role[str(family)] += 1
            if version.content_language:
                by_language[version.content_language] += 1
            if version.published_year is not None:
                by_year[str(version.published_year)] += 1
            if version.company_name:
                companies.add(version.company_name.strip())
            is_upload = source.adapter_name.lower() in {"file_import", "fileimportadapter"}
            if is_upload:
                if version.published_date is not None and version.published_date >= cutoff:
                    current_or_recent += 1
            elif job.availability_status == "active":
                current_or_recent += 1

        jd_sources = list(
            (
                await session.scalars(select(DataSource).where(DataSource.data_kind == "jd"))
            ).all()
        )
        latest_success = max(
            (source.last_success_at for source in jd_sources if source.last_success_at),
            default=None,
        )
        recent_batch = await session.scalar(
            select(CrawlBatch)
            .join(DataSource, CrawlBatch.source_id == DataSource.id)
            .where(DataSource.data_kind == "jd", CrawlBatch.finished_at.is_not(None))
            .order_by(CrawlBatch.finished_at.desc())
            .limit(1)
        )
        recent_payload = None
        if recent_batch is not None:
            recent_payload = {
                "batch_id": recent_batch.id,
                "status": recent_batch.status,
                "created_count": recent_batch.created_count,
                "updated_count": recent_batch.updated_count,
                "duplicate_count": recent_batch.duplicate_count,
                "failed_count": recent_batch.failed_count,
                "finished_at": recent_batch.finished_at,
            }
        return {
            "generated_at": now,
            "current_recent_days": self.current_recent_days,
            "totals": {
                "unique_jds": len(latest_rows),
                "historical_versions": historical_versions,
                "current_or_recent_jds": current_or_recent,
                "companies": len(companies),
                "enabled_sources": enabled_sources,
            },
            "by_source": dict(sorted(by_source.items())),
            "by_ats": dict(sorted(by_ats.items())),
            "by_role_family": dict(sorted(by_role.items())),
            "by_language": dict(sorted(by_language.items())),
            "by_published_year": dict(sorted(by_year.items())),
            "by_status": dict(sorted(by_status.items())),
            "latest_success_at": latest_success,
            "recent_batch": recent_payload,
            "targets": {
                "current_or_recent_target": self.current_target,
                "current_or_recent_gap": max(0, self.current_target - current_or_recent),
                "historical_versions_target": self.history_target,
                "historical_versions_gap": max(0, self.history_target - historical_versions),
            },
        }
