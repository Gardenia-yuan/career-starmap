from __future__ import annotations

import unittest

from fastapi.testclient import TestClient

from src.integration.source_hub_cleaning import (
    SourceHubCleaningBridge,
    classify_industry_scope,
)
from src.platform.api import app


def candidate(
    title: str, description: str, identity: str = "identity-1"
) -> dict[str, object]:
    return {
        "source_name": "public-careers",
        "source_type": "html",
        "source_job_id": identity,
        "source_url": f"https://example.test/jobs/{identity}",
        "fetched_at": "2026-07-29T08:00:00+00:00",
        "fetch_status": "success",
        "title_raw": title,
        "company_raw": "星图科技",
        "location_raw": "北京·海淀区",
        "publish_time_raw": "2026-07-28",
        "full_text": description,
        "structured_data": {"education": "本科", "experience": "3年"},
        "raw_payload_uri": "s3://raw-data/public-careers/page.html",
        "identity_hash": identity,
        "content_hash": f"content-{identity}",
    }


class SourceHubCleaningTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.bridge = SourceHubCleaningBridge()

    def test_scope_classifier_covers_four_project_domains(self) -> None:
        scope = classify_industry_scope(
            "边缘AI工程师",
            "使用 MQTT 与 KubeEdge 建设物联网智能系统和实时大数据平台。",
        )
        self.assertTrue(scope["accepted"])
        self.assertEqual(
            set(scope["domains"]),
            {"人工智能", "大数据", "智能系统", "物联网"},
        )

    def test_candidate_runs_through_existing_normalizer_with_lineage(self) -> None:
        raw = candidate(
            "RAG算法工程师",
            "负责人工智能知识库与RAG服务，熟练掌握 Python、LangChain 和 Docker。",
        )
        record = self.bridge.normalize_candidate(
            raw,
            {"raw_job_id": "raw-1", "version_id": "raw-version-1"},
        )

        self.assertEqual(record["source_platform"], "public-careers")
        self.assertEqual(record["lineage"]["raw_job_id"], "raw-1")
        self.assertEqual(record["lineage"]["raw_job_version_id"], "raw-version-1")
        self.assertIn("人工智能", record["industry_scope"]["domains"])
        self.assertIn("Python", record["unique_skill_names"])
        self.assertEqual(record["dictionary_version"], "production")

    def test_batch_filters_off_scope_and_exact_duplicates(self) -> None:
        ai = candidate("机器学习工程师", "负责机器学习模型与 Python 服务开发。")
        result = self.bridge.normalize_batch(
            [
                ai,
                ai,
                candidate("行政专员", "负责会议安排和办公用品采购。", "identity-2"),
            ]
        )

        self.assertEqual(result["accepted_count"], 1)
        self.assertEqual(result["rejected_count"], 2)
        self.assertEqual(
            result["rejection_reasons"]["exact duplicate within request"], 1
        )

    def test_platform_api_exposes_explicit_cleaning_bridge(self) -> None:
        response = TestClient(app).post(
            "/api/v1/sources/normalize",
            json={
                "records": [
                    candidate(
                        "物联网开发工程师",
                        "负责 MQTT 设备接入和 KubeEdge 边缘计算，使用 Python 开发。",
                    )
                ]
            },
        )

        self.assertEqual(response.status_code, 200)
        payload = response.json()["data"]
        self.assertEqual(payload["accepted_count"], 1)
        self.assertIn("物联网", payload["records"][0]["industry_scope"]["domains"])


if __name__ == "__main__":
    unittest.main()
