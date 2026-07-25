from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import TaskDispatcher, get_task_dispatcher
from app.core.database import get_session
from app.models import CrawlTask

router = APIRouter(tags=["tasks"])


@router.get("/tasks/{task_id}")
async def task(task_id: str, session: AsyncSession = Depends(get_session)):
    row = await session.get(CrawlTask, task_id)
    if not row:
        raise HTTPException(404, "task not found")
    return row


@router.post("/tasks/{task_id}/retry", status_code=202)
async def retry(
    task_id: str,
    session: AsyncSession = Depends(get_session),
    dispatcher: TaskDispatcher = Depends(get_task_dispatcher),
):
    row = await session.get(CrawlTask, task_id)
    if not row:
        raise HTTPException(404, "task not found")
    if row.retry_count >= row.max_retries:
        raise HTTPException(409, "retry limit reached")
    row.retry_count += 1
    row.status = "queued"
    row.error_code = row.error_message = None
    await session.commit()
    queue_task_id = dispatcher.retry_target(row.id)
    return {
        "status": "queued",
        "task_id": row.id,
        "retry_count": row.retry_count,
        "queue_task_id": queue_task_id,
    }
