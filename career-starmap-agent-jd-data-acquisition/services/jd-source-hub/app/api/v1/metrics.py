from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_session
from app.models import CrawlBatch, DataSource, DeadLetter, OutboxEvent

router = APIRouter(tags=["metrics"])


@router.get("/metrics/summary")
async def metrics(session: AsyncSession = Depends(get_session)):
    sources = list((await session.scalars(select(DataSource))).all())
    pending = int(
        await session.scalar(
            select(func.count()).select_from(OutboxEvent).where(OutboxEvent.status == "pending")
        )
        or 0
    )
    dead = int(
        await session.scalar(
            select(func.count()).select_from(DeadLetter).where(DeadLetter.status != "ignored")
        )
        or 0
    )
    totals = {
        field: int(await session.scalar(select(func.sum(getattr(CrawlBatch, field)))) or 0)
        for field in (
            "created_count",
            "updated_count",
            "duplicate_count",
            "partial_count",
            "blocked_count",
            "failed_count",
        )
    }
    return {
        "sources": [
            {
                "source_id": row.id,
                "source_name": row.source_name,
                "health_status": row.health_status,
                "last_success_at": row.last_success_at,
                "last_failure_at": row.last_failure_at,
                "consecutive_failure_count": row.consecutive_failure_count,
            }
            for row in sources
        ],
        "totals": totals,
        "pending_outbox": pending,
        "dead_letters": dead,
    }
