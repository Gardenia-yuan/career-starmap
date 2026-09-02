from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx

from src.integration.direct_jd_graph import (
    DirectGraphSyncError,
    DirectJDGraphMaterializer,
)
from src.integration.normalized_jd_store import NormalizedJDStore
from src.integration.source_hub_cleaning import SourceHubCleaningBridge
from src.platform.graph_store import GraphPublicationStore
from src.platform import api


def normalized_record() -> dict:
    wrapper = {
        "candidate": {
            "source_name": "public-source",
            "source_type": "api",
            "source_job_id": "job-1",
            "source_url": "https://example.test/jobs/1",
            "fetched_at": "2026-07-30T00:00:00+00:00",
            "fetch_status": "success",
            "title_raw": "物联网开发工程师",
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
    result = SourceHubCleaningBridge().normalize_batch([wrapper])
    assert result["accepted_count"] == 1
    return result["records"][0]


class DirectJDGraphMaterializerTests(unittest.IsolatedAsyncioTestCase):
    async def test_materialize_is_idempotent_and_bypasses_review_store(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            graph = GraphPublicationStore(Path(directory) / "graph.db")
            materializer = DirectJDGraphMaterializer(graph_store=graph)

            first = await materializer.materialize(
                raw_job_version_id="version-1",
                record=normalized_record(),
            )
            second = await materializer.materialize(
                raw_job_version_id="version-1",
                record=normalized_record(),
            )

            self.assertTrue(first["created"])
            self.assertFalse(second["created"])
            self.assertEqual(graph.stats()["publication_count"], 1)
            merged = graph.merged_graph()
            self.assertTrue(any(node["label"] == "Job" for node in merged["nodes"]))
            self.assertTrue(
                any(node["label"] in {"Skill", "Tool", "Framework"} for node in merged["nodes"])
            )
            self.assertEqual(graph.list()[0]["review_item_id"], "normalized-jd:version-1")

    async def test_backfill_materializes_all_existing_normalized_jds(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            normalized = NormalizedJDStore(Path(directory) / "normalized.db")
            graph = GraphPublicationStore(Path(directory) / "graph.db")
            record = normalized_record()
            for index in range(2):
                normalized.record_success(
                    outbox_event_id=f"event-{index}",
                    redis_message_id=f"{index}-0",
                    raw_job_version_id=f"version-{index}",
                    raw_job_id=f"raw-{index}",
                    source_name="public-source",
                    record={**record, "jd_id": f"JD-{index}"},
                )

            result = await DirectJDGraphMaterializer(graph_store=graph).backfill(normalized)

            self.assertEqual(result, {"total": 2, "materialized": 2, "failed": 0})
            self.assertEqual(graph.stats()["publication_count"], 2)

    async def test_reprocessed_version_replaces_its_graph_snapshot(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            graph = GraphPublicationStore(Path(directory) / "graph.db")
            materializer = DirectJDGraphMaterializer(graph_store=graph)
            record = normalized_record()
            await materializer.materialize(
                raw_job_version_id="version-1",
                record=record,
            )

            await materializer.materialize(
                raw_job_version_id="version-1",
                record={**record, "raw_job_title": "高级物联网开发工程师"},
            )

            self.assertEqual(graph.stats()["publication_count"], 1)
            posting = next(
                node
                for node in graph.merged_graph()["nodes"]
                if node["label"] == "JobPosting"
            )
            self.assertEqual(posting["properties"]["title"], "高级物联网开发工程师")

    async def test_failed_neo4j_sync_is_reserved_for_retry(self) -> None:
        attempts = 0

        def handler(request: httpx.Request) -> httpx.Response:
            nonlocal attempts
            attempts += 1
            return httpx.Response(
                503 if attempts == 1 else 200,
                json={"imported": attempts > 1},
                request=request,
            )

        with tempfile.TemporaryDirectory() as directory:
            graph = GraphPublicationStore(Path(directory) / "graph.db")
            async with httpx.AsyncClient(
                transport=httpx.MockTransport(handler)
            ) as client:
                materializer = DirectJDGraphMaterializer(
                    graph_store=graph,
                    kg_api_url="http://knowledge-graph.test",
                    client=client,
                )
                with self.assertRaises(DirectGraphSyncError):
                    await materializer.materialize(
                        raw_job_version_id="version-1",
                        record=normalized_record(),
                    )
                result = await materializer.materialize(
                    raw_job_version_id="version-1",
                    record=normalized_record(),
                )

            self.assertEqual(result["remote_status"], "imported")
            self.assertEqual(result["attempt_count"], 2)
            self.assertEqual(graph.stats()["publication_count"], 1)

    async def test_platform_startup_backfills_existing_normalized_records(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            normalized = NormalizedJDStore(root / "normalized.db")
            graph = GraphPublicationStore(root / "graph.db")
            normalized.record_success(
                outbox_event_id="event-1",
                redis_message_id="1-0",
                raw_job_version_id="version-1",
                raw_job_id="raw-1",
                source_name="public-source",
                record=normalized_record(),
            )
            previous_normalized = api.NORMALIZED_JD_STORE
            previous_graph = api.GRAPH_STORE
            api.NORMALIZED_JD_STORE = normalized
            api.GRAPH_STORE = graph
            try:
                with patch.dict("os.environ", {"CAREER_KG_API_URL": ""}):
                    async with api.lifespan(api.app):
                        pass
            finally:
                api.NORMALIZED_JD_STORE = previous_normalized
                api.GRAPH_STORE = previous_graph

            self.assertEqual(graph.stats()["publication_count"], 1)


if __name__ == "__main__":
    unittest.main()
