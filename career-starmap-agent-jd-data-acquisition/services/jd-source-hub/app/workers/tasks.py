import asyncio
import hashlib
import json
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

from redis.asyncio import from_url
from sqlalchemy import or_, select

from app.adapters.base import DiscoveredTarget, FetchResult, SourceAdapter
from app.adapters.factory import build_adapter, build_trend_adapter
from app.adapters.trend_base import TrendSourceAdapter
from app.core.config import get_settings
from app.core.database import SessionFactory
from app.domain.errors import (
    AcquisitionError,
    AdapterParseError,
    SourceAlreadyRunningError,
    SourceDisabledError,
)
from app.fetchers import BrowserFetcher, FileFetcher, HTTPFetcher, ScraplingFetcher
from app.fetchers.base import Fetcher
from app.models import (
    CrawlBatch,
    CrawlTask,
    DataSource,
    DeadLetter,
    ParserDiagnostic,
    UploadBatch,
)
from app.services.batch_finalizer import BatchFinalizer
from app.services.collection import CollectionService
from app.services.discovery import DiscoveryCoordinator, apply_discovery_policy
from app.services.distributed_limiter import DistributedRateLimiter
from app.services.outbox import RedisStreamPublisher
from app.services.redis_lease import RedisLease
from app.services.source_lock import RedisSourceLock
from app.services.trend_collection import TrendCollectionService
from app.services.upload_importer import UploadImporter
from app.storage.factory import build_object_storage
from app.workers.celery_app import celery_app

_worker_loop: asyncio.AbstractEventLoop | None = None
_worker_loop_pid: int | None = None


def run_async(coro: Any) -> Any:
    global _worker_loop, _worker_loop_pid
    pid = os.getpid()
    if _worker_loop is None or _worker_loop.is_closed() or _worker_loop_pid != pid:
        _worker_loop = asyncio.new_event_loop()
        _worker_loop_pid = pid
        asyncio.set_event_loop(_worker_loop)
    return _worker_loop.run_until_complete(coro)


@celery_app.task(
    name="import_upload",
    acks_late=True,
    reject_on_worker_lost=True,
)
def import_upload(upload_id: str) -> dict[str, int | str]:
    return run_async(_import_upload(upload_id))


async def _import_upload(upload_id: str) -> dict[str, int | str]:
    settings = get_settings()
    redis = from_url(settings.redis_url)
    try:
        async with RedisLease(redis, "upload").acquire(upload_id):
            async with SessionFactory() as session:
                upload = await session.get(UploadBatch, upload_id)
                if upload is None:
                    raise KeyError(upload_id)
                raw_payload_uri = upload.raw_payload_uri
                suffix = Path(upload.filename).suffix.lower()
            storage = build_object_storage(settings)
            with tempfile.TemporaryDirectory(prefix="jd-upload-") as directory:
                destination = Path(directory) / f"payload{suffix}"
                await storage.download_to_path(
                    raw_payload_uri,
                    destination,
                    chunk_size=settings.upload_stream_chunk_bytes,
                )
                return await UploadImporter(chunk_size=settings.upload_chunk_size).import_path(
                    SessionFactory, upload_id, destination
                )
    except SourceAlreadyRunningError:
        return {
            "status": "already_running",
            "processed_count": 0,
            "accepted_count": 0,
            "rejected_count": 0,
        }
    except Exception as exc:
        async with SessionFactory() as session:
            upload = await session.get(UploadBatch, upload_id)
            if upload is not None:
                upload.status = "failed"
                upload.error_summary = f"upload import failed: {type(exc).__name__}"
                upload.finished_at = datetime.now(UTC)
                await session.commit()
        raise
    finally:
        await redis.aclose()


def build_http_fetcher(source: DataSource, settings: Any | None = None) -> HTTPFetcher:
    settings = settings or get_settings()
    source_id = str(getattr(source, "id", ""))
    limiter = DistributedRateLimiter(from_url(settings.redis_url)) if source_id else None
    return HTTPFetcher(
        timeout=settings.default_request_timeout,
        max_response_bytes=settings.default_max_response_bytes,
        rate_limit_per_minute=source.rate_limit_per_minute,
        max_concurrency=source.max_concurrency,
        max_retries=settings.default_max_retries,
        limiter=limiter,
        source_id=source_id,
    )


