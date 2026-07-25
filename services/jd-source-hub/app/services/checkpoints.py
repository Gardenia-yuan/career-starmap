from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import SourceCheckpoint


@dataclass
class CheckpointValue:
    checkpoint_value: str | None = None
    cursor_data: dict[str, Any] = field(default_factory=dict)
    etag: str | None = None
    last_modified: str | None = None
    last_source_job_id: str | None = None
    last_publish_time_raw: str | None = None


class SourceCheckpointService:
    async def get(
        self, session: AsyncSession, source_id: str, checkpoint_key: str
    ) -> SourceCheckpoint | None:
        return await session.scalar(
            select(SourceCheckpoint).where(
                SourceCheckpoint.source_id == source_id,
                SourceCheckpoint.checkpoint_key == checkpoint_key,
            )
        )

    async def save(
        self,
        session: AsyncSession,
        source_id: str,
        checkpoint_key: str,
        checkpoint: CheckpointValue,
    ) -> SourceCheckpoint:
        row = await self.get(session, source_id, checkpoint_key)
        if row is None:
            row = SourceCheckpoint(source_id=source_id, checkpoint_key=checkpoint_key)
            session.add(row)
        for key, value in checkpoint.__dict__.items():
            setattr(row, key, value)
        await session.flush()
        return row
