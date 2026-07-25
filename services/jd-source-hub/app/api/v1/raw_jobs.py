from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_object_storage
from app.api.v1.common import page
from app.core.database import get_session
from app.models import RawJob, RawJobVersion
from app.storage.base import ObjectStorage

router = APIRouter(tags=["raw-jobs"])


@router.get("/raw-jobs")
async def raw_jobs(offset: int = 0, limit: int = 50, session: AsyncSession = Depends(get_session)):
    return await page(session, RawJob, offset, min(limit, 200))


@router.get("/raw-jobs/{raw_job_id}")
async def raw_job(raw_job_id: str, session: AsyncSession = Depends(get_session)):
    row = await session.get(RawJob, raw_job_id)
    if not row:
        raise HTTPException(404, "raw job not found")
    return row


@router.get("/raw-jobs/{raw_job_id}/versions")
async def versions(
    raw_job_id: str, offset: int = 0, limit: int = 50, session: AsyncSession = Depends(get_session)
):
    return await page(
        session, RawJobVersion, offset, min(limit, 200), RawJobVersion.raw_job_id == raw_job_id
    )


@router.get("/raw-job-versions/{version_id}")
async def version(version_id: str, session: AsyncSession = Depends(get_session)):
    row = await session.get(RawJobVersion, version_id)
    if not row:
        raise HTTPException(404, "raw job version not found")
    return row


@router.get("/raw-job-versions/{version_id}/payload")
async def payload(
    version_id: str,
    session: AsyncSession = Depends(get_session),
    storage: ObjectStorage = Depends(get_object_storage),
):
    row = await session.get(RawJobVersion, version_id)
    if not row or not row.raw_payload_uri:
        raise HTTPException(404, "payload not found")
    try:
        content = await storage.get_bytes(row.raw_payload_uri)
    except Exception as exc:
        raise HTTPException(404, "payload unavailable") from exc
    return Response(
        content,
        media_type="application/octet-stream",
        headers={"X-Content-Type-Options": "nosniff"},
    )


@router.post("/raw-job-versions/{version_id}/reprocess", status_code=202)
async def reprocess(version_id: str, session: AsyncSession = Depends(get_session)):
    if not await session.get(RawJobVersion, version_id):
        raise HTTPException(404, "raw job version not found")
    return {"status": "queued", "version_id": version_id, "agent_name": "CleaningTrustAgent"}
