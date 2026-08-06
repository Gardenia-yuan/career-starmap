import hashlib
from datetime import UTC, datetime
from pathlib import PurePosixPath
from typing import BinaryIO

from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.file_import import FileImportAdapter
from app.domain.errors import AdapterParseError
from app.models import DataSource, UploadBatch
from app.models.tables import new_id
from app.services.validation import RawJDValidator
from app.services.versioning import VersioningService
from app.storage.base import ObjectStorage


class UploadService:
    def __init__(
        self,
        storage: ObjectStorage,
        *,
        max_uncompressed_bytes: int = 100 * 1024 * 1024,
        max_file_count: int = 100,
        max_errors: int = 100,
        chunk_size: int = 500,
    ) -> None:
        self.storage = storage
        self.max_uncompressed_bytes = max_uncompressed_bytes
        self.max_file_count = max_file_count
        self.max_errors = max_errors
        self.chunk_size = max(1, chunk_size)
        self.versioning = VersioningService()
        self.validator = RawJDValidator()

    async def stage_file(
        self,
        session: AsyncSession,
        source: DataSource,
        filename: str,
        fileobj: BinaryIO,
        file_size_bytes: int,
        file_sha256: str,
        content_type: str,
        dataset_metadata: dict[str, str] | None = None,
    ) -> UploadBatch:
        upload_id = new_id("upload")
        suffix = PurePosixPath(filename).suffix.lower().lstrip(".") or "bin"
        key = (
            f"raw-data/local_upload/{datetime.now(UTC):%Y/%m/%d}/{upload_id}/{file_sha256}.{suffix}"
        )
        previous = await session.scalar(
            select(UploadBatch)
            .where(UploadBatch.file_sha256 == file_sha256)
            .order_by(UploadBatch.created_at.asc())
        )
        uri = (
            previous.raw_payload_uri
            if previous is not None
            else await self.storage.put_fileobj(key, fileobj, content_type, sha256=file_sha256)
        )
        upload = UploadBatch(
            id=upload_id,
            source_id=source.id,
            filename=filename,
            raw_payload_uri=uri,
            file_sha256=file_sha256,
            file_size_bytes=file_size_bytes,
            dataset_metadata=dataset_metadata or {},
            status="queued",
        )
        session.add(upload)
        await session.flush()
        return upload

    async def import_bytes(
        self,
        session: AsyncSession,
        source: DataSource,
        filename: str,
        body: bytes,
        content_type: str,
        dataset_metadata: dict[str, str] | None = None,
    ) -> UploadBatch:
        adapter = FileImportAdapter(
            source_name=source.source_name,
            max_uncompressed_bytes=self.max_uncompressed_bytes,
            max_file_count=self.max_file_count,
        )
        upload_id = new_id("upload")
        digest = hashlib.sha256(body).hexdigest()
        suffix = PurePosixPath(filename).suffix.lower().lstrip(".") or "bin"
        key = f"raw-data/local_upload/{datetime.now(UTC):%Y/%m/%d}/{upload_id}/{digest}.{suffix}"
        previous = await session.scalar(
            select(UploadBatch)
            .where(UploadBatch.file_sha256 == digest)
            .order_by(UploadBatch.created_at.asc())
        )
        uri = (
            previous.raw_payload_uri
            if previous is not None
            else await self.storage.put_bytes(key, body, content_type)
        )
        upload = UploadBatch(
            id=upload_id,
            source_id=source.id,
            filename=filename,
            raw_payload_uri=uri,
            file_sha256=digest,
            dataset_metadata=dataset_metadata or {},
            status="processing",
            started_at=datetime.now(UTC),
        )
        session.add(upload)
        await session.flush()

        errors: list[dict[str, object]] = []
        accepted = rejected = total = 0
        operations = {"created": 0, "updated": 0, "duplicate": 0}
        for row_number, record in adapter.iter_records(filename, body):
            total += 1
            try:
                if isinstance(record, Exception):
                    raise record
                candidate = adapter.candidate_from_record(
                    record,
                    batch_id=upload.id,
                    raw_payload_uri=uri,
                    import_name=filename,
                    row_number=row_number,
                    dataset_id=digest,
                )
                if not candidate.business_fields.job_title:
                    raise ValueError("missing job title")
                candidate = self.validator.validate(candidate, content_type)
                persisted = await self.versioning.persist(session, source.id, candidate)
                accepted += 1
                operations[persisted.operation] += 1
            except (AdapterParseError, ValidationError, ValueError) as exc:
                rejected += 1
                if len(errors) < self.max_errors:
                    errors.append({"row": row_number, "error": str(exc)[:300]})
            if total % self.chunk_size == 0:
                await session.flush()

        upload.total_count = total
        upload.accepted_count = accepted
        upload.rejected_count = rejected
        upload.created_count = operations["created"]
        upload.updated_count = operations["updated"]
        upload.duplicate_count = operations["duplicate"]
        upload.errors = errors
        upload.status = "completed"
        upload.finished_at = datetime.now(UTC)
        await session.flush()
        return upload
