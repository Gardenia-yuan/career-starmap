from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.common import page
from app.core.database import get_session
from app.models import DeadLetter

router = APIRouter(tags=["dead-letters"])


@router.get("/dead-letters")
async def dead_letters(
    offset: int = 0, limit: int = 50, session: AsyncSession = Depends(get_session)
):
    return await page(session, DeadLetter, offset, min(limit, 200))


@router.get("/dead-letters/{letter_id}")
async def dead_letter(letter_id: str, session: AsyncSession = Depends(get_session)):
    row = await session.get(DeadLetter, letter_id)
    if not row:
        raise HTTPException(404, "dead letter not found")
    return row


@router.post("/dead-letters/{letter_id}/retry", status_code=202)
async def retry_dead_letter(letter_id: str, session: AsyncSession = Depends(get_session)):
    row = await session.get(DeadLetter, letter_id)
    if not row:
        raise HTTPException(404, "dead letter not found")
    if row.retry_count >= row.max_retries:
        raise HTTPException(409, "retry limit reached")
    row.status = "retrying"
    row.retry_count += 1
    await session.commit()
    return {"status": "queued", "dead_letter_id": row.id}


@router.post("/dead-letters/{letter_id}/ignore")
async def ignore_dead_letter(letter_id: str, session: AsyncSession = Depends(get_session)):
    row = await session.get(DeadLetter, letter_id)
    if not row:
        raise HTTPException(404, "dead letter not found")
    row.status = "ignored"
    await session.commit()
    return {"status": "ignored", "dead_letter_id": row.id}
