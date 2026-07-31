from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_object_storage
from app.api.v1.common import page
from app.core.database import get_session
from app.models import DataSource, OutboxEvent, RawJob, RawJobVersion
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


@router.get("/raw-job-versions/{version_id}/normalization-record")
async def normalization_record(
    version_id: str,
    session: AsyncSession = Depends(get_session),
):
    """Return the shallow persisted candidate needed by the cleaning consumer."""

    row = (
        await session.execute(
            select(RawJobVersion, RawJob, DataSource)
            .join(RawJob, RawJob.id == RawJobVersion.raw_job_id)
            .join(DataSource, DataSource.id == RawJob.source_id)
            .where(RawJobVersion.id == version_id)
        )
    ).one_or_none()
    if row is None:
        raise HTTPException(404, "raw job version not found")
    version_row, job_row, source_row = row
    return {
        "schema_version": "1.0",
        "candidate": {
            "schema_version": version_row.schema_version,
            "source_name": source_row.source_name,
            "source_type": source_row.source_type,
            "source_job_id": job_row.source_job_id,
            "source_url": job_row.source_url,
            "fetched_at": version_row.fetched_at,
            "fetch_batch_id": version_row.source_metadata.get("fetch_batch_id", "persisted"),
            "adapter_version": version_row.adapter_version,
            "fetch_status": version_row.fetch_status,
            "title_raw": version_row.title_raw,
            "company_raw": version_row.company_raw,
            "location_raw": version_row.location_raw,
            "salary_raw": version_row.salary_raw,
            "publish_time_raw": version_row.publish_time_raw,
            "full_text": version_row.full_text,
            "raw_payload_uri": version_row.raw_payload_uri,
            "sections": version_row.sections,
            "structured_data": version_row.structured_data,
            "source_metadata": version_row.source_metadata,
            "identity_hash": job_row.identity_hash,
            "content_hash": version_row.content_hash,
            "missing_fields": version_row.missing_fields,
            "fetch_warnings": version_row.fetch_warnings,
        },
        "persisted": {
            "raw_job_id": job_row.id,
            "version_id": version_row.id,
            "version_number": version_row.version_number,
            "operation": "persisted",
        },
    }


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
    version_row = await session.get(RawJobVersion, version_id)
    if not version_row:
        raise HTTPException(404, "raw job version not found")
    raw_job = await session.get(RawJob, version_row.raw_job_id)
    assert raw_job is not None
    event = OutboxEvent(
        event_type="cleaning.requested",
        aggregate_type="raw_job_version",
        aggregate_id=version_row.id,
        payload={
            "event_type": "cleaning.requested",
            "raw_jd_id": version_row.id,
            "raw_job_id": raw_job.id,
            "schema_version": "1.0",
            "force": True,
        },
    )
    session.add(event)
    await session.commit()
    await session.refresh(event)
    return {
        "status": "queued",
        "version_id": version_id,
        "outbox_event_id": event.id,
        "agent_name": "CleaningTrustAgent",
    }
