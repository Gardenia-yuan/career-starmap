from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domain.trend_signal import PersistedTrendSignal, TrendSignalCandidate
from app.models import OutboxEvent, TrendSignal, TrendSignalVersion


class TrendVersioningService:
    async def persist(
        self, session: AsyncSession, source_id: str, candidate: TrendSignalCandidate
    ) -> PersistedTrendSignal:
        now = datetime.now(UTC)
        signal = await session.scalar(
            select(TrendSignal)
            .where(TrendSignal.identity_hash == candidate.identity_hash)
            .with_for_update()
        )
        if signal is not None:
            duplicate = await session.scalar(
                select(TrendSignalVersion).where(
                    TrendSignalVersion.trend_signal_id == signal.id,
                    TrendSignalVersion.content_hash == candidate.content_hash,
                )
            )
            if duplicate:
                signal.last_seen_at = now
                await session.flush()
                return PersistedTrendSignal(
                    trend_signal_id=signal.id,
                    version_id=duplicate.id,
                    version_number=duplicate.version_number,
                    operation="duplicate",
                )
            previous_id = signal.latest_version_id
            version_number = (
                int(
                    await session.scalar(
                        select(func.max(TrendSignalVersion.version_number)).where(
                            TrendSignalVersion.trend_signal_id == signal.id
                        )
                    )
                    or 0
                )
                + 1
            )
            operation = "updated"
        else:
            signal = TrendSignal(
                source_id=source_id,
                source_record_id=candidate.source_record_id,
                source_url=candidate.source_url,
                identity_hash=candidate.identity_hash,
                first_seen_at=now,
                last_seen_at=now,
            )
            session.add(signal)
            await session.flush()
            previous_id, version_number, operation = None, 1, "created"

        version = TrendSignalVersion(
            trend_signal_id=signal.id,
            version_number=version_number,
            schema_version=candidate.schema_version,
            content_hash=candidate.content_hash,
            signal_type=candidate.signal_type,
            title=candidate.title,
            summary=candidate.summary,
            keywords=candidate.keywords,
            authors_or_org=candidate.authors_or_org,
            published_at=candidate.published_at,
            updated_at=candidate.updated_at,
            categories=candidate.categories,
            popularity=candidate.popularity,
            source_name=candidate.source,
            raw_payload_uri=candidate.raw_payload_uri,
            fetch_warnings=candidate.fetch_warnings,
            fetched_at=candidate.fetched_at,
        )
        session.add(version)
        await session.flush()
        signal.latest_version_id = version.id
        signal.last_seen_at = now
        event = OutboxEvent(
            event_type="trend_signal.collected",
            aggregate_type="trend_signal_version",
            aggregate_id=version.id,
            stream_name="trend_signal.collected.events",
            payload={
                "event_type": "trend_signal.collected",
                "schema_version": "1.0",
                "record_id": version.id,
                "trend_signal_id": signal.id,
                "source": candidate.source,
                "signal_type": candidate.signal_type,
                "version_number": version.version_number,
                "fetched_at": candidate.fetched_at.isoformat(),
            },
        )
        session.add(event)
        await session.flush()
        event.payload = {"event_id": event.event_id, **event.payload}
        return PersistedTrendSignal(
            trend_signal_id=signal.id,
            version_id=version.id,
            version_number=version.version_number,
            previous_version_id=previous_id,
            operation=operation,
        )
