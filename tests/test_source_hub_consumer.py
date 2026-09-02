from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import httpx
from fastapi.testclient import TestClient

from src.integration.normalized_jd_store import NormalizedJDStore
from src.integration.source_hub_cleaning import SourceHubCleaningBridge
from src.integration.source_hub_consumer import (
    CleaningStreamConsumer,
    ConsumerSettings,
)
from src.platform import api


def wrapper(title: str = "物联网开发工程师") -> dict[str, Any]:
    return {
        "candidate": {
            "source_name": "public-source",
            "source_type": "api",
            "source_job_id": "job-1",
            "source_url": "https://example.test/jobs/1",
            "fetched_at": "2026-07-30T00:00:00+00:00",
            "fetch_status": "success",
            "title_raw": title,
            "company_raw": "示例科技",
            "location_raw": "北京",
            "publish_time_raw": "2026-07-29",
            "full_text": "负责 MQTT 设备接入、KubeEdge 边缘计算和 Python 服务开发。",
            "structured_data": {},
            "raw_payload_uri": "local://raw/page.html",
            "identity_hash": "identity-1",
            "content_hash": "content-1",
        },
        "persisted": {"raw_job_id": "raw-1", "version_id": "version-1"},
    }


class FakeRedis:
    def __init__(self) -> None:
        self.acked: list[str] = []

    async def xack(self, stream: str, group: str, message_id: str) -> None:
        del stream, group
        self.acked.append(message_id)


class FakeSourceHub:
    def __init__(self, value: dict[str, Any] | Exception) -> None:
        self.value = value
        self.calls = 0

    async def normalization_record(self, version_id: str) -> dict[str, Any]:
        self.calls += 1
        if isinstance(self.value, Exception):
            raise self.value
        assert version_id == "version-1"
        return self.value


class FakeGraphMaterializer:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.calls: list[tuple[str, dict[str, Any]]] = []

    async def materialize(
        self, *, raw_job_version_id: str, record: dict[str, Any]
    ) -> dict[str, Any]:
        self.calls.append((raw_job_version_id, record))
        if self.error is not None:
            raise self.error
        return {"created": True}


def event_fields(event_id: str = "outbox-1") -> dict[str, str]:
    return {
        "outbox_event_id": event_id,
        "event_type": "cleaning.requested",
        "payload": json.dumps(
            {
                "event_type": "cleaning.requested",
                "raw_jd_id": "version-1",
                "raw_job_id": "raw-1",
                "source_name": "public-source",
            }
        ),
    }


class SourceHubConsumerTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self.directory = tempfile.TemporaryDirectory()
        self.store = NormalizedJDStore(Path(self.directory.name) / "normalized.db")
        self.redis = FakeRedis()

    def tearDown(self) -> None:
        self.directory.cleanup()

    def consumer(
        self,
        source_hub: FakeSourceHub,
        *,
        max_attempts: int = 2,
        graph_materializer: FakeGraphMaterializer | None = None,
    ) -> CleaningStreamConsumer:
        return CleaningStreamConsumer(
            redis=self.redis,  # type: ignore[arg-type]
            store=self.store,
            bridge=SourceHubCleaningBridge(),
            source_hub=source_hub,  # type: ignore[arg-type]
            settings=ConsumerSettings(max_attempts=max_attempts),
            graph_materializer=graph_materializer,
        )

    async def test_success_is_persisted_acked_and_idempotent(self) -> None:
        source_hub = FakeSourceHub(wrapper())
        consumer = self.consumer(source_hub)

        self.assertEqual(await consumer._process("1-0", event_fields()), "processed")
        self.assertEqual(
            await consumer._process("1-0", event_fields()), "idempotent_acked"
        )

        record = self.store.get_normalized("version-1")
        self.assertIsNotNone(record)
        self.assertIn("物联网", record["industry_scope"]["domains"])
        self.assertEqual(source_hub.calls, 1)
        self.assertEqual(self.redis.acked, ["1-0", "1-0"])
        self.assertEqual(self.store.stats()["events_by_status"]["processed"], 1)

    async def test_non_cleaning_event_is_ignored_and_acked(self) -> None:
        fields = event_fields("outbox-ignore")
        fields["event_type"] = "raw_job.created"
        fields["payload"] = json.dumps({"event_type": "raw_job.created"})
        consumer = self.consumer(FakeSourceHub(wrapper()))

        self.assertEqual(await consumer._process("2-0", fields), "ignored")
        self.assertEqual(self.redis.acked, ["2-0"])

    async def test_graph_is_materialized_before_event_becomes_terminal(self) -> None:
        materializer = FakeGraphMaterializer(RuntimeError("neo4j unavailable"))
        consumer = self.consumer(FakeSourceHub(wrapper()), graph_materializer=materializer)

        self.assertEqual(await consumer._process("4-0", event_fields()), "retrying")

        self.assertEqual(materializer.calls[0][0], "version-1")
        self.assertIsNone(self.store.get_normalized("version-1"))
        self.assertEqual(self.store.event("outbox-1")["status"], "retrying")
        self.assertEqual(self.redis.acked, [])

    async def test_failure_retries_then_dead_letters_and_acks(self) -> None:
        consumer = self.consumer(FakeSourceHub(RuntimeError("temporary failure")))

        self.assertEqual(await consumer._process("3-0", event_fields()), "retrying")
        self.assertEqual(self.redis.acked, [])
        self.assertEqual(await consumer._process("3-0", event_fields()), "dead_letter")
        self.assertEqual(self.redis.acked, ["3-0"])
        event = self.store.event("outbox-1")
        self.assertEqual(event["status"], "dead_letter")
        self.assertEqual(event["attempt_count"], 2)


