import hashlib
from datetime import UTC, datetime
from pathlib import PurePosixPath

from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.base import DiscoveredTarget, FetchResult, SourceAdapter
from app.fetchers.base import Fetcher
from app.services.validation import RawJDValidator
from app.services.versioning import VersioningService
from app.storage.base import ObjectStorage

CONTENT_EXTENSIONS = {
    "application/json": "json",
    "text/html": "html",
    "application/pdf": "pdf",
    "text/csv": "csv",
}


class CollectionService:
    def __init__(
        self,
        storage: ObjectStorage,
        fetchers: dict[str, Fetcher],
        validator: RawJDValidator | None = None,
        versioning: VersioningService | None = None,
    ) -> None:
        self.storage, self.fetchers = storage, fetchers
        self.validator, self.versioning = (
            validator or RawJDValidator(),
            versioning or VersioningService(),
        )

    async def process_target(
        self,
        session: AsyncSession,
        source_id: str,
        adapter: SourceAdapter,
        target: DiscoveredTarget,
        batch_id: str,
    ):
        request = adapter.build_fetch_request(target)
        result = await self.fetchers[request.fetcher_type].fetch(request)
        media_type = (result.content_type or "application/octet-stream").split(";", 1)[0]
        extension = CONTENT_EXTENSIONS.get(
            media_type, PurePosixPath(request.url).suffix.lstrip(".") or "bin"
        )
        now = datetime.now(UTC)
        object_id = hashlib.sha256(result.body).hexdigest()
        key = f"raw-data/{adapter.source_name}/{now:%Y/%m/%d}/{batch_id}/{object_id}.{extension}"
        uri = await self.storage.put_bytes(key, result.body, media_type)
        candidate = await adapter.transform(target, result, batch_id, uri)
        candidate = self.validator.validate(candidate, media_type)
        return await self.versioning.persist(session, source_id, candidate)

    async def process_embedded_target(
        self,
        session: AsyncSession,
        source_id: str,
        adapter: SourceAdapter,
        target: DiscoveredTarget,
        batch_id: str,
        result: FetchResult,
        raw_payload_uri: str,
    ):
        media_type = (result.content_type or "application/json").split(";", 1)[0]
        candidate = await adapter.transform(target, result, batch_id, raw_payload_uri)
        candidate = self.validator.validate(candidate, media_type)
        return await self.versioning.persist(session, source_id, candidate)