def embedded_fetch_result(
    task_metadata: dict[str, Any], target: str
) -> tuple[FetchResult | None, str | None]:
    record = task_metadata.get("embedded_record")
    uri = task_metadata.get("listing_raw_payload_uri")
    if not isinstance(record, dict) or not isinstance(uri, str) or not uri:
        return None, None
    return (
        FetchResult(
            target=target,
            status_code=200,
            content_type="application/json",
            body=json.dumps(record, ensure_ascii=False).encode(),
            final_url=target,
            metadata={"embedded": True},
        ),
        uri,
    )


@celery_app.task(name="run_source_batch")
def run_source_batch(source_id: str) -> dict[str, str]:
    return run_async(_run_source_batch(source_id))


@celery_app.task(name="schedule_due_sources")
def schedule_due_sources() -> dict[str, str]:
    return run_async(_schedule_due_sources())


async def _schedule_due_sources() -> dict[str, str]:
    now = datetime.now(UTC)
    async with SessionFactory() as session:
        sources = list(
            (await session.scalars(select(DataSource).where(DataSource.enabled.is_(True)))).all()
        )
        queued: list[str] = []
        for source in sources:
            last_run = source.last_success_at or source.last_failure_at
            due = (
                last_run is None
                or (now - last_run).total_seconds() >= source.crawl_interval_seconds
            )
            active = await session.scalar(
                select(CrawlBatch.id).where(
                    CrawlBatch.source_id == source.id,
                    CrawlBatch.status.in_(["queued", "running"]),
                )
            )
            if due and not active:
                run_source_batch.delay(source.id)
                queued.append(source.id)
        return {"status": "success", "queued": str(len(queued))}


async def _run_source_batch(source_id: str) -> dict[str, str]:
    redis = from_url(get_settings().redis_url)
    try:
        async with RedisSourceLock(redis).acquire(source_id):
            async with SessionFactory() as session:
                source = await session.get(DataSource, source_id)
                if not source:
                    raise KeyError(source_id)
                if not source.enabled:
                    raise SourceDisabledError(source.source_name)
                active = await session.scalar(
                    select(CrawlBatch)
                    .where(
                        CrawlBatch.source_id == source.id,
                        CrawlBatch.status.in_(["queued", "running"]),
                    )
                    .with_for_update()
                )
                if active:
                    return {"status": "already_queued", "batch_id": active.id}
                batch = CrawlBatch(
                    source_id=source.id, status="running", started_at=datetime.now(UTC)
                )
                session.add(batch)
                await session.commit()
                await session.refresh(batch)
                return await _discover_source_targets(batch.id)
    finally:
        await redis.aclose()


@celery_app.task(name="discover_source_targets")
def discover_source_targets(batch_id: str) -> dict[str, str]:
    return run_async(_discover_source_targets(batch_id))


