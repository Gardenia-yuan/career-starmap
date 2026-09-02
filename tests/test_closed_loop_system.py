from __future__ import annotations

import os
import json
import tempfile
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from src.integration.knowledge_graph_adapter import ability_changes_to_graph_payload
from src.platform import api
from src.platform.closed_loop import (
    ClosedLoopService,
    _compact_frontend_result,
    competition_demo_candidates,
    evolution_config_for_records,
)
from src.integration.normalized_jd_store import NormalizedJDStore
from src.platform.graph_store import GraphPublicationStore
from src.platform.pipeline_store import PipelineRunStore
from src.platform.publication import build_publication_preview
from src.platform.review_store import ReviewStore


class ClosedLoopServiceTests(unittest.TestCase):
    def test_live_evolution_uses_every_year_before_the_current_year_as_baseline(self) -> None:
        records = [{"year": year} for year in range(2021, 2027)]

        config = evolution_config_for_records(records)

        self.assertEqual(config.baseline_windows, 5)

    def test_compact_frontend_result_keeps_all_role_changes(self) -> None:
        changes = [
            {
                "standard_job_name": f"岗位{index % 4}",
                "item_name": f"技能{index}",
                "change_type": "新增",
                "change_strength": index / 100,
            }
            for index in range(75)
        ]

        changes[0]["baseline_years"] = [2021, 2022, 2023, 2024, 2025]
        changes[0]["target_year"] = 2026
        summaries = [
            {
                "standard_job_id": "job_without_changes",
                "standard_job_name": "无变化岗位",
                "baseline_years": [2024, 2025],
                "target_year": 2026,
                "analysis_status": "样本不足",
                "change_count": 0,
            }
        ]

        result = _compact_frontend_result(
            {"evolution": {"changes": changes, "summaries": summaries}}
        )

        self.assertEqual(result["evolution"]["total_change_count"], 75)
        self.assertEqual(len(result["evolution"]["changes"]), 75)
        skill_zero = next(
            item
            for item in result["evolution"]["changes"]
            if item["item_name"] == "技能0"
        )
        self.assertEqual(skill_zero["baseline_years"], [2021, 2022, 2023, 2024, 2025])
        self.assertEqual(result["evolution"]["summaries"][0]["standard_job_name"], "无变化岗位")

    def test_live_analysis_uses_normalized_store_without_review_payloads(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            store = NormalizedJDStore(Path(directory) / "normalized.db")
            normalized = ClosedLoopService().cleaner.normalize_batch(
                competition_demo_candidates()
            )["records"]
            for index, record in enumerate(normalized):
                store.upsert_normalized(
                    raw_job_version_id=f"version-{index}",
                    raw_job_id=f"raw-{index}",
                    source_name=str(record.get("source_name") or "demo-source"),
                    record=record,
                )

            previous = api.NORMALIZED_JD_STORE
            api.NORMALIZED_JD_STORE = store
            try:
                response = TestClient(api.app).post("/api/v1/system/live-analysis")
            finally:
                api.NORMALIZED_JD_STORE = previous

            self.assertEqual(response.status_code, 201, response.text)
            result = response.json()["data"]
            self.assertEqual(result["data_scope"], "normalized_store")
            self.assertEqual(result["data_summary"]["normalized_jd_count"], 30)
            self.assertEqual(result["data_summary"]["years"], [2025, 2026])
            self.assertNotIn("source", result)
            self.assertNotIn("extraction", result)
            self.assertNotIn("graph", result)
            self.assertNotIn("review_payloads", result)
            self.assertNotIn("review_items", result)
            self.assertTrue(result["discovery"]["candidates"])
            self.assertLess(len(json.dumps(result, ensure_ascii=False)), 80_000)
            self.assertLessEqual(len(result["evolution"]["changes"]), 54)
            self.assertNotIn("resume", result)
            self.assertNotIn("layers", result)

    @patch("src.platform.closed_loop._discover_new_jobs")
    def test_discovery_governance_uses_actual_evidence_records(
        self, discover_new_jobs_mock
    ) -> None:
        candidate = {
            "candidate_id": "candidate_evidence_scope",
            "tentative_name": "证据范围岗位（待审核命名）",
            "aliases": ["证据范围岗位"],
            "classification": "潜在独立岗位候选",
            "classification_reason": "测试发现证据来源",
            "overall_score": 0.8,
            "required_skills": ["Python"],
            "evidence_ids": ["fabricated_ev"],
            "review_status": "待人工审核",
        }
        actual_evidence = [
            {
                "evidence_id": "real_ev",
                "candidate_id": "candidate_evidence_scope",
                "jd_id": "real_jd",
                "evidence_text": "负责 Python 算法研发",
            }
        ]
        discover_new_jobs_mock.return_value = (
            [candidate],
            {"candidate_evidence_scope": ["real_jd"]},
            {"candidate_evidence_scope": actual_evidence},
        )

        result = ClosedLoopService().run()

        governed = result["discovery"]["selected_candidate"]
        self.assertEqual(governed["evidence_ids"], ["real_ev"])
        self.assertNotIn("fabricated_ev", governed["evidence_ids"])
        self.assertEqual(
            governed["governance"]["semantic_decision_trace"]["evidence_ids"],
            ["real_ev"],
        )

    def test_approved_publication_advances_governed_ability_gate(self) -> None:
        result = ClosedLoopService().run()
        review_payload = result["review_payloads"]["ability_change"]
        changes = review_payload["changes"]

        pending_graph = ability_changes_to_graph_payload(changes)
        self.assertTrue(changes)
        self.assertTrue(all(change["published"] is False for change in changes))
        self.assertTrue(
            all(
                relationship["type"].startswith("CANDIDATE_")
                for relationship in pending_graph["relationships"]
            )
        )

        preview = build_publication_preview({
            "item_id": "review_closed_loop_ability",
            "item_type": "ability_change",
            "status": "approved",
            "version": 1,
            "reviewer_note": "evidence reviewed",
            "payload": review_payload,
        })

        self.assertTrue(preview["external_publish_eligible"])
        self.assertEqual(preview["candidate_relationship_count"], 0)
        self.assertEqual(
            preview["formal_relationship_count"], len(changes)
        )
        self.assertTrue(
            all(
                not relationship["type"].startswith("CANDIDATE_")
                and relationship["properties"]["publication_review_status"]
                == "approved"
                and relationship["properties"]["published"] is True
                for relationship in preview["graph_payload"]["relationships"]
            )
        )

    @patch("src.platform.closed_loop.calculate_evolution")
    def test_approved_ability_change_stays_candidate_until_publication_review(
        self, calculate_evolution_mock
    ) -> None:
        calculate_evolution_mock.return_value = {
            "changes": [{
                "change_id": "change_approved",
                "standard_job_id": "job_a",
                "standard_job_name": "算法工程师",
                "item_type": "技能",
                "item_id": "skill_agent",
                "item_name": "Agent",
                "change_type": "增强",
                "review_status": "approved",
                "representative_jd_ids": ["jd_a"],
                "evidence_ids": ["ev_a"],
            }],
            "evidence": [],
        }

        result = ClosedLoopService().run()
        change = result["evolution"]["changes"][0]
        relationship = next(
            item for item in result["graph"]["relationships"]
            if item["properties"].get("change_id") == "change_approved"
        )

        self.assertEqual(change["review_status"], "approved")
        self.assertEqual(change["publication_review_status"], "待人工审核")
        self.assertFalse(change["published"])
        self.assertEqual(relationship["type"], "CANDIDATE_ABILITY_ENHANCED")

    def test_discovery_and_evolution_outputs_remain_governed_until_review(self) -> None:
        result = ClosedLoopService().run()

        candidate = result["discovery"]["selected_candidate"]
        self.assertEqual(candidate["review_status"], "待人工审核")
        self.assertFalse(candidate["published"])
        self.assertTrue(candidate["evidence_ids"])
        self.assertEqual(candidate["governance"]["source_ref"], "686350c")

        reviewed = result["review_payloads"]["job_definition"]["candidate_governance"]
        self.assertEqual(reviewed["candidate_id"], candidate["candidate_id"])
        self.assertEqual(reviewed["evidence_ids"], candidate["evidence_ids"])
        self.assertEqual(reviewed["review_status"], "待人工审核")
        self.assertEqual(reviewed["publication_review_status"], "待人工审核")
        self.assertFalse(reviewed["published"])
        self.assertEqual(
            reviewed["governance"]["semantic_decision_trace"],
            candidate["governance"]["semantic_decision_trace"],
        )

        position = next(
            node for node in result["graph"]["nodes"]
            if node["label"] == "Job"
            and node["properties"].get("candidate_governance")
        )
        graph_candidate = position["properties"]["candidate_governance"]
        self.assertEqual(graph_candidate["evidence_ids"], candidate["evidence_ids"])
        self.assertEqual(graph_candidate["review_status"], "待人工审核")
        self.assertEqual(graph_candidate["publication_review_status"], "待人工审核")
        self.assertFalse(graph_candidate["published"])
        self.assertEqual(
            graph_candidate["governance"]["semantic_decision_trace"],
            candidate["governance"]["semantic_decision_trace"],
        )
        self.assertTrue(
            all(
                item["review_status"] == "待人工审核"
                and item["published"] is False
                and item["evidence_ids"]
                for item in result["evolution"]["changes"]
            )
        )

    def test_bundled_demo_completes_all_seven_layers(self) -> None:
        result = ClosedLoopService().run()

        self.assertEqual(result["status"], "completed")
        self.assertEqual(result["data_scope"], "bundled_demo")
        self.assertEqual(len(result["layers"]), 7)
        self.assertTrue(all(layer["status"] for layer in result["layers"]))
        self.assertEqual(result["cleaning"]["accepted_count"], 30)
        self.assertGreaterEqual(len(result["discovery"]["candidates"]), 1)
        self.assertTrue(result["discovery"]["job_definition"]["required_skills"])
        self.assertTrue(
            all(
                item.get("minimum_level")
                for item in result["discovery"]["job_definition"]["required_skills"]
            )
        )
        self.assertGreaterEqual(len(result["evolution"]["changes"]), 1)
        self.assertGreaterEqual(len(result["graph"]["nodes"]), 1)
        self.assertGreaterEqual(len(result["graph"]["relationships"]), 1)
        self.assertIn("score", result["resume"]["match"])
        self.assertTrue(result["resume"]["learning_path"]["steps"])

    def test_pipeline_and_graph_stores_are_idempotent(self) -> None:
        result = ClosedLoopService().run()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            runs = PipelineRunStore(root / "runs.db")
            graph = GraphPublicationStore(root / "graph.db")

            runs.save(result)
            runs.save(result)
            self.assertEqual(runs.stats()["total_runs"], 1)
            self.assertEqual(runs.get(result["run_id"])["result"]["status"], "completed")

            first = graph.publish(
                review_item_id="review_demo",
                review_version=2,
                graph_payload=result["graph"],
            )
            second = graph.publish(
                review_item_id="review_demo",
                review_version=2,
                graph_payload=result["graph"],
            )
            self.assertTrue(first["created"])
            self.assertFalse(second["created"])
            self.assertEqual(graph.stats()["publication_count"], 1)


class ClosedLoopApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        root = Path(self.temporary_directory.name)
        self.previous_review_store = api.REVIEW_STORE
        self.previous_pipeline_store = api.PIPELINE_RUN_STORE
        self.previous_graph_store = api.GRAPH_STORE
        api.REVIEW_STORE = ReviewStore(root / "reviews.db")
        api.PIPELINE_RUN_STORE = PipelineRunStore(root / "runs.db")
        api.GRAPH_STORE = GraphPublicationStore(root / "graph.db")
        self.client = TestClient(api.app)

    def tearDown(self) -> None:
        api.REVIEW_STORE = self.previous_review_store
        api.PIPELINE_RUN_STORE = self.previous_pipeline_store
        api.GRAPH_STORE = self.previous_graph_store
        self.temporary_directory.cleanup()

    def _approved_publication_item(self) -> dict[str, object]:
        item = api.REVIEW_STORE.create(
            item_type="job_definition",
            payload={
                "role_name": "RAG工程师",
                "required_skills": [
                    {
                        "skill": "Python",
                        "status": "已验证",
                        "evidence_ids": ["JD_A"],
                    }
                ],
                "bonus_skills": [],
            },
        )
        return api.REVIEW_STORE.revise(
            item["item_id"],
            expected_version=item["version"],
            status="approved",
            reviewer_note="已核对发布证据",
        )

    def test_graph_explore_prefers_configured_neo4j_api(self) -> None:
        remote_graph = {
            "schema_version": "1.0",
            "focus_node_key": "job_remote",
            "nodes": [
                {"label": "Job", "key": "job_remote", "properties": {"name": "远程岗位"}}
            ],
            "relationships": [],
        }

        class RemoteResponse:
            def raise_for_status(self):
                return None

            def json(self):
                return {"data": remote_graph}

        class RemoteClient:
            def __init__(self, *args, **kwargs):
                pass

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return None

            async def get(self, url, params=None):
                self.url = url
                self.params = params
                if url.endswith("/search"):
                    class SearchResponse(RemoteResponse):
                        def json(self):
                            return {"data": remote_graph["nodes"]}
                    return SearchResponse()
                if url.endswith("/paths"):
                    class PathResponse(RemoteResponse):
                        def json(self):
                            return {"data": {**remote_graph, "path_count": 1}}
                    return PathResponse()
                return RemoteResponse()

        with (
            patch.dict(os.environ, {"CAREER_KG_API_URL": "http://kg.test"}),
            patch.object(api.httpx, "AsyncClient", RemoteClient),
        ):
            result = self.client.get("/api/v1/graph/explore")
            searched = self.client.get("/api/v1/graph/search", params={"query": "远程"})
            neighbors = self.client.get("/api/v1/graph/neighbors/job_remote")
            paths = self.client.get(
                "/api/v1/graph/paths",
                params={"start_key": "job_remote", "end_key": "skill_remote"},
            )

        self.assertEqual(result.status_code, 200, result.text)
        self.assertEqual(result.json()["data"]["graph_source"], "neo4j")
        self.assertEqual(
            result.json()["data"]["published_graph"]["nodes"][0]["key"],
            "job_remote",
        )
        self.assertEqual(searched.status_code, 200, searched.text)
        self.assertEqual(searched.json()["data"]["nodes"][0]["key"], "job_remote")
        self.assertEqual(neighbors.status_code, 200, neighbors.text)
        self.assertEqual(neighbors.json()["data"]["nodes"][0]["key"], "job_remote")
        self.assertEqual(paths.status_code, 200, paths.text)
        self.assertEqual(paths.json()["data"]["path_count"], 1)

    def test_configured_kg_success_is_not_imported_twice(self) -> None:
        item = self._approved_publication_item()
        calls = 0

        def import_graph(request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            return httpx.Response(200, json={"status": "imported"}, request=request)

        transport = httpx.MockTransport(import_graph)
        real_async_client = httpx.AsyncClient
        with (
            patch.dict(os.environ, {"CAREER_KG_API_URL": "https://kg.test"}),
            patch(
                "src.platform.api.httpx.AsyncClient",
                side_effect=lambda **kwargs: real_async_client(
                    transport=transport, **kwargs
                ),
            ),
        ):
            first = self.client.post(f"/api/v1/reviews/{item['item_id']}/publish")
            second = self.client.post(f"/api/v1/reviews/{item['item_id']}/publish")

        self.assertEqual(first.status_code, 201, first.text)
        self.assertEqual(second.status_code, 201, second.text)
        self.assertEqual(calls, 1)
        first_data = first.json()["data"]
        second_data = second.json()["data"]
        self.assertEqual(
            first_data["local_publication"]["publication_id"],
            second_data["local_publication"]["publication_id"],
        )
        self.assertEqual(second_data["local_publication"]["remote_status"], "imported")
        self.assertEqual(second_data["local_publication"]["attempt_count"], 1)
        self.assertFalse(second_data["writes_performed"])

    def test_failed_remote_publication_retries_and_updates_same_audit(self) -> None:
        item = self._approved_publication_item()
        calls = 0

        def import_graph(request: httpx.Request) -> httpx.Response:
            nonlocal calls
            calls += 1
            if calls == 1:
                return httpx.Response(503, json={"error": "down"}, request=request)
            return httpx.Response(200, json={"status": "imported"}, request=request)

        transport = httpx.MockTransport(import_graph)
        real_async_client = httpx.AsyncClient
        with (
            patch.dict(os.environ, {"CAREER_KG_API_URL": "https://kg.test"}),
            patch(
                "src.platform.api.httpx.AsyncClient",
                side_effect=lambda **kwargs: real_async_client(
                    transport=transport, **kwargs
                ),
            ),
        ):
            failed = self.client.post(f"/api/v1/reviews/{item['item_id']}/publish")
            retried = self.client.post(f"/api/v1/reviews/{item['item_id']}/publish")

        self.assertEqual(failed.status_code, 201, failed.text)
        self.assertEqual(retried.status_code, 201, retried.text)
        self.assertEqual(calls, 2)
        failed_publication = failed.json()["data"]["local_publication"]
        retried_publication = retried.json()["data"]["local_publication"]
        self.assertEqual(
            failed_publication["publication_id"],
            retried_publication["publication_id"],
        )
        self.assertEqual(retried_publication["remote_status"], "imported")
        self.assertEqual(retried_publication["attempt_count"], 2)
        self.assertTrue(retried.json()["data"]["writes_performed"])

    def test_concurrent_publication_requests_share_one_remote_import(self) -> None:
        item = self._approved_publication_item()
        calls = 0
        calls_lock = threading.Lock()
        start_barrier = threading.Barrier(2)

        def import_graph(request: httpx.Request) -> httpx.Response:
            nonlocal calls
            with calls_lock:
                calls += 1
            time.sleep(0.2)
            return httpx.Response(200, json={"status": "imported"}, request=request)

        def publish() -> httpx.Response:
            start_barrier.wait(timeout=2)
            return self.client.post(f"/api/v1/reviews/{item['item_id']}/publish")

        transport = httpx.MockTransport(import_graph)
        real_async_client = httpx.AsyncClient
        with (
            patch.dict(os.environ, {"CAREER_KG_API_URL": "https://kg.test"}),
            patch(
                "src.platform.api.httpx.AsyncClient",
                side_effect=lambda **kwargs: real_async_client(
                    transport=transport, **kwargs
                ),
            ),
            ThreadPoolExecutor(max_workers=2) as executor,
        ):
            responses = list(executor.map(lambda _: publish(), range(2)))

        self.assertTrue(all(result.status_code == 201 for result in responses))
        self.assertEqual(calls, 1)
        publications = [result.json()["data"]["local_publication"] for result in responses]
        self.assertEqual(len({item["publication_id"] for item in publications}), 1)
        self.assertTrue(all(item["remote_status"] == "imported" for item in publications))
        self.assertTrue(all(item["attempt_count"] == 1 for item in publications))
        self.assertEqual(
            sum(bool(result.json()["data"]["writes_performed"]) for result in responses),
            1,
        )

    def test_run_review_publish_and_explore_flow(self) -> None:
        created = self.client.post(
            "/api/v1/system/closed-loop",
            json={"use_demo_data": True},
        )
        self.assertEqual(created.status_code, 201, created.text)
        result = created.json()["data"]
        self.assertEqual(len(result["layers"]), 7)
        self.assertEqual(set(result["review_items"]), {"job_definition", "ability_change"})

        persisted = self.client.get(f"/api/v1/system/runs/{result['run_id']}")
        self.assertEqual(persisted.status_code, 200, persisted.text)
        self.assertEqual(persisted.json()["data"]["run_id"], result["run_id"])

        item = result["review_items"]["job_definition"]
        approved = self.client.patch(
            f"/api/v1/reviews/{item['item_id']}",
            json={
                "expected_version": item["version"],
                "status": "approved",
                "reviewer_note": "已逐项核对岗位能力和来源证据",
                # The bundled demo deliberately contains one pending bonus skill.
                # Exclude it explicitly before formal graph publication; approving
                # the outer review item must not auto-promote nested candidate data.
                "payload_patch": {"bonus_skills": []},
            },
        )
        self.assertEqual(approved.status_code, 200, approved.text)

        with patch.dict(os.environ, {"CAREER_KG_API_URL": ""}):
            published = self.client.post(
                f"/api/v1/reviews/{item['item_id']}/publish"
            )
        self.assertEqual(published.status_code, 201, published.text)
        publication = published.json()["data"]
        self.assertTrue(publication["writes_performed"])
        self.assertEqual(publication["publication_status"], "published")
        self.assertEqual(publication["neo4j_status"], "not_configured")

        explored = self.client.get("/api/v1/graph/explore")
        self.assertEqual(explored.status_code, 200, explored.text)
        graph = explored.json()["data"]["published_graph"]
        self.assertGreaterEqual(len(graph["nodes"]), 1)
        self.assertGreaterEqual(len(graph["relationships"]), 1)

        focus_key = graph["nodes"][0]["key"]
        neighborhood = self.client.get(
            f"/api/v1/graph/neighbors/{focus_key}",
            params={"depth": 1, "max_nodes": 20},
        )
        self.assertEqual(neighborhood.status_code, 200, neighborhood.text)
        neighborhood_data = neighborhood.json()["data"]
        self.assertEqual(neighborhood_data["focus_node_key"], focus_key)
        self.assertIn(focus_key, {node["key"] for node in neighborhood_data["nodes"]})
        self.assertLessEqual(len(neighborhood_data["nodes"]), 20)

        searchable_node = next(
            node for node in graph["nodes"] if (node.get("properties") or {}).get("name")
        )
        searched = self.client.get(
            "/api/v1/graph/search",
            params={"query": searchable_node["properties"]["name"]},
        )
        self.assertEqual(searched.status_code, 200, searched.text)
        self.assertIn(
            searchable_node["key"],
            {node["key"] for node in searched.json()["data"]["nodes"]},
        )

        first_relation = graph["relationships"][0]
        path = self.client.get(
            "/api/v1/graph/paths",
            params={
                "start_key": first_relation["from"]["key"],
                "end_key": first_relation["to"]["key"],
            },
        )
        self.assertEqual(path.status_code, 200, path.text)
        self.assertGreaterEqual(path.json()["data"]["path_count"], 1)

        preview_focus_key = result["graph"]["nodes"][0]["key"]
        snapshot_neighborhood = self.client.get(
            f"/api/v1/graph/neighbors/{preview_focus_key}",
            params={"run_id": result["run_id"], "depth": 2},
        )
        self.assertEqual(
            snapshot_neighborhood.status_code, 200, snapshot_neighborhood.text
        )
        self.assertEqual(
            snapshot_neighborhood.json()["data"]["run_id"], result["run_id"]
        )

    def test_user_supplied_mode_requires_candidates(self) -> None:
        result = self.client.post(
            "/api/v1/system/closed-loop",
            json={"use_demo_data": False, "candidates": []},
        )
        self.assertEqual(result.status_code, 422)


if __name__ == "__main__":
    unittest.main()
