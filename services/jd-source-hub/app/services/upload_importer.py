from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.adapters.file_import import FileImportAdapter, ImportValue
from app.domain.errors import AdapterParseError
from app.models import DataSource, UploadBatch
from app.services.validation import RawJDValidator
from app.services.versioning import VersioningService


class UploadImporter:
    def __init__(self, chunk_size: int = 500, max_errors: int = 100) -> None:
        self.chunk_size = max(1, chunk_size)
        self.max_errors = max(1, max_errors)
        self.versioning = VersioningService()
        self.validator = RawJDValidator()

    async def import_path(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        upload_id: str,
        path: Path,
    ) -> dict[str, int | str]:
        async with session_factory() as session:
            upload = await session.get(UploadBatch, upload_id, with_for_update=True)
            if upload is None:
                raise KeyError(upload_id)
            if upload.status == "completed":
                return self._result(upload)
            upload.status = "processing"
            upload.started_at = upload.started_at or datetime.now(UTC)
            upload.finished_at = None
            upload.error_summary = None
            upload.attempt_count += 1
            start_after = upload.processed_count
            filename = upload.filename
            await session.commit()

        adapter = FileImportAdapter(source_name="local_upload")
        chunk: list[tuple[int, ImportValue]] = []
        for item in adapter.iter_records_path(filename, path, start_after=start_after):
            chunk.append(item)
            if len(chunk) >= self.chunk_size:
                await self._process_chunk(session_factory, upload_id, chunk)
                chunk = []
        if chunk:
            await self._process_chunk(session_factory, upload_id, chunk)

        async with session_factory() as session:
            upload = await session.get(UploadBatch, upload_id, with_for_update=True)
            if upload is None:
                raise KeyError(upload_id)
            upload.status = "completed"
            upload.finished_at = datetime.now(UTC)
            upload.total_count = upload.processed_count
            await session.commit()
            return self._result(upload)

    async def _process_chunk(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        upload_id: str,
        chunk: Sequence[tuple[int, ImportValue]],
    ) -> None:
        async with session_factory() as session:
            upload = await session.get(UploadBatch, upload_id, with_for_update=True)
            if upload is None:
                raise KeyError(upload_id)
            source = await session.get(DataSource, upload.source_id)
            if source is None:
                raise KeyError(upload.source_id)
            adapter = FileImportAdapter(source_name=source.source_name)
            operations = {"created": 0, "updated": 0, "duplicate": 0}
            accepted = rejected = 0
            new_errors: list[dict[str, Any]] = []
            content_type = (
                "application/x-ndjson"
                if Path(upload.filename).suffix.lower() == ".jsonl"
                else "text/csv"
            )
            for row_number, record in chunk:
                try:
                    if isinstance(record, Exception):
                        raise record
                    candidate = adapter.candidate_from_record(
                        record,
                        batch_id=upload.id,
                        raw_payload_uri=upload.raw_payload_uri,
                        import_name=upload.filename,
                        row_number=row_number,
                        dataset_id=upload.file_sha256,
                    )
                    if not candidate.business_fields.job_title:
                        raise ValueError("missing job title")
                    candidate = self.validator.validate(candidate, content_type)
                    persisted = await self.versioning.persist(session, source.id, candidate)
                    accepted += 1
                    operations[persisted.operation] += 1
                except (AdapterParseError, ValidationError, ValueError) as exc:
                    rejected += 1
                    if len(upload.errors) + len(new_errors) < self.max_errors:
                        new_errors.append({"row": row_number, "error": str(exc)[:300]})
            upload.processed_count += len(chunk)
            upload.total_count = upload.processed_count
            upload.accepted_count += accepted
            upload.rejected_count += rejected
            upload.created_count += operations["created"]
            upload.updated_count += operations["updated"]
            upload.duplicate_count += operations["duplicate"]
            upload.errors = [*upload.errors, *new_errors]
            await session.commit()

    @staticmethod
    def _result(upload: UploadBatch) -> dict[str, int | str]:
        return {
            "status": upload.status,
            "processed_count": upload.processed_count,
            "accepted_count": upload.accepted_count,
            "rejected_count": upload.rejected_count,
        }
