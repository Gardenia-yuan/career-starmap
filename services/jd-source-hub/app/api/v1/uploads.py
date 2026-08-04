from pathlib import PurePosixPath

from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.file_import import ALLOWED
from app.api.dependencies import get_object_storage
from app.core.config import get_settings
from app.core.database import get_session
from app.domain.errors import AcquisitionError
from app.models import DataSource, UploadBatch
from app.services.uploads import UploadService
from app.storage.base import ObjectStorage

router = APIRouter(tags=["uploads"])


async def _local_source(session: AsyncSession) -> DataSource:
    source = await session.scalar(
        select(DataSource).where(DataSource.source_name == "local_upload")
    )
    if source is None:
        source = DataSource(
            source_name="local_upload",
            display_name="本地上传",
            source_type="file",
            data_kind="jd",
            enabled=True,
            adapter_name="file_import",
            adapter_version="2.0",
            config={},
        )
        session.add(source)
        await session.flush()
    return source


@router.post("/uploads/jds", status_code=status.HTTP_202_ACCEPTED)
async def upload_jds(
    file: UploadFile = File(...),
    session: AsyncSession = Depends(get_session),
    storage: ObjectStorage = Depends(get_object_storage),
):
    filename = file.filename or ""
    path = PurePosixPath(filename)
    if not filename or path.is_absolute() or ".." in path.parts or path.name != filename:
        raise HTTPException(400, "unsafe upload filename")
    suffix = path.suffix.lower()
    if suffix not in ALLOWED | {".zip"}:
        raise HTTPException(400, f"unsupported upload type: {suffix or 'none'}")
    settings = get_settings()
    body = await file.read(settings.upload_max_bytes + 1)
    if len(body) > settings.upload_max_bytes:
        raise HTTPException(413, "uploaded file exceeds size limit")
    try:
        source = await _local_source(session)
        upload = await UploadService(
            storage,
            max_uncompressed_bytes=settings.upload_max_uncompressed_bytes,
            max_file_count=settings.upload_max_file_count,
        ).import_bytes(
            session,
            source,
            filename,
            body,
            file.content_type or "application/octet-stream",
        )
        await session.commit()
    except AcquisitionError as exc:
        await session.rollback()
        raise HTTPException(400, str(exc)) from exc
    return {
        "upload_id": upload.id,
        "status": upload.status,
        "status_url": f"/api/v1/uploads/{upload.id}",
    }


@router.get("/uploads/{upload_id}")
async def upload_status(upload_id: str, session: AsyncSession = Depends(get_session)):
    upload = await session.get(UploadBatch, upload_id)
    if upload is None:
        raise HTTPException(404, "upload not found")
    return {
        "upload_id": upload.id,
        "filename": upload.filename,
        "status": upload.status,
        "total_count": upload.total_count,
        "accepted_count": upload.accepted_count,
        "rejected_count": upload.rejected_count,
        "errors": upload.errors,
        "raw_payload_uri": upload.raw_payload_uri,
        "created_at": upload.created_at,
        "finished_at": upload.finished_at,
    }
