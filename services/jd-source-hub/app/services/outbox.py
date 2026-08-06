import json
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import OutboxEvent


class RedisStreamPublisher:
    def __init__(
        self,
        redis_client: Any,
        stream: str = "jd.raw.events",
        cleaning_group: str = "cleaning-trust-group",
    ) -> None:
        self.redis, self.stream = redis_client, stream
        self.cleaning_group = cleaning_group

    async def publish_pending(self, session: AsyncSession, limit: int = 100) -> int:
        events = list(
            (
                await session.scalars(
                    select(OutboxEvent)
                    .where(OutboxEvent.status == "pending")
                    .order_by(OutboxEvent.created_at)
                    .limit(limit)
                    .with_for_update(skip_locked=True)
                )
            ).all()
        )
        published = 0
        for event in events:
            try:
                await self.redis.xadd(
                    event.stream_name or self.stream,
                    {
                        "outbox_event_id": event.id,
                        "event_id": event.event_id,
                        "event_type": event.event_type,
                        "payload": json.dumps(event.payload, ensure_ascii=False, default=str),
                    },
                )
                event.status, event.published_at = "published", datetime.now(UTC)
                published += 1
            except Exception as exc:
                event.attempt_count += 1
                event.last_error = str(exc)[:1000]
        await session.flush()
        return published

    async def ensure_cleaning_group(self) -> None:
        try:
            await self.redis.xgroup_create(self.stream, self.cleaning_group, id="0", mkstream=True)
        except Exception as exc:
            if "BUSYGROUP" not in str(exc):
                raise

    async def ensure_groups(self, groups: dict[str, str] | None = None) -> None:
        configured = groups or {
            "jd.collected.events": "jd-downstream-group",
            "trend_signal.collected.events": "trend-downstream-group",
        }
        for stream, group in configured.items():
            try:
                await self.redis.xgroup_create(stream, group, id="0", mkstream=True)
            except Exception as exc:
                if "BUSYGROUP" not in str(exc):
                    raise