async def _discover_source_targets(batch_id: str) -> dict[str, str]:
    settings = get_settings()
    async with SessionFactory() as session:
        batch = await session.get(CrawlBatch, batch_id)
        if not batch:
            raise KeyError(batch_id)
        source = await session.get(DataSource, batch.source_id)
        if not source:
            raise KeyError(batch.source_id)
        adapter = (
            build_trend_adapter(
                source.source_name, source.adapter_name, source.base_url, source.config
            )
            if source.data_kind == "trend_signal"
            else build_adapter(
                source.source_name, source.adapter_name, source.base_url, source.config
            )
        )
        if source.data_kind == "jd" and source.adapter_name.lower() in {
            "greenhouse",
            "greenhouseadapter",
            "lever",
            "leveradapter",
            "ashby",
            "ashbyadapter",
        }:
            http_fetcher = build_http_fetcher(source, settings)
            batch.status = "running"
            try:
                coordinator = DiscoveryCoordinator(build_object_storage(settings))
                result = await coordinator.discover_and_persist(
                    session,
                    source,
                    batch,
                    cast(SourceAdapter, adapter),
                    http_fetcher,
                    max_retries=settings.default_max_retries,
                )
            except Exception as exc:
                await session.rollback()
                batch = await session.get(CrawlBatch, batch_id)
                source = await session.get(DataSource, batch.source_id) if batch else None
                if batch is not None:
                    batch.status = "failed"
                    batch.finished_at = datetime.now(UTC)
                    batch.error_summary = str(exc)[:1000]
                if source is not None:
                    source.last_failure_at = datetime.now(UTC)
                    source.consecutive_failure_count += 1
                    source.health_status = "failing"
                await session.commit()
                return {"status": "failed", "batch_id": batch_id, "discovered_count": "0"}
            for task_id in result.task_ids:
                fetch_and_process_target.delay(task_id)
            if not result.task_ids:
                finalize_batch.delay(batch.id)
            return {
                "status": "queued",
                "batch_id": batch.id,
                "discovered_count": str(result.discovered_count),
            }
        context: dict[str, Any] = dict(source.config)
        if (
            adapter.fetcher_type in {"http", "browser", "scrapling"}
            and source.base_url
            and not context.get("urls")
        ):
            fetcher: Fetcher
            if adapter.fetcher_type == "browser":
                fetcher = BrowserFetcher()
            elif adapter.fetcher_type == "scrapling":
                fetcher = ScraplingFetcher(
                    rate_limit_per_minute=source.rate_limit_per_minute,
                    max_concurrency=source.max_concurrency,
                )
            else:
                fetcher = build_http_fetcher(source, settings)
            discovery_request = adapter.build_discovery_request(source.base_url)
            discovery_request.metadata = {
                **discovery_request.metadata,
                "robots_policy": source.robots_policy,
            }
            listing = await fetcher.fetch(discovery_request)
            if "json" in (listing.content_type or ""):
                context["discovery_data"] = json.loads(listing.body)
            elif any(value in (listing.content_type or "") for value in ("xml", "atom")):
                context["xml"] = listing.body
            else:
                context.update(
                    html=listing.body.decode(errors="replace"),
                    url=listing.final_url or source.base_url,
                )
        targets = apply_discovery_policy(await adapter.discover(context), source.config)
        task_ids: list[str] = []
        for target in targets:
            key = hashlib.sha256(f"{batch.id}:{target.target}".encode()).hexdigest()
            task = CrawlTask(
                batch_id=batch.id,
                source_id=source.id,
                target=target.target,
                idempotency_key=key,
                max_retries=settings.default_max_retries,
                task_metadata={"source_job_id": target.source_job_id, **target.metadata},
            )
            session.add(task)
            await session.flush()
            task_ids.append(task.id)
        batch.discovered_count = len(targets)
        await session.commit()
        if task_ids:
            for task_id in task_ids:
                fetch_and_process_target.delay(task_id)
        else:
            finalize_batch.delay(batch.id)
        return {"status": "queued", "batch_id": batch.id, "discovered_count": str(len(targets))}


@celery_app.task(name="fetch_and_process_target")
def fetch_and_process_target(task_id: str) -> dict[str, str]:
    return run_async(_fetch_and_process_target(task_id))


