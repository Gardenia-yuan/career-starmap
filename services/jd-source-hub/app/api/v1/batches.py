from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.common import page
from app.core.database import get_session
from app.models import CrawlBatch, CrawlTask
from app.services.batch_finalizer import BatchFinalizer

router = APIRouter(tags=["batches"])


@router.get("/batches")
async def batches(offset: int = 0, limit: int = 50, session: AsyncSession = Depends(get_session)):
    return await page(session, CrawlBatch, offset, min(limit, 200))


@router.get("/batches/{batch_id}")
async def batch(batch_id: str, session: AsyncSession = Depends(get_session)):
    row = await session.get(CrawlBatch, batch_id)
    if not row:
        raise HTTPException(404, "batch not found")
    return row


@router.get("/batches/{batch_id}/tasks")
async def batch_tasks(
    batch_id: str, offset: int = 0, limit: int = 50, session: AsyncSession = Depends(get_session)
):
    return await page(session, CrawlTask, offset, min(limit, 200), CrawlTask.batch_id == batch_id)


@router.post("/batches/{batch_id}/finalize")
async def finalize(batch_id: str, session: AsyncSession = Depends(get_session)):
    try:
        row = await BatchFinalizer().finalize(session, batch_id)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    await session.commit()
    return row