class NormalizedJDStoreTests(unittest.TestCase):
    def test_list_all_records_reads_every_page_without_client_limit(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = NormalizedJDStore(Path(directory) / "normalized.db")
            for index in range(7):
                store.upsert_normalized(
                    raw_job_version_id=f"version-{index}",
                    raw_job_id=f"raw-{index}",
                    source_name="source-a",
                    record={"jd_id": f"JD{index}", "year": 2021 + index % 6},
                )

            records = store.list_all_records(page_size=3)

            self.assertEqual(len(records), 7)
            self.assertEqual({record["jd_id"] for record in records}, {
                f"JD{index}" for index in range(7)
            })

    def test_same_version_is_upserted_without_duplicate_rows(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = NormalizedJDStore(Path(directory) / "normalized.db")
            record = {
                "jd_id": "JD1",
                "source_record_hash": "hash-1",
                "raw_job_title": "AI工程师",
            }
            for event_id in ("event-1", "event-2"):
                store.record_success(
                    outbox_event_id=event_id,
                    redis_message_id=event_id,
                    raw_job_version_id="version-1",
                    raw_job_id="raw-1",
                    source_name="source-a",
                    record=record,
                )
            self.assertEqual(store.stats()["normalized_jds"], 1)
            self.assertEqual(store.list_normalized()["total"], 1)
            self.assertEqual(store.list_events()["total"], 2)
            self.assertEqual(store.list_events(problem_only=True)["total"], 0)

    def test_platform_lists_persisted_results_and_pipeline_status(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = NormalizedJDStore(Path(directory) / "normalized.db")
            store.record_success(
                outbox_event_id="event-1",
                redis_message_id="1-0",
                raw_job_version_id="version-1",
                raw_job_id="raw-1",
                source_name="source-a",
                record={
                    "jd_id": "JD1",
                    "source_record_hash": "hash-1",
                    "raw_job_title": "AI工程师",
                },
            )
            previous = api.NORMALIZED_JD_STORE
            api.NORMALIZED_JD_STORE = store
            try:
                client = TestClient(api.app)
                listing = client.get("/api/v1/sources/normalized-jds")
                self.assertEqual(listing.status_code, 200)
                self.assertEqual(listing.json()["data"]["total"], 1)
                events = client.get(
                    "/api/v1/sources/ingestion-events?problem_only=true"
                )
                self.assertEqual(events.json()["data"]["total"], 0)
                detail = client.get("/api/v1/sources/normalized-jds/version-1")
                self.assertEqual(detail.json()["data"]["jd_id"], "JD1")
                with patch.dict("os.environ", {"CAREER_SOURCE_HUB_URL": ""}):
                    status = client.get("/api/v1/sources/pipeline/status")
                self.assertFalse(status.json()["data"]["source_hub"]["configured"])
            finally:
                api.NORMALIZED_JD_STORE = previous

    def test_platform_source_registry_control_and_reprocess_are_connected(self) -> None:
        client = TestClient(api.app)
        with (
            patch.dict("os.environ", {"CAREER_REVIEW_ADMIN_TOKEN": ""}),
            patch.object(
                api,
                "source_hub_request",
                new_callable=AsyncMock,
                side_effect=[
                    httpx.Response(200, json={"items": [{"id": "source-1"}]}),
                    httpx.Response(202, json={"status": "queued"}),
                    httpx.Response(
                        202,
                        json={"status": "queued", "outbox_event_id": "event-1"},
                    ),
                ],
            ) as request,
        ):
            listing = client.get("/api/v1/sources/registry?limit=20")
            run = client.post("/api/v1/sources/registry/source-1/run")
            reprocess = client.post(
                "/api/v1/sources/reprocess",
                json={"raw_job_version_id": "version-1"},
            )

        self.assertEqual(listing.json()["data"]["items"][0]["id"], "source-1")
        self.assertEqual(run.status_code, 202)
        self.assertEqual(reprocess.json()["data"]["outbox_event_id"], "event-1")
        self.assertEqual(
            request.await_args_list[1].args,
            ("POST", "/api/v1/sources/source-1/run"),
        )
        self.assertEqual(
            request.await_args_list[2].args,
            ("POST", "/api/v1/raw-job-versions/version-1/reprocess"),
        )


if __name__ == "__main__":
    unittest.main()