async def _fetch_and_process_target(task_id: str) -> dict[str, str]:
    settings = get_settings()
    async with SessionFactory() as session:
        task = await session.get(CrawlTask, task_id)
        if not task:
            raise KeyError(task_id)
        if task.status in {"created", "updated", "duplicate", "success"}:
            return {"status": task.status, "task_id": task.id}
        source = await session.get(DataSource, task.source_id)
        if not source:
            raise KeyError(task.source_id)
        task.status, task.started_at = "running", datetime.now(UTC)
        await session.commit()
        adapter = (
            build_trend_adapter(
                source.source_name, source.adapter_name, source.base_url, source.config
            )
            if source.data_kind == "trend_signal"
            else build_adapter(
                source.source_name, source.adapter_name, source.base_url, source.config
            )
        )
        fetchers = {
            "http": build_http_fetcher(source, settings),
            "browser": BrowserFetcher(),
            "scrapling": ScraplingFetcher(
                rate_limit_per_minute=source.rate_limit_per_minute,
                max_concurrency=source.max_concurrency,
            ),
            "file": FileFetcher(Path(source.config.get("allowed_root", "."))),
        }
        target = DiscoveredTarget(
            target=task.target,
            source_job_id=task.task_metadata.get("source_job_id"),
            metadata={"robots_policy": source.robots_policy, **task.task_metadata},
        )
        embedded_result, embedded_uri = embedded_fetch_result(task.task_metadata, task.target)
        try:
            async with session.begin():
                if source.data_kind == "trend_signal":
                    trend_service = TrendCollectionService(build_object_storage(settings), fetchers)
                    result = await trend_service.process_target(
                        session,
                        source.id,
                        cast(TrendSourceAdapter, adapter),
                        target,
                        task.batch_id,
                    )
                else:
                    jd_service = CollectionService(build_object_storage(settings), fetchers)
                    if embedded_result is not None and embedded_uri is not None:
                        result = await jd_service.process_embedded_target(
                            session,
                            source.id,
                            cast(SourceAdapter, adapter),
                            target,
                            task.batch_id,
                            embedded_result,
                            embedded_uri,
                        )
                    else:
                        result = await jd_service.process_target(
                            session,
                            source.id,
                            cast(SourceAdapter, adapter),
                            target,
                            task.batch_id,
                        )
                task.status, task.finished_at = result.operation, datetime.now(UTC)
            finalize_batch.delay(task.batch_id)
            return {"status": task.status, "task_id": task.id}
        except Exception as exc:
            await session.rollback()
            task = await session.get(CrawlTask, task_id)
            assert task is not None
            task.status = (
                "blocked" if isinstance(exc, AcquisitionError) and not exc.retryable else "failed"
            )
            task.error_code, task.error_message = (
                getattr(exc, "code", "internal_error"),
                str(exc)[:1000],
            )
            task.finished_at = datetime.now(UTC)
            session.add(
                DeadLetter(
                    task_id=task.id,
                    batch_id=task.batch_id,
                    source_id=task.source_id,
                    target=task.target,
                    operation="fetch_and_process",
                    error_code=task.error_code,
                    error_message=task.error_message,
                    retry_count=task.retry_count,
                    max_retries=task.max_retries,
                )
            )
            if isinstance(exc, AdapterParseError):
                session.add(
                    ParserDiagnostic(
                        source_id=task.source_id,
                        batch_id=task.batch_id,
                        target=task.target,
                        adapter_name=source.adapter_name,
                        adapter_version=source.adapter_version,
                        diagnostic_type="adapter_parse_error",
                        safe_details={"error_type": type(exc).__name__},
                    )
                )
            await session.commit()
            finalize_batch.delay(task.batch_id)
            return {"status": task.status, "task_id": task.id}


@celery_app.task(name="finalize_batch")
def finalize_batch(batch_id: str) -> dict[str, str]:
    return run_async(_finalize_batch(batch_id))


async def _finalize_batch(batch_id: str) -> dict[str, str]:
    async with SessionFactory() as session:
        batch = await BatchFinalizer().finalize(session, batch_id)
        await session.commit()
        return {"status": batch.status, "batch_id": batch.id}


@celery_app.task(name="publish_outbox_events")
def publish_outbox_events() -> dict[str, str]:
    return run_async(_publish_outbox_events())


async def _publish_outbox_events() -> dict[str, str]:
    settings = get_settings()
    redis = from_url(settings.redis_url)
    try:
        async with SessionFactory() as session:
            publisher = RedisStreamPublisher(
                redis,
                settings.redis_event_stream,
                settings.redis_cleaning_consumer_group,
            )
            await publisher.ensure_cleaning_group()
            await publisher.ensure_groups(
                {
                    settings.redis_jd_collected_stream: settings.redis_jd_consumer_group,
                    settings.redis_trend_signal_stream: settings.redis_trend_consumer_group,
                }
            )
            count = await publisher.publish_pending(session)
            await session.commit()
            return {"status": "success", "published": str(count)}
    finally:
        await redis.aclose()


@celery_app.task(name="retry_dead_letters")
def retry_dead_letters() -> dict[str, str]:
    return run_async(_retry_dead_letters())


async def _retry_dead_letters() -> dict[str, str]:
    now = datetime.now(UTC)
    async with SessionFactory() as session:
        letters = list(
            (
                await session.scalars(
                    select(DeadLetter).where(
                        DeadLetter.status == "pending",
                        DeadLetter.retry_count < DeadLetter.max_retries,
                        or_(DeadLetter.next_retry_at.is_(None), DeadLetter.next_retry_at <= now),
                    )
                )
            ).all()
        )
        task_ids: list[str] = []
        for letter in letters:
            task = await session.get(CrawlTask, letter.task_id) if letter.task_id else None
            if task:
                task.status = "queued"
                task.retry_count += 1
                task.error_code = task.error_message = None
                letter.status = "retrying"
                letter.retry_count += 1
                task_ids.append(task.id)
        await session.commit()
        for task_id in task_ids:
            fetch_and_process_target.delay(task_id)
        return {"status": "success", "queued": str(len(task_ids))}
