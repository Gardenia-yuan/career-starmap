import asyncio
import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from src.platform import api
from src.platform.review_store import ReviewStore
from src.platform.service import PlatformService, PlatformServiceUnavailable
from src.recommendation.learning_path import LearningPathService
from src.resume.parser import MAX_FILE_BYTES, ResumeServiceUnavailable

ROOT = Path(__file__).resolve().parents[1]


class PlatformApiTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(api.app)
        cls.target = json.loads(
            (ROOT / "examples" / "system_demo" / "target_role.json").read_text(
                encoding="utf-8"
            )
        )

    def test_health_and_dashboard_are_available(self) -> None:
        health = self.client.get("/health")
        self.assertEqual(health.status_code, 200)
        self.assertEqual(health.json()["data"]["layers"], 7)
        self.assertEqual(health.json()["data"]["resume_document_parser"], "builtin")
        self.assertTrue(health.json()["data"]["resume_document_parser_ready"])
        self.assertTrue(all(health.json()["data"]["services"].values()))

        dashboard = self.client.get("/")
        self.assertEqual(dashboard.status_code, 200)
        self.assertIn("职海星图", dashboard.text)
        self.assertIn('type="file"', dashboard.text)
        self.assertIn("/static/app.js", dashboard.text)

        script = self.client.get("/static/app.js")
        self.assertEqual(script.status_code, 200)
        self.assertIn("/api/v1/resumes/upload", script.text)

    def test_resume_match_learning_path_closed_loop(self) -> None:
        resume = (
            "本科，4年人工智能应用开发经验。\n"
            "熟练掌握 Python 和 FastAPI，熟悉 Docker、SQL 与 Git。\n"
            "使用 RAG 构建企业知识库。"
        )
        parsed_response = self.client.post(
            "/api/v1/resumes/parse-text", json={"text": resume}
        )
        self.assertEqual(parsed_response.status_code, 200)
        profile = parsed_response.json()["data"]
        self.assertEqual(profile["schema_version"], "1.1")
        self.assertEqual(profile["experience_years"], 4.0)
        self.assertEqual(profile["document_parser"], "builtin")
        self.assertIsNone(profile["document_parser_version"])
        self.assertEqual(profile["document_parser_status"], "builtin")
        levels = {skill["name"]: skill["level"] for skill in profile["skills"]}
        self.assertEqual(levels["Python"], "proficient")
        self.assertEqual(levels["Docker"], "familiar")

        diagnosed = self.client.post(
            "/api/v1/matches/diagnose",
            json={"resume_profile": profile, "target_role": self.target},
        )
        self.assertEqual(diagnosed.status_code, 200)
        result = diagnosed.json()["data"]
        self.assertIn("LangChain", result["match"]["missing_required_skills"])
        self.assertIn("Kubernetes", result["match"]["excluded_pending_skills"])
        self.assertEqual(result["learning_path"]["steps"][-1]["skill"], "LangChain")

    def test_diagnosis_contains_dependency_aware_learning_path(self) -> None:
        diagnosed = self.client.post(
            "/api/v1/matches/diagnose",
            json={
                "resume_profile": {"skills": ["Python"]},
                "target_role": {
                    "role_name": "RAG 工程师",
                    "required_skills": [{"skill": "RAG", "status": "已验证"}],
                },
            },
        )

        self.assertEqual(diagnosed.status_code, 200)
        path = diagnosed.json()["data"]["learning_path"]
        for field in ("steps", "groups", "dependency_edges", "features", "resources"):
            self.assertIn(field, path)
        self.assertTrue(path["groups"])
        self.assertTrue(path["dependency_edges"])

    def test_learning_routes_share_service_and_map_dependency_cycles_to_422(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            dependencies = root / "dependencies.json"
            dependencies.write_text(
                json.dumps(
                    {
                        "relations": [
                            {"prerequisite": "A", "dependent": "B"},
                            {"prerequisite": "B", "dependent": "A"},
                        ]
                    }
                ),
                encoding="utf-8",
            )
            service = LearningPathService(
                dependency_path=dependencies,
                descriptions_path=root / "missing-descriptions.json",
                resources_path=root / "missing-resources.json",
                embedding_path=root / "missing-embeddings.json",
            )
            previous = api.SERVICE.learning_paths
            api.SERVICE.learning_paths = service
            try:
                direct = self.client.post(
                    "/api/v1/learning-paths",
                    json={
                        "match_result": {
                            "role_name": "Cycle role",
                            "missing_required_skills": ["A"],
                        },
                        "known_skills": [],
                    },
                )
                diagnosed = self.client.post(
                    "/api/v1/matches/diagnose",
                    json={
                        "resume_profile": {"skills": []},
                        "target_role": {
                            "role_name": "Cycle role",
                            "required_skills": [
                                {"skill": "A", "status": "已验证"}
                            ],
                        },
                    },
                )
            finally:
                api.SERVICE.learning_paths = previous

        for response in (direct, diagnosed):
            self.assertEqual(response.status_code, 422)
            self.assertIn("Cyclic dependency", response.json()["detail"])
            self.assertNotIn("Traceback", response.text)

    def test_learning_routes_map_unavailable_shared_service_to_503(self) -> None:
        def unavailable_factory() -> LearningPathService:
            raise PlatformServiceUnavailable("学习目录初始化失败")

        for factory in (lambda: None, unavailable_factory):
            with self.subTest(factory=factory.__name__):
                service = PlatformService(learning_path_factory=factory)
                previous = api.SERVICE
                api.SERVICE = service
                try:
                    health = self.client.get("/health")
                    parsed = self.client.post(
                        "/api/v1/resumes/parse-text",
                        json={"text": "本科，熟练掌握 Python。"},
                    )
                    direct = self.client.post(
                        "/api/v1/learning-paths",
                        json={
                            "match_result": {
                                "role_name": "RAG 工程师",
                                "missing_required_skills": ["RAG"],
                            }
                        },
                    )
                    diagnosed = self.client.post(
                        "/api/v1/matches/diagnose",
                        json={
                            "resume_profile": {"skills": ["Python"]},
                            "target_role": {
                                "role_name": "RAG 工程师",
                                "required_skills": [
                                    {"skill": "RAG", "status": "已验证"}
                                ],
                            },
                        },
                    )
                finally:
                    api.SERVICE = previous

                self.assertEqual(health.status_code, 200)
                self.assertFalse(health.json()["data"]["learning_path_ready"])
                self.assertEqual(parsed.status_code, 200)
                for response in (direct, diagnosed):
                    self.assertEqual(response.status_code, 503)
                    self.assertEqual(
                        response.json()["detail"],
                        "学习路径服务暂时不可用",
                    )
                    self.assertNotIn("Traceback", response.text)

    def test_learning_path_factory_does_not_hide_programming_failures(self) -> None:
        def broken_factory() -> LearningPathService:
            raise RuntimeError("unexpected learning factory bug")

        with self.assertRaisesRegex(RuntimeError, "unexpected learning factory bug"):
            PlatformService(learning_path_factory=broken_factory)

    def test_graph_and_trust_endpoints_preserve_evidence_policy(self) -> None:
        graph = self.client.post(
            "/api/v1/graph/preview", json={"job_definition": self.target}
        )
        self.assertEqual(graph.status_code, 200)
        relationships = graph.json()["data"]["relationships"]
        pending = [
            relation
            for relation in relationships
            if relation["properties"].get("status") == "待审核"
        ]
        self.assertTrue(pending)
        self.assertTrue(all(item["type"] == "CANDIDATE_REQUIRES" for item in pending))

        records = [
            {
                "source_platform": "平台A",
                "company": "甲公司",
                "published_at": "2026-07-01",
                "description": "熟练掌握Python并具有RAG开发经验",
            },
            {
                "source_platform": "平台B",
                "company": "乙公司",
                "published_at": "2026-07-02",
                "description": "掌握Python，具备RAG项目经验",
            },
        ]
        trust = self.client.post("/api/v1/trust/assess", json={"records": records})
        self.assertEqual(trust.status_code, 200)
        self.assertGreaterEqual(trust.json()["data"]["source_diversity"], 0.5)

    def test_review_workflow_exposes_version_conflict_and_audit(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            previous = api.REVIEW_STORE
            api.REVIEW_STORE = ReviewStore(Path(directory) / "review.db")
            try:
                created = self.client.post(
                    "/api/v1/reviews",
                    json={
                        "item_type": "job_definition",
                        "payload": {"role_name": "知识库工程师"},
                    },
                )
                self.assertEqual(created.status_code, 201)
                item = created.json()["data"]
                updated = self.client.patch(
                    f"/api/v1/reviews/{item['item_id']}",
                    json={
                        "expected_version": 1,
                        "status": "approved",
                        "reviewer_note": "证据已复核",
                        "payload_patch": {"approved_by": "reviewer"},
                    },
                )
                self.assertEqual(updated.status_code, 200)
                self.assertEqual(updated.json()["data"]["version"], 2)

                conflict = self.client.patch(
                    f"/api/v1/reviews/{item['item_id']}",
                    json={
                        "expected_version": 1,
                        "status": "rejected",
                        "reviewer_note": "过期提交",
                    },
                )
                self.assertEqual(conflict.status_code, 409)
                audit = self.client.get(f"/api/v1/reviews/{item['item_id']}/audit")
                self.assertEqual(len(audit.json()["data"]), 2)
            finally:
                api.REVIEW_STORE = previous

    def test_unsupported_resume_upload_returns_safe_validation_error(self) -> None:
        supported = self.client.post(
            "/api/v1/resumes/upload",
            files={
                "file": (
                    "resume.txt",
                    "本科，3年Python开发经验。熟练掌握 Python。".encode(),
                    "text/plain",
                )
            },
        )
        self.assertEqual(supported.status_code, 200)
        self.assertEqual(supported.json()["data"]["experience_years"], 3.0)
        self.assertEqual(supported.json()["data"]["document_parser"], "builtin")

        response = self.client.post(
            "/api/v1/resumes/upload",
            files={"file": ("resume.exe", b"not-a-resume", "application/octet-stream")},
        )
        self.assertEqual(response.status_code, 422)
        self.assertIn("仅支持", response.json()["detail"])

        with patch.object(
            api.SERVICE,
            "parse_resume_file",
            side_effect=ResumeServiceUnavailable("增强文档解析服务不可用"),
        ):
            unavailable = self.client.post(
                "/api/v1/resumes/upload",
                files={"file": ("resume.pdf", b"%PDF-1.7", "application/pdf")},
            )
        self.assertEqual(unavailable.status_code, 503)
        self.assertEqual(unavailable.json()["detail"], "增强文档解析服务不可用")

        with (
            patch.object(api, "RESUME_UPLOAD_LIMITER", asyncio.Semaphore(0)),
            patch.object(api, "RESUME_UPLOAD_QUEUE_TIMEOUT_SECONDS", 0.001),
        ):
            busy = self.client.post(
                "/api/v1/resumes/upload",
                files={"file": ("resume.pdf", b"%PDF-1.7", "application/pdf")},
            )
        self.assertEqual(busy.status_code, 429)
        self.assertEqual(busy.headers["retry-after"], "2")

        timeout_limiter = asyncio.Semaphore(1)
        with (
            patch.object(api, "RESUME_UPLOAD_LIMITER", timeout_limiter),
            patch.object(api, "RESUME_UPLOAD_TOTAL_TIMEOUT_SECONDS", 0.001),
            patch.object(
                api.SERVICE,
                "parse_resume_file",
                side_effect=lambda *_: time.sleep(0.02),
            ),
        ):
            timed_out = self.client.post(
                "/api/v1/resumes/upload",
                files={"file": ("resume.pdf", b"%PDF-1.7", "application/pdf")},
            )
            time.sleep(0.03)
        self.assertEqual(timed_out.status_code, 504)
        self.assertFalse(timeout_limiter.locked())

    def test_json_and_markdown_resume_uploads_preserve_api_contract(self) -> None:
        imported = self.client.post(
            "/api/v1/resumes/upload",
            files={
                "file": (
                    "resume.json",
                    b'{"skills":["Python"],"education_level":"Bachelor"}',
                    "application/json",
                )
            },
        )
        self.assertEqual(imported.status_code, 200)
        self.assertEqual(imported.json()["code"], 200)
        self.assertEqual(imported.json()["data"]["source_type"], "json")
        self.assertNotIn("raw_text", imported.json()["data"])

        markdown = self.client.post(
            "/api/v1/resumes/upload",
            files={
                "file": (
                    "resume.md",
                    "# Resume\n本科，3年Python开发经验。".encode(),
                    "text/markdown",
                )
            },
        )
        self.assertEqual(markdown.status_code, 200)
        self.assertEqual(markdown.json()["data"]["source_type"], "md")

    def test_malformed_json_upload_returns_safe_validation_error(self) -> None:
        response = self.client.post(
            "/api/v1/resumes/upload",
            files={"file": ("resume.json", b'{"skills":[}', "application/json")},
        )

        self.assertEqual(response.status_code, 422)
        self.assertIn("JSON", response.json()["detail"])
        self.assertNotIn("Traceback", response.text)

    def test_supported_extension_remains_authoritative_over_content_type(self) -> None:
        response = self.client.post(
            "/api/v1/resumes/upload",
            files={"file": ("resume.json", b'{"skills":[]}', "text/html")},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["data"]["source_type"], "json")

    def test_legacy_pdf_docx_content_types_reach_existing_parser(self) -> None:
        parsed = {
            "schema_version": "1.1",
            "source_type": "pdf",
            "skills": [],
        }
        with patch.object(api.SERVICE, "parse_resume_file", return_value=parsed):
            for filename, media_type in (
                ("resume.pdf", "application/x-pdf"),
                ("resume.docx", "binary/octet-stream"),
            ):
                with self.subTest(filename=filename, media_type=media_type):
                    response = self.client.post(
                        "/api/v1/resumes/upload",
                        files={"file": (filename, b"legacy-document", media_type)},
                    )
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.json()["data"], parsed)

    def test_json_upload_preserves_resume_size_limit(self) -> None:
        oversized = b'{"skills":[],"padding":"' + (b"x" * MAX_FILE_BYTES) + b'"}'

        response = self.client.post(
            "/api/v1/resumes/upload",
            files={"file": ("resume.json", oversized, "application/json")},
        )

        self.assertEqual(response.status_code, 422)
        self.assertIn("10MB", response.json()["detail"])

    def test_malformed_json_constants_and_unicode_return_422(self) -> None:
        for payload in (
            b'{"skills":[],"score":NaN}',
            b'{"skills":[],"education_level":"\\ud800"}',
        ):
            with self.subTest(payload=payload):
                response = self.client.post(
                    "/api/v1/resumes/upload",
                    files={"file": ("resume.json", payload, "application/json")},
                )
                self.assertEqual(response.status_code, 422)
                self.assertNotIn("Traceback", response.text)

    def test_wrong_nested_types_and_oversized_numbers_return_422(self) -> None:
        oversized = b"9" * 1000
        payloads = (
            b'{"skills":[{"name":"Python","level":[]}]}',
            b'{"skills":[{"name":"Python","level":{}}]}',
            b'{"skills":[{"name":"Python","confidence":' + oversized + b"}]}",
            b'{"skills":[],"experience_years":' + oversized + b"}",
            b'{"skills":[],"parse_confidence":' + oversized + b"}",
        )
        with TestClient(api.app, raise_server_exceptions=False) as safe_client:
            for payload in payloads:
                with self.subTest(payload=payload[:80]):
                    response = safe_client.post(
                        "/api/v1/resumes/upload",
                        files={"file": ("resume.json", payload, "application/json")},
                    )
                    self.assertEqual(response.status_code, 422)
                    self.assertNotIn("Traceback", response.text)

    def test_invalid_and_extra_token_date_ranges_return_422(self) -> None:
        for years in (
            "2024-13 - 2025-01",
            "2024-01 - 2023-01 - 2025-01",
            "2020-13至今",
            "2020至今额外",
            "2020至Present extra",
            "2020至Current-2025",
            "2020-今",
        ):
            with self.subTest(years=years):
                payload = json.dumps(
                    {
                        "skills": ["Python"],
                        "work_experience": [{"company": "A", "years": years}],
                    }
                ).encode()
                response = self.client.post(
                    "/api/v1/resumes/upload",
                    files={"file": ("resume.json", payload, "application/json")},
                )
                self.assertEqual(response.status_code, 422)

    def test_natural_chinese_current_date_ranges_return_200(self) -> None:
        for years in (
            "2020至今",
            "2020-01至今",
            "2020年1月至今",
            "2020至Present",
            "2020至Current",
            "2020 - Present",
            "2020 - Current",
            "2020-至今",
        ):
            with self.subTest(years=years):
                payload = json.dumps(
                    {
                        "skills": ["Python"],
                        "work_experience": [{"company": "A", "years": years}],
                    },
                    ensure_ascii=False,
                ).encode()
                response = self.client.post(
                    "/api/v1/resumes/upload",
                    files={"file": ("resume.json", payload, "application/json")},
                )
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["data"]["source_type"], "json")


if __name__ == "__main__":
    unittest.main()
