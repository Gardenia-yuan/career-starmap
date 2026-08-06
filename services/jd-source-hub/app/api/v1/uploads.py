import csv
import hashlib
import io
from datetime import UTC, datetime
from pathlib import PurePosixPath
from urllib.parse import urlsplit, urlunsplit

from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile, status
from fastapi.responses import JSONResponse, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.file_import import ALLOWED
from app.api.dependencies import (
    TaskDispatcher,
    get_object_storage,
    get_task_dispatcher,
)
from app.core.config import get_settings
from app.core.database import get_session
from app.domain.errors import AcquisitionError
from app.models import DataSource, UploadBatch
from app.services.uploads import UploadService
from app.storage.base import ObjectStorage

router = APIRouter(tags=["uploads"])


def _queue_response(upload: UploadBatch) -> dict[str, str | None]:
    return {
        "upload_id": upload.id,
        "status": upload.status,
        "queue_task_id": upload.queue_task_id,
        "status_url": f"/api/v1/uploads/{upload.id}",
    }


async def scan_upload(file: UploadFile, max_bytes: int, chunk_size: int) -> tuple[int, str]:
    total = 0
    digest = hashlib.sha256()
    try:
        while True:
            request_size = min(chunk_size, max_bytes + 1 - total)
            if request_size <= 0:
                raise HTTPException(413, "uploaded file exceeds size limit")
            chunk = await file.read(request_size)
            if not chunk:
                break
            total += len(chunk)
            if total > max_bytes:
                raise HTTPException(413, "uploaded file exceeds size limit")
            digest.update(chunk)
            if len(chunk) < request_size:
                break
    finally:
        await file.seek(0)
    return total, digest.hexdigest()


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
    dataset_name: str = Form(default=""),
    source_url: str = Form(default=""),
    license_name: str = Form(default=""),
    downloaded_at: str = Form(default=""),
    data_time_range: str = Form(default=""),
    notes: str = Form(default=""),
    session: AsyncSession = Depends(get_session),
    storage: ObjectStorage = Depends(get_object_storage),
    dispatcher: TaskDispatcher = Depends(get_task_dispatcher),
):
    filename = file.filename or ""
    path = PurePosixPath(filename)
    if not filename or path.is_absolute() or ".." in path.parts or path.name != filename:
        raise HTTPException(400, "unsafe upload filename")
    suffix = path.suffix.lower()
    if suffix not in ALLOWED | {".zip"}:
        raise HTTPException(400, f"unsupported upload type: {suffix or 'none'}")
    settings = get_settings()
    max_bytes = (
        settings.upload_max_bytes
        if suffix in {".csv", ".jsonl"}
        else settings.upload_buffered_max_bytes
    )
    file_size_bytes, file_sha256 = await scan_upload(
        file, max_bytes=max_bytes, chunk_size=settings.upload_stream_chunk_bytes
    )
    try:
        safe_source_url = ""
        if source_url.strip():
            parsed = urlsplit(source_url.strip())
            if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username:
                raise HTTPException(400, "dataset source_url must be a public HTTP(S) URL")
            safe_source_url = urlunsplit((parsed.scheme, parsed.netloc, parsed.path, "", ""))
        dataset_metadata = {
            "dataset_name": dataset_name.strip()[:255],
            "source_url": safe_source_url,
            "license_name": license_name.strip()[:128],
            "downloaded_at": downloaded_at.strip()[:32],
            "data_time_range": data_time_range.strip()[:128],
            "notes": notes.strip()[:1000],
        }
        source = await _local_source(session)
        upload = await UploadService(
            storage,
            max_uncompressed_bytes=settings.upload_max_uncompressed_bytes,
            max_file_count=settings.upload_max_file_count,
            chunk_size=settings.upload_chunk_size,
        ).stage_file(
            session,
            source,
            filename,
            file.file,
            file_size_bytes,
            file_sha256,
            file.content_type or "application/octet-stream",
            dataset_metadata=dataset_metadata,
        )
        await session.commit()
        try:
            upload.queue_task_id = dispatcher.import_upload(upload.id)
            await session.commit()
        except Exception as exc:
            upload.status = "failed"
            upload.error_summary = "upload task dispatch failed"
            upload.finished_at = datetime.now(UTC)
            await session.commit()
            raise HTTPException(
                503,
                {"code": "upload_dispatch_failed", "upload_id": upload.id},
            ) from exc
    except AcquisitionError as exc:
        await session.rollback()
        raise HTTPException(400, str(exc)) from exc
    return _queue_response(upload)


@router.post("/uploads/{upload_id}/retry", status_code=status.HTTP_202_ACCEPTED)
async def retry_upload(
    upload_id: str,
    session: AsyncSession = Depends(get_session),
    dispatcher: TaskDispatcher = Depends(get_task_dispatcher),
):
    upload = await session.scalar(
        select(UploadBatch).where(UploadBatch.id == upload_id).with_for_update()
    )
    if upload is None:
        raise HTTPException(404, "upload not found")
    if upload.status in {"queued", "processing"}:
        raise HTTPException(409, f"upload is already {upload.status}")
    if upload.status == "completed":
        return JSONResponse(_queue_response(upload), status_code=status.HTTP_200_OK)

    upload.status = "queued"
    upload.error_summary = None
    upload.finished_at = None
    await session.commit()
    try:
        upload.queue_task_id = dispatcher.import_upload(upload.id)
        await session.commit()
    except Exception as exc:
        upload.status = "failed"
        upload.error_summary = "upload task dispatch failed"
        upload.finished_at = datetime.now(UTC)
        await session.commit()
        raise HTTPException(
            503,
            {"code": "upload_dispatch_failed", "upload_id": upload.id},
        ) from exc
    return _queue_response(upload)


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
        "created_count": upload.created_count,
        "updated_count": upload.updated_count,
        "duplicate_count": upload.duplicate_count,
        "processed_count": upload.processed_count,
        "file_size_bytes": upload.file_size_bytes,
        "queue_task_id": upload.queue_task_id,
        "attempt_count": upload.attempt_count,
        "error_summary": upload.error_summary,
        "errors": upload.errors,
        "file_sha256": upload.file_sha256,
        "dataset_metadata": upload.dataset_metadata,
        "raw_payload_uri": upload.raw_payload_uri,
        "created_at": upload.created_at,
        "finished_at": upload.finished_at,
    }


@router.get("/uploads/{upload_id}/errors")
async def upload_errors(upload_id: str, session: AsyncSession = Depends(get_session)):
    upload = await session.get(UploadBatch, upload_id)
    if upload is None:
        raise HTTPException(404, "upload not found")
    output = io.StringIO(newline="")
    writer = csv.DictWriter(output, fieldnames=["row", "error"])
    writer.writeheader()
    writer.writerows({"row": item.get("row"), "error": item.get("error")} for item in upload.errors)
    return Response(
        output.getvalue().encode("utf-8-sig"),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="upload-{upload.id}-errors.csv"'},
    )
