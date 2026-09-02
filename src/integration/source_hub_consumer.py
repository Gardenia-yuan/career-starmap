"""Redis Streams consumer that automatically normalizes Source Hub versions."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import socket
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx
from redis.asyncio import Redis, from_url

from src.integration.direct_jd_graph import DirectJDGraphMaterializer
from src.integration.normalized_jd_store import NormalizedJDStore
from src.integration.source_hub_cleaning import SourceHubCleaningBridge
from src.platform.graph_store import GraphPublicationStore

LOGGER = logging.getLogger("career_starmap.cleaning_consumer")


def _text(value: Any) -> str:
    if isinstance(value, bytes):
        return value.decode("utf-8", errors="replace")
    return str(value)


def _fields(value: Mapping[Any, Any]) -> dict[str, str]:
    return {_text(key): _text(item) for key, item in value.items()}


@dataclass(frozen=True)
class ConsumerSettings:
    redis_url: str = "redis://localhost:6379/0"
    stream: str = "jd.raw.events"
    group: str = "cleaning-trust-group"
    consumer_name: str = f"cleaning-{socket.gethostname()}"
    source_hub_url: str = "http://localhost:8002"
    block_ms: int = 5000
    batch_size: int = 20
    claim_idle_ms: int = 60_000
    max_attempts: int = 5

    @classmethod
    def from_environment(cls) -> ConsumerSettings:
        return cls(
            redis_url=os.getenv("CAREER_REDIS_URL", "redis://localhost:6379/0"),
            stream=os.getenv("CAREER_SOURCE_STREAM", "jd.raw.events"),
            group=os.getenv("CAREER_CLEANING_GROUP", "cleaning-trust-group"),
            consumer_name=os.getenv(
                "CAREER_CLEANING_CONSUMER_NAME", f"cleaning-{socket.gethostname()}"
            ),
            source_hub_url=os.getenv("CAREER_SOURCE_HUB_URL", "http://localhost:8002"),
            block_ms=max(100, int(os.getenv("CAREER_CLEANING_BLOCK_MS", "5000"))),
            batch_size=max(
                1, min(int(os.getenv("CAREER_CLEANING_BATCH_SIZE", "20")), 200)
            ),
            claim_idle_ms=max(
                1000, int(os.getenv("CAREER_CLEANING_CLAIM_IDLE_MS", "60000"))
            ),
            max_attempts=max(1, int(os.getenv("CAREER_CLEANING_MAX_ATTEMPTS", "5"))),
        )


class SourceHubClient:
    def __init__(
        self,
        base_url: str,
        *,
        timeout: float = 20,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        parsed = urlsplit(base_url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("CAREER_SOURCE_HUB_URL must be an HTTP(S) service URL")
        if parsed.username or parsed.password:
            raise ValueError("credentials are not allowed inside CAREER_SOURCE_HUB_URL")
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.client = client

    async def normalization_record(self, version_id: str) -> dict[str, Any]:
        owns_client = self.client is None
        client = self.client or httpx.AsyncClient(timeout=self.timeout)
        try:
            response = await client.get(
                f"{self.base_url}/api/v1/raw-job-versions/{version_id}/normalization-record"
            )
            response.raise_for_status()
            value = response.json()
            if not isinstance(value, dict) or not isinstance(
                value.get("candidate"), dict
            ):
                raise ValueError("Source Hub returned an invalid normalization record")
            return value
        finally:
            if owns_client:
                await client.aclose()


class CleaningStreamConsumer:
    def __init__(
        self,
        *,
        redis: Redis,
        store: NormalizedJDStore,
        bridge: SourceHubCleaningBridge,
        source_hub: SourceHubClient,
        settings: ConsumerSettings,
        graph_materializer: DirectJDGraphMaterializer | None = None,
    ) -> None:
        self.redis = redis
        self.store = store
        self.bridge = bridge
        self.source_hub = source_hub
        self.settings = settings
        self.graph_materializer = graph_materializer

    async def ensure_group(self) -> None:
        try:
            await self.redis.xgroup_create(
                self.settings.stream,
                self.settings.group,
                id="0",
                mkstream=True,
            )
        except Exception as exc:
            if "BUSYGROUP" not in str(exc):
                raise

    async def _ack(self, message_id: str) -> None:
        await self.redis.xack(self.settings.stream, self.settings.group, message_id)

    async def _process(self, message_id: str, raw_fields: Mapping[Any, Any]) -> str:
        fields = _fields(raw_fields)
        outbox_event_id = fields.get("outbox_event_id") or fields.get("event_id")
        if not outbox_event_id:
            await self._ack(message_id)
            return "malformed_acked"
        if self.store.is_terminal(outbox_event_id):
            await self._ack(message_id)
            return "idempotent_acked"

        raw_version_id: str | None = None
        raw_job_id: str | None = None
        source_name: str | None = None
        try:
            payload = json.loads(fields.get("payload") or "{}")
            if not isinstance(payload, dict):
                raise ValueError("event payload must be an object")
            event_type = fields.get("event_type") or str(
                payload.get("event_type") or ""
            )
            raw_version_id = str(payload.get("raw_jd_id") or "") or None
            raw_job_id = str(payload.get("raw_job_id") or "") or None
            source_name = str(payload.get("source_name") or "") or None
            if event_type != "cleaning.requested":
                reason = (
                    f"event type {event_type or 'unknown'} is not a cleaning request"
                )
                self.store.record_terminal(
                    outbox_event_id=outbox_event_id,
                    redis_message_id=message_id,
                    raw_job_version_id=raw_version_id,
                    raw_job_id=raw_job_id,
                    source_name=source_name,
                    status="ignored",
                    reason=reason,
                )
                await self._ack(message_id)
                return "ignored"
            if not raw_version_id:
                raise ValueError("cleaning.requested event is missing raw_jd_id")

            wrapper = await self.source_hub.normalization_record(raw_version_id)
            persisted = wrapper.get("persisted") or {}
            raw_job_id = str(persisted.get("raw_job_id") or raw_job_id or "")
            candidate = wrapper["candidate"]
            source_name = str(candidate.get("source_name") or source_name or "") or None
            result = self.bridge.normalize_batch([wrapper])
            if result["accepted_count"] == 1:
                record = result["records"][0]
                if self.graph_materializer is not None:
                    await self.graph_materializer.materialize(
                        raw_job_version_id=raw_version_id,
                        record=record,
                    )
                self.store.record_success(
                    outbox_event_id=outbox_event_id,
                    redis_message_id=message_id,
                    raw_job_version_id=raw_version_id,
                    raw_job_id=raw_job_id,
                    source_name=source_name,
                    record=record,
                )
                await self._ack(message_id)
                return "processed"
            rejection = result["rejected"][0] if result["rejected"] else {}
            self.store.record_terminal(
                outbox_event_id=outbox_event_id,
                redis_message_id=message_id,
                raw_job_version_id=raw_version_id,
                raw_job_id=raw_job_id,
                source_name=source_name,
                status="rejected",
                reason=str(
                    rejection.get("reason") or "cleaning rejected the candidate"
                ),
            )
            await self._ack(message_id)
            return "rejected"
        except Exception as exc:
            attempts = self.store.record_failure(
                outbox_event_id=outbox_event_id,
                redis_message_id=message_id,
                raw_job_version_id=raw_version_id,
                raw_job_id=raw_job_id,
                source_name=source_name,
                error_message=f"{type(exc).__name__}: {exc}",
            )
            LOGGER.warning(
                "cleaning message failed outbox_event_id=%s attempt=%s error_type=%s",
                outbox_event_id,
                attempts,
                type(exc).__name__,
            )
            if attempts >= self.settings.max_attempts:
                self.store.record_terminal(
                    outbox_event_id=outbox_event_id,
                    redis_message_id=message_id,
                    raw_job_version_id=raw_version_id,
                    raw_job_id=raw_job_id,
                    source_name=source_name,
                    status="dead_letter",
                    reason=f"{type(exc).__name__}: {exc}",
                )
                await self._ack(message_id)
                return "dead_letter"
            return "retrying"

    async def _new_messages(self) -> list[tuple[str, Mapping[Any, Any]]]:
        response = await self.redis.xreadgroup(
            self.settings.group,
            self.settings.consumer_name,
            {self.settings.stream: ">"},
            count=self.settings.batch_size,
            block=self.settings.block_ms,
        )
        messages: list[tuple[str, Mapping[Any, Any]]] = []
        for _, stream_messages in response or []:
            messages.extend(
                (_text(message_id), fields) for message_id, fields in stream_messages
            )
        return messages

    async def _claimed_messages(self) -> list[tuple[str, Mapping[Any, Any]]]:
        try:
            response = await self.redis.xautoclaim(
                self.settings.stream,
                self.settings.group,
                self.settings.consumer_name,
                min_idle_time=self.settings.claim_idle_ms,
                start_id="0-0",
                count=self.settings.batch_size,
            )
        except (AttributeError, NotImplementedError):
            return []
        entries = response[1] if response and len(response) > 1 else []
        return [(_text(message_id), fields) for message_id, fields in entries]

    async def consume_once(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        messages = await self._claimed_messages()
        if not messages:
            messages = await self._new_messages()
        for message_id, fields in messages:
            outcome = await self._process(message_id, fields)
            counts[outcome] = counts.get(outcome, 0) + 1
            self.store.heartbeat(
                self.settings.consumer_name,
                status="running",
                last_message_id=message_id,
            )
        if not messages:
            self.store.heartbeat(self.settings.consumer_name, status="idle")
        return counts

    async def run_forever(self) -> None:
        await self.ensure_group()
        self.store.heartbeat(self.settings.consumer_name, status="starting")
        while True:
            try:
                await self.consume_once()
            except asyncio.CancelledError:
                self.store.heartbeat(self.settings.consumer_name, status="stopped")
                raise
            except Exception as exc:
                LOGGER.error("consumer loop error error_type=%s", type(exc).__name__)
                self.store.heartbeat(
                    self.settings.consumer_name,
                    status="error",
                    last_error=f"{type(exc).__name__}: {exc}",
                )
                await asyncio.sleep(2)


async def main() -> None:
    logging.basicConfig(
        level=os.getenv("CAREER_CLEANING_LOG_LEVEL", "INFO"),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    settings = ConsumerSettings.from_environment()
    database = os.getenv("CAREER_NORMALIZED_JD_DB", "/data/runtime/normalized_jds.db")
    redis = from_url(settings.redis_url)
    consumer = CleaningStreamConsumer(
        redis=redis,
        store=NormalizedJDStore(database),
        bridge=SourceHubCleaningBridge(
            os.getenv("CAREER_DICTIONARY_VERSION", "production")
        ),
        source_hub=SourceHubClient(settings.source_hub_url),
        settings=settings,
        graph_materializer=DirectJDGraphMaterializer(
            graph_store=GraphPublicationStore(
                os.getenv("CAREER_GRAPH_DB", "/data/runtime/published_graph.db")
            ),
            kg_api_url=os.getenv("CAREER_KG_API_URL", ""),
            graph_import_token=os.getenv("CAREER_GRAPH_IMPORT_TOKEN", ""),
        ),
    )
    try:
        await consumer.run_forever()
    finally:
        await redis.aclose()


if __name__ == "__main__":
    asyncio.run(main())
