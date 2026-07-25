from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.common import page
from app.core.database import get_session
from app.models import OutboxEvent

router = APIRouter(tags=["events"])


@router.get("/events")
async def events(offset: int = 0, limit: int = 50, session: AsyncSession = Depends(get_session)):
    return await page(session, OutboxEvent, offset, min(limit, 200))


@router.get("/events/{event_id}")
async def event(event_id: str, session: AsyncSession = Depends(get_session)):
    row = await session.get(OutboxEvent, event_id)
    if not row:
        raise HTTPException(404, "event not found")
    return row


@router.post("/events/{event_id}/retry", status_code=202)
async def retry_event(event_id: str, session: AsyncSession = Depends(get_session)):
    row = await session.get(OutboxEvent, event_id)
    if not row:
        raise HTTPException(404, "event not found")
    row.status, row.next_attempt_at, row.last_error = "pending", datetime.now(UTC), None
    await session.commit()
    return {"status": "queued", "event_id": row.id}
