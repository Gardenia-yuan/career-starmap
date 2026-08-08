import hashlib
from datetime import UTC, datetime
from pathlib import PurePosixPath

from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.base import DiscoveredTarget
from app.adapters.trend_base import TrendSourceAdapter
from app.fetchers.base import Fetcher
from app.services.collection import CONTENT_EXTENSIONS
from app.services.trend_versioning import TrendVersioningService
from app.storage.base import ObjectStorage


class TrendCollectionService:
    def __init__(
        self,
        storage: ObjectStorage,
        fetchers: dict[str, Fetcher],
        versioning: TrendVersioningService | None = None,
    ) -> None:
        self.storage = storage
        self.fetchers = fetchers
        self.versioning = versioning or TrendVersioningService()

    async def process_target(
        self,
        session: AsyncSession,
        source_id: str,
        adapter: TrendSourceAdapter,
        target: DiscoveredTarget,
        batch_id: str,
    ):
        request = adapter.build_fetch_request(target)
        result = await self.fetchers[request.fetcher_type].fetch(request)
        media_type = (result.content_type or "application/octet-stream").split(";", 1)[0]
        extension = CONTENT_EXTENSIONS.get(
            media_type, PurePosixPath(request.url).suffix.lstrip(".") or "bin"
        )
        object_id = hashlib.sha256(result.body).hexdigest()
        now = datetime.now(UTC)
        key = (
            f"raw-data/trend-signals/{adapter.source_name}/{now:%Y/%m/%d}/"
            f"{batch_id}/{object_id}.{extension}"
        )
        uri = await self.storage.put_bytes(key, result.body, media_type)
        candidate = await adapter.transform(target, result, batch_id, uri)
        return await self.versioning.persist(session, source_id, candidate)
