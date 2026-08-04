import hashlib
from datetime import UTC, datetime
from pathlib import PurePosixPath

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.file_import import FileImportAdapter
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
    ) -> None:
        self.storage = storage
        self.max_uncompressed_bytes = max_uncompressed_bytes
        self.max_file_count = max_file_count
        self.max_errors = max_errors
        self.versioning = VersioningService()
        self.validator = RawJDValidator()

    async def import_bytes(
        self,
        session: AsyncSession,
        source: DataSource,
        filename: str,
        body: bytes,
        content_type: str,
    ) -> UploadBatch:
        adapter = FileImportAdapter(
            source_name=source.source_name,
            max_uncompressed_bytes=self.max_uncompressed_bytes,
            max_file_count=self.max_file_count,
        )
        records = adapter.parse_records(filename, body)
        upload_id = new_id("upload")
        digest = hashlib.sha256(body).hexdigest()
        suffix = PurePosixPath(filename).suffix.lower().lstrip(".") or "bin"
        key = f"raw-data/local_upload/{datetime.now(UTC):%Y/%m/%d}/{upload_id}/{digest}.{suffix}"
        uri = await self.storage.put_bytes(key, body, content_type)
        upload = UploadBatch(
            id=upload_id,
            source_id=source.id,
            filename=filename,
            raw_payload_uri=uri,
            status="processing",
            total_count=len(records),
            started_at=datetime.now(UTC),
        )
        session.add(upload)
        await session.flush()

        errors: list[dict[str, object]] = []
        accepted = 0
        for index, record in enumerate(records, start=2):
            try:
                candidate = adapter.candidate_from_record(
                    record,
                    batch_id=upload.id,
                    raw_payload_uri=uri,
                    import_name=filename,
                )
                if not candidate.business_fields.job_title:
                    raise ValueError("missing job title")
                candidate = self.validator.validate(candidate, content_type)
                await self.versioning.persist(session, source.id, candidate)
                accepted += 1
            except (ValidationError, ValueError) as exc:
                if len(errors) < self.max_errors:
                    errors.append({"row": index, "error": str(exc)[:300]})

        upload.accepted_count = accepted
        upload.rejected_count = len(records) - accepted
        upload.errors = errors
        upload.status = "completed"
        upload.finished_at = datetime.now(UTC)
        await session.flush()
        return upload
