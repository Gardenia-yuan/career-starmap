from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from src.integration.knowledge_graph_adapter import ability_changes_to_graph_payload
from src.platform import api
from src.platform.closed_loop import ClosedLoopService
from src.platform.graph_store import GraphPublicationStore
from src.platform.pipeline_store import PipelineRunStore
from src.platform.publication import build_publication_preview
from src.platform.review_store import ReviewStore


class ClosedLoopServiceTests(unittest.TestCase):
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
            if node["label"] == "Position"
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

    def test_user_supplied_mode_requires_candidates(self) -> None:
        result = self.client.post(
            "/api/v1/system/closed-loop",
            json={"use_demo_data": False, "candidates": []},
        )
        self.assertEqual(result.status_code, 422)


if __name__ == "__main__":
    unittest.main()
