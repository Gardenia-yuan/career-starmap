import hashlib
import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters.base import DiscoveredTarget, SourceAdapter
from app.adapters.lever import LeverAdapter
from app.config.job_families import load_job_family_catalog
from app.core.config import get_settings
from app.fetchers.base import Fetcher
from app.models import CrawlBatch, CrawlTask, DataSource
from app.services.checkpoints import CheckpointValue, SourceCheckpointService
from app.storage.base import ObjectStorage


@dataclass(frozen=True)
class DiscoveryResult:
    task_ids: list[str]
    discovered_count: int
    complete: bool
    raw_payload_uri: str | None = None


def _target_text(target: DiscoveredTarget) -> tuple[str, str]:
    summary = target.metadata.get("summary")
    if not isinstance(summary, dict):
        return str(target.metadata.get("listing_title") or ""), ""
    title = str(summary.get("title") or summary.get("text") or summary.get("name") or "")
    description = " ".join(
        str(summary.get(key) or "")
        for key in ("description", "descriptionPlain", "content", "additional")
    )
    return title, description


def _terms(config: dict[str, Any], key: str) -> list[str]:
    values = config.get(key, [])
    if not isinstance(values, list):
        return []
    return [str(value).strip().casefold() for value in values[:100] if str(value).strip()]


def _term_matches(term: str, text: str) -> bool:
    if term.isascii() and term.isalnum() and len(term) <= 3:
        return re.search(rf"(?<![a-z0-9]){re.escape(term)}(?![a-z0-9])", text) is not None
    return term in text


def apply_discovery_policy(
    targets: list[DiscoveredTarget], config: dict[str, Any]
) -> list[DiscoveredTarget]:
    allowed_families = config.get("job_families")
    include_terms = _terms(config, "discovery_include_terms")
    exclude_terms = _terms(config, "discovery_exclude_terms")
    catalog = load_job_family_catalog(str(get_settings().job_family_catalog_path))
    selected: list[DiscoveredTarget] = []
    for target in targets:
        title, description = _target_text(target)
        text = f"{title} {description}".casefold()
        if isinstance(allowed_families, list):
            matched = set(catalog.match(title, description))
            if not matched.intersection(str(value) for value in allowed_families):
                continue
        if include_terms and not any(_term_matches(term, text) for term in include_terms):
            continue
        if exclude_terms and any(_term_matches(term, text) for term in exclude_terms):
            continue
        selected.append(target)
    try:
        limit = max(1, min(int(config.get("max_targets_per_run", 2000)), 5000))
    except (TypeError, ValueError):
        limit = 2000
    return selected[:limit]


class DiscoveryCoordinator:
    def __init__(self, storage: ObjectStorage) -> None:
        self.storage = storage
        self.checkpoints = SourceCheckpointService()

    async def _store_listing(
        self, source: DataSource, batch: CrawlBatch, body: bytes, content_type: str | None
    ) -> str:
        digest = hashlib.sha256(body).hexdigest()
        now = datetime.now(UTC)
        key = f"raw-data/{source.source_name}/{now:%Y/%m/%d}/{batch.id}/listing-{digest}.json"
        return await self.storage.put_bytes(key, body, content_type or "application/json")

    async def _add_tasks(
        self,
        session: AsyncSession,
        source: DataSource,
        batch: CrawlBatch,
        targets: list[DiscoveredTarget],
        *,
        max_retries: int,
        listing_uri: str,
        embedded: bool,
    ) -> list[str]:
        ids: list[str] = []
        for target in targets:
            identity = target.source_job_id or target.target
            key = hashlib.sha256(f"{batch.id}:{identity}".encode()).hexdigest()
            existing = await session.scalar(
                select(CrawlTask.id).where(CrawlTask.idempotency_key == key)
            )
            if existing:
                continue
            metadata = {"source_job_id": target.source_job_id, **target.metadata}
            if embedded:
                metadata["embedded_record"] = target.metadata.get("summary")
                metadata["listing_raw_payload_uri"] = listing_uri
            task = CrawlTask(
                batch_id=batch.id,
                source_id=source.id,
                target=target.target,
                idempotency_key=key,
                max_retries=max_retries,
                task_metadata=metadata,
            )
            session.add(task)
            await session.flush()
            ids.append(task.id)
        return ids

    async def discover_and_persist(
        self,
        session: AsyncSession,
        source: DataSource,
        batch: CrawlBatch,
        adapter: SourceAdapter,
        fetcher: Fetcher,
        *,
        max_retries: int = 3,
    ) -> DiscoveryResult:
        checkpoint = await self.checkpoints.get(session, source.id, "listing_pagination")
        cursor = checkpoint.cursor_data if checkpoint else {}
        same_batch = cursor.get("batch_id") == batch.id
        if same_batch and cursor.get("complete"):
            count = int(
                await session.scalar(
                    select(func.count())
                    .select_from(CrawlTask)
                    .where(CrawlTask.batch_id == batch.id)
                )
                or 0
            )
            return DiscoveryResult([], count, True)
        offset = int(cursor.get("offset", 0)) if same_batch else 0
        page_size = max(1, min(int(source.config.get("page_size", 100)), 100))
        all_task_ids: list[str] = []
        latest_uri: str | None = None
        complete = False
        while True:
            request = (
                adapter.build_discovery_page_request(offset=offset, limit=page_size)
                if isinstance(adapter, LeverAdapter)
                else adapter.build_discovery_request(source.base_url or "")
            )
            result = await fetcher.fetch(request)
            latest_uri = await self._store_listing(source, batch, result.body, result.content_type)
            data = json.loads(result.body)
            context = {"discovery_data": data}
            discovered = await adapter.discover(context)
            selected = apply_discovery_policy(discovered, source.config)
            task_ids = await self._add_tasks(
                session,
                source,
                batch,
                selected,
                max_retries=max_retries,
                listing_uri=latest_uri,
                embedded=source.adapter_name.lower() in {"ashby", "ashbyadapter"},
            )
            all_task_ids.extend(task_ids)
            raw_count = len(data) if isinstance(data, list) else len(data.get("jobs", []))
            if isinstance(adapter, LeverAdapter):
                offset += raw_count
                complete = raw_count < page_size
            else:
                complete = True
            batch.discovered_count = int(
                await session.scalar(
                    select(func.count())
                    .select_from(CrawlTask)
                    .where(CrawlTask.batch_id == batch.id)
                )
                or 0
            )
            batch.discovery_complete = complete
            await self.checkpoints.save(
                session,
                source.id,
                "listing_pagination",
                CheckpointValue(
                    cursor_data={"batch_id": batch.id, "offset": offset, "complete": complete}
                ),
            )
            await session.commit()
            if complete:
                break
        persisted_ids = list(
            (
                await session.scalars(
                    select(CrawlTask.id)
                    .where(CrawlTask.batch_id == batch.id)
                    .order_by(CrawlTask.id)
                )
            ).all()
        )
        return DiscoveryResult(persisted_ids, batch.discovered_count, complete, latest_uri)
