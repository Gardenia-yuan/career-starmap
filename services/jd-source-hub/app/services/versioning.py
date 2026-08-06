from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config.job_families import detect_content_language, load_job_family_catalog
from app.core.config import get_settings
from app.domain.raw_jd import PersistedRawJD, RawJDCandidate
from app.models import OutboxEvent, RawJob, RawJobVersion


class VersioningService:
    """Caller owns the transaction; versions and outbox rows are flushed together."""

    async def persist(
        self, session: AsyncSession, source_id: str, candidate: RawJDCandidate
    ) -> PersistedRawJD:
        now = datetime.now(UTC)
        query = (
            select(RawJob).where(RawJob.identity_hash == candidate.identity_hash).with_for_update()
        )
        raw_job = (await session.execute(query)).scalar_one_or_none()
        if raw_job is not None:
            duplicate = await session.scalar(
                select(RawJobVersion).where(
                    RawJobVersion.raw_job_id == raw_job.id,
                    RawJobVersion.content_hash == candidate.content_hash,
                )
            )
            if duplicate:
                raw_job.last_seen_at = now
                raw_job.availability_status = "active"
                raw_job.missing_run_count = 0
                raw_job.last_seen_batch_id = candidate.fetch_batch_id
                await session.flush()
                return PersistedRawJD(
                    raw_job_id=raw_job.id,
                    version_id=duplicate.id,
                    version_number=duplicate.version_number,
                    operation="duplicate",
                )
            previous_id = raw_job.latest_version_id
            version_number = (
                int(
                    await session.scalar(
                        select(func.max(RawJobVersion.version_number)).where(
                            RawJobVersion.raw_job_id == raw_job.id
                        )
                    )
                    or 0
                )
                + 1
            )
            operation = "updated"
        else:
            raw_job = RawJob(
                source_id=source_id,
                source_job_id=candidate.source_job_id,
                source_url=str(candidate.source_url) if candidate.source_url else None,
                identity_hash=candidate.identity_hash,
                first_seen_at=now,
                last_seen_at=now,
                availability_status="active",
                missing_run_count=0,
                last_seen_batch_id=candidate.fetch_batch_id,
            )
            session.add(raw_job)
            await session.flush()
            previous_id, version_number, operation = None, 1, "created"
        family_catalog = load_job_family_catalog(str(get_settings().job_family_catalog_path))
        role_families = family_catalog.match(
            candidate.business_fields.job_title or candidate.title_raw,
            candidate.business_fields.job_description or candidate.full_text,
        )
        content_language = detect_content_language(
            candidate.business_fields.job_title or candidate.title_raw,
            candidate.business_fields.job_description or candidate.full_text,
        )
        version = RawJobVersion(
            raw_job_id=raw_job.id,
            version_number=version_number,
            schema_version=candidate.schema_version,
            content_hash=candidate.content_hash,
            title_raw=candidate.title_raw,
            company_raw=candidate.company_raw,
            location_raw=candidate.location_raw,
            salary_raw=candidate.salary_raw,
            publish_time_raw=candidate.publish_time_raw,
            full_text=candidate.full_text,
            **candidate.business_fields.model_dump(),
            salary_currency=candidate.salary_currency,
            salary_interval=candidate.salary_interval,
            matched_categories=candidate.matched_categories,
            role_families=role_families,
            content_language=content_language,
            field_mapping_warnings=candidate.field_mapping_warnings,
            raw_payload_uri=candidate.raw_payload_uri,
            sections=[section.model_dump(mode="json") for section in candidate.sections],
            structured_data=candidate.structured_data,
            source_metadata=candidate.source_metadata,
            fetch_status=candidate.fetch_status,
            missing_fields=candidate.missing_fields,
            fetch_warnings=candidate.fetch_warnings,
            adapter_version=candidate.adapter_version,
            fetched_at=candidate.fetched_at,
        )
        session.add(version)
        await session.flush()
        raw_job.latest_version_id, raw_job.last_seen_at = version.id, now
        raw_job.availability_status = "active"
        raw_job.missing_run_count = 0
        raw_job.last_seen_batch_id = candidate.fetch_batch_id
        event_type = f"raw_job.{operation}"
        payload = {
            "event_type": event_type,
            "raw_jd_id": version.id,
            "raw_job_id": raw_job.id,
            "source_name": candidate.source_name,
            "schema_version": candidate.schema_version,
            "fetched_at": candidate.fetched_at.isoformat(),
        }
        event = OutboxEvent(
            event_type=event_type,
            aggregate_type="raw_job",
            aggregate_id=raw_job.id,
            stream_name="jd.raw.events",
            payload=payload,
        )
        session.add(event)
        await session.flush()
        event.payload = {**payload, "event_id": event.event_id}
        collected = OutboxEvent(
            event_type="jd.collected",
            aggregate_type="raw_job_version",
            aggregate_id=version.id,
            stream_name="jd.collected.events",
            payload={
                "event_type": "jd.collected",
                "schema_version": "2.0",
                "record_id": version.id,
                "raw_job_id": raw_job.id,
                "source_name": candidate.source_name,
                "version_number": version.version_number,
                "fetched_at": candidate.fetched_at.isoformat(),
            },
        )
        session.add(collected)
        await session.flush()
        collected.payload = {"event_id": collected.event_id, **collected.payload}
        return PersistedRawJD(
            raw_job_id=raw_job.id,
            version_id=version.id,
            version_number=version_number,
            previous_version_id=previous_id,
            operation=operation,
        )

    async def persist_with_retry(
        self, session: AsyncSession, source_id: str, candidate: RawJDCandidate
    ) -> PersistedRawJD:
        try:
            return await self.persist(session, source_id, candidate)
        except IntegrityError:
            await session.rollback()
            return await self.persist(session, source_id, candidate)
