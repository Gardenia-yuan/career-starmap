from __future__ import annotations

import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from src.platform import api
from src.platform.review_store import ReviewStore


class PlatformShowcaseApiTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary_directory = tempfile.TemporaryDirectory()
        self.previous_store = api.REVIEW_STORE
        api.REVIEW_STORE = ReviewStore(
            Path(self.temporary_directory.name) / "showcase-reviews.sqlite3"
        )
        self.client = TestClient(api.app)

    def tearDown(self) -> None:
        api.REVIEW_STORE = self.previous_store
        self.temporary_directory.cleanup()

    def _approved_item(
        self,
        payload: dict[str, object],
        *,
        item_type: str = "job_definition",
    ) -> dict[str, object]:
        item = api.REVIEW_STORE.create(item_type=item_type, payload=payload)
        return api.REVIEW_STORE.revise(
            str(item["item_id"]),
            expected_version=int(item["version"]),
            status="approved",
            reviewer_note="evidence review completed",
        )

    def test_overview_is_demonstrable_without_claiming_accuracy(self) -> None:
        result = self.client.get("/api/v1/platform/overview")

        self.assertEqual(result.status_code, 200)
        data = result.json()["data"]
        self.assertEqual(data["data_scope"], "bundled_demo")
        self.assertFalse(data["is_accuracy_evidence"])
        self.assertEqual(len(data["layers"]), 7)
        self.assertTrue(data["demo_resume"])
        self.assertTrue(data["demo_target"]["required_skills"])
        self.assertEqual(data["review_stats"]["total"], 0)
        self.assertTrue(
            any("不会自动写入 Neo4j" in boundary for boundary in data["boundaries"])
        )

    def test_batch_graph_previews_expose_normalized_and_evolution_results(self) -> None:
        normalized = self.client.post(
            "/api/v1/graph/preview/normalized-jds",
            json={
                "records": [
                    {
                        "jd_id": "JD_SHOWCASE_1",
                        "year": 2026,
                        "raw_job_title": "RAG开发工程师",
                        "standard_job_name": "RAG工程师",
                        "cleaned_description": "负责 Python 与 RAG 应用开发。",
                        "standard_job_id": "JOB_RAG",
                        "dictionary_version": "v3_frozen",
                        "normalized_skills": [
                            {
                                "standard_name": "Python",
                                "confidence": 0.9,
                                "is_pending": False,
                            }
                        ],
                    }
                ]
            },
        )
        self.assertEqual(normalized.status_code, 200, normalized.text)
        normalized_data = normalized.json()["data"]
        self.assertTrue(
            any(node["label"] == "Evidence" for node in normalized_data["nodes"])
        )
        self.assertTrue(
            any(
                relation["type"] == "REQUIRES"
                for relation in normalized_data["relationships"]
            )
        )

        evolution = self.client.post(
            "/api/v1/graph/preview/ability-changes",
            json={
                "changes": [
                    {
                        "standard_job_name": "RAG工程师",
                        "standard_job_id": "JOB_RAG",
                        "item_name": "向量数据库",
                        "item_type": "技能",
                        "change_type": "增强",
                        "target_year": 2026,
                        "confidence": 0.9,
                        "review_status": "已批准",
                    }
                ]
            },
        )
        self.assertEqual(evolution.status_code, 200, evolution.text)
        self.assertTrue(
            any(
                relation["type"] == "ABILITY_ENHANCED"
                for relation in evolution.json()["data"]["relationships"]
            )
        )

    def test_review_token_state_machine_and_safe_publication_preview(self) -> None:
        target = {
            "role_name": "知识库工程师",
            "required_skills": [
                {
                    "skill": "Python",
                    "status": "已验证",
                    "evidence_ids": ["JD_A", "JD_B"],
                },
                {
                    "skill": "尚未核验框架",
                    "status": "待审核",
                    "evidence_ids": ["JD_C"],
                },
            ],
        }
        headers = {"X-Review-Token": "showcase-secret"}
        with patch.dict(
            os.environ,
            {"CAREER_REVIEW_ADMIN_TOKEN": "showcase-secret"},
        ):
            unauthenticated_calls = (
                ("GET", "/api/v1/reviews", None),
                (
                    "POST",
                    "/api/v1/reviews",
                    {"item_type": "job_definition", "payload": target},
                ),
                ("GET", "/api/v1/reviews/missing", None),
                (
                    "PATCH",
                    "/api/v1/reviews/missing",
                    {
                        "expected_version": 1,
                        "status": "pending",
                        "reviewer_note": "reopen",
                    },
                ),
                ("GET", "/api/v1/reviews/missing/audit", None),
                ("GET", "/api/v1/reviews/missing/publication-preview", None),
            )
            for method, path, body in unauthenticated_calls:
                with self.subTest(method=method, path=path):
                    result = self.client.request(method, path, json=body)
                    self.assertEqual(result.status_code, 401, result.text)
            self.assertEqual(
                self.client.get(
                    "/api/v1/reviews",
                    headers={"X-Review-Token": "wrong-secret"},
                ).status_code,
                401,
            )
            self.assertTrue(
                self.client.get("/api/v1/platform/overview").json()["data"][
                    "review_auth_required"
                ]
            )
            created = self.client.post(
                "/api/v1/reviews",
                headers=headers,
                json={
                    "item_type": "job_definition",
                    "payload": target,
                    "status": "pending",
                    "reviewer_note": "等待证据复核",
                },
            )
            self.assertEqual(created.status_code, 201, created.text)
            item = created.json()["data"]

            before_approval = self.client.get(
                f"/api/v1/reviews/{item['item_id']}/publication-preview",
                headers=headers,
            )
            self.assertEqual(before_approval.status_code, 409)

            missing_note = self.client.patch(
                f"/api/v1/reviews/{item['item_id']}",
                headers=headers,
                json={
                    "expected_version": 1,
                    "status": "approved",
                    "reviewer_note": "   ",
                },
            )
            self.assertEqual(missing_note.status_code, 422)

            approved = self.client.patch(
                f"/api/v1/reviews/{item['item_id']}",
                headers=headers,
                json={
                    "expected_version": 1,
                    "status": "approved",
                    "reviewer_note": "已核对岗位层级证据",
                },
            )
            self.assertEqual(approved.status_code, 200, approved.text)

            preview = self.client.get(
                f"/api/v1/reviews/{item['item_id']}/publication-preview",
                headers=headers,
            )
            self.assertEqual(preview.status_code, 200, preview.text)
            data = preview.json()["data"]
            self.assertEqual(data["publication_status"], "preview_only")
            self.assertFalse(data["writes_performed"])
            self.assertFalse(data["external_publish_eligible"])
            self.assertEqual(data["candidate_relationship_count"], 1)
            self.assertTrue(
                any(
                    relation["type"] == "CANDIDATE_REQUIRES"
                    for relation in data["graph_payload"]["relationships"]
                )
            )

    def test_publication_gate_blocks_unsafe_or_malformed_approved_payloads(
        self,
    ) -> None:
        missing_evidence = self._approved_item(
            {
                "role_name": "RAG工程师",
                "required_skills": [
                    {"skill": "Python", "status": "已验证", "evidence_ids": []}
                ],
            }
        )
        preview = self.client.get(
            f"/api/v1/reviews/{missing_evidence['item_id']}/publication-preview"
        )
        self.assertEqual(preview.status_code, 200, preview.text)
        preview_data = preview.json()["data"]
        self.assertFalse(preview_data["external_publish_eligible"])
        self.assertTrue(
            any(
                "缺少 evidence_id" in item
                for item in preview_data["publication_blockers"]
            )
        )

        partial_deletion = self._approved_item(
            {
                "changes": [
                    {
                        "standard_job_name": "RAG工程师",
                        "item_name": "旧框架",
                        "item_type": "技能",
                        "change_type": "删除候选",
                        "partial_year": True,
                        "representative_jd_ids": ["JD_DELETE_1"],
                    }
                ]
            },
            item_type="ability_change",
        )
        deletion_preview = self.client.get(
            f"/api/v1/reviews/{partial_deletion['item_id']}/publication-preview"
        )
        self.assertEqual(deletion_preview.status_code, 200, deletion_preview.text)
        deletion_data = deletion_preview.json()["data"]
        self.assertFalse(deletion_data["external_publish_eligible"])
        self.assertTrue(
            any("不完整年度" in item for item in deletion_data["publication_blockers"])
        )

        valid_change = self._approved_item(
            {
                "standard_job_name": "RAG工程师",
                "item_name": "向量数据库",
                "item_type": "技能",
                "change_type": "增强",
                "partial_year": False,
                "representative_jd_ids": ["JD_A", "JD_B"],
            },
            item_type="ability_change",
        )
        valid_preview = self.client.get(
            f"/api/v1/reviews/{valid_change['item_id']}/publication-preview"
        )
        self.assertEqual(valid_preview.status_code, 200, valid_preview.text)
        self.assertTrue(valid_preview.json()["data"]["external_publish_eligible"])
        self.assertEqual(valid_preview.json()["data"]["publication_blockers"], [])

        duplicate_changes = self._approved_item(
            {
                "changes": [
                    {
                        "standard_job_name": "RAG工程师",
                        "item_name": "向量数据库",
                        "item_type": "技能",
                        "change_type": "增强",
                        "representative_jd_ids": ["JD_A"],
                    },
                    {
                        "standard_job_name": "RAG工程师",
                        "item_name": "向量数据库",
                        "item_type": "技能",
                        "change_type": "增强",
                        "representative_jd_ids": ["JD_B"],
                    },
                ]
            },
            item_type="ability_change",
        )
        duplicate_preview = self.client.get(
            f"/api/v1/reviews/{duplicate_changes['item_id']}/publication-preview"
        )
        self.assertEqual(duplicate_preview.status_code, 200, duplicate_preview.text)
        self.assertFalse(duplicate_preview.json()["data"]["external_publish_eligible"])
        self.assertTrue(
            any(
                "数量不一致" in item
                for item in duplicate_preview.json()["data"]["publication_blockers"]
            )
        )

        malformed = self._approved_item(
            {"role_name": "RAG工程师", "required_skills": [7]}
        )
        malformed_preview = self.client.get(
            f"/api/v1/reviews/{malformed['item_id']}/publication-preview"
        )
        self.assertEqual(malformed_preview.status_code, 422, malformed_preview.text)


if __name__ == "__main__":
    unittest.main()
