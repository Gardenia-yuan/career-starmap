from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import TaskDispatcher, get_task_dispatcher
from app.api.v1.common import page
from app.core.database import get_session
from app.models import CrawlBatch, DataSource

router = APIRouter(tags=["sources"])


class SourceCreate(BaseModel):
    source_name: str = Field(pattern=r"^[a-zA-Z0-9_-]+$")
    display_name: str
    source_type: str
    data_kind: Literal["jd", "trend_signal"] = "jd"
    base_url: str | None = None
    enabled: bool = False
    adapter_name: str
    adapter_version: str = "1.0"
    crawl_interval_seconds: int = Field(default=21600, ge=60)
    rate_limit_per_minute: int = Field(default=20, ge=1)
    max_concurrency: int = Field(default=2, ge=1, le=20)
    config: dict[str, Any] = Field(default_factory=dict)
    auth_mode: str = "none"
    robots_policy: Literal["respect"] = "respect"


class SourcePatch(BaseModel):
    display_name: str | None = None
    base_url: str | None = None
    enabled: bool | None = None
    crawl_interval_seconds: int | None = Field(default=None, ge=60)
    rate_limit_per_minute: int | None = Field(default=None, ge=1)
    max_concurrency: int | None = Field(default=None, ge=1, le=20)
    config: dict[str, Any] | None = None


async def require_source(source_id: str, session: AsyncSession) -> DataSource:
    source = await session.get(DataSource, source_id)
    if not source:
        raise HTTPException(404, "source not found")
    return source


@router.post("/sources", status_code=status.HTTP_201_CREATED)
async def create_source(body: SourceCreate, session: AsyncSession = Depends(get_session)):
    source = DataSource(**body.model_dump())
    session.add(source)
    await session.commit()
    await session.refresh(source)
    return source


@router.get("/sources")
async def list_sources(
    offset: int = 0, limit: int = 50, session: AsyncSession = Depends(get_session)
):
    return await page(session, DataSource, offset, min(limit, 200))


@router.get("/sources/{source_id}")
async def source_detail(source_id: str, session: AsyncSession = Depends(get_session)):
    return await require_source(source_id, session)


@router.patch("/sources/{source_id}")
async def patch_source(
    source_id: str, body: SourcePatch, session: AsyncSession = Depends(get_session)
):
    source = await require_source(source_id, session)
    for key, value in body.model_dump(exclude_unset=True).items():
        setattr(source, key, value)
    await session.commit()
    return source


@router.post("/sources/{source_id}/enable")
async def enable(source_id: str, session: AsyncSession = Depends(get_session)):
    source = await require_source(source_id, session)
    source.enabled = True
    await session.commit()
    return {"id": source.id, "enabled": True}


@router.post("/sources/{source_id}/disable")
async def disable(source_id: str, session: AsyncSession = Depends(get_session)):
    source = await require_source(source_id, session)
    source.enabled = False
    await session.commit()
    return {"id": source.id, "enabled": False}


@router.post("/sources/{source_id}/test", status_code=202)
async def test_source(source_id: str, session: AsyncSession = Depends(get_session)):
    source = await require_source(source_id, session)
    return {"status": "queued", "source_id": source.id, "test_only": True}


@router.post("/sources/{source_id}/run", status_code=202)
async def run_source(
    source_id: str,
    session: AsyncSession = Depends(get_session),
    dispatcher: TaskDispatcher = Depends(get_task_dispatcher),
):
    source = await require_source(source_id, session)
    if not source.enabled:
        raise HTTPException(409, "source_disabled")
    batch = CrawlBatch(source_id=source.id, status="queued")
    session.add(batch)
    await session.commit()
    await session.refresh(batch)
    queue_task_id = dispatcher.discover_batch(batch.id)
    return {"status": "queued", "batch_id": batch.id, "queue_task_id": queue_task_id}


@router.get("/sources/{source_id}/health")
async def source_health(source_id: str, session: AsyncSession = Depends(get_session)):
    source = await require_source(source_id, session)
    return {
        "source_id": source.id,
        "status": source.health_status,
        "last_success_at": source.last_success_at,
        "last_failure_at": source.last_failure_at,
        "consecutive_failure_count": source.consecutive_failure_count,
    }
