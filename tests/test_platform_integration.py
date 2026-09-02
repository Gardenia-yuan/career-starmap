"""Black-box tests for the thin platform integration and contract layer.

These tests deliberately exercise only adapters and newly added closed-loop
services.  They do not duplicate or replace the extraction, discovery, RAG, or
knowledge-graph algorithms owned by the individual modules.
"""

from __future__ import annotations

import csv
import io
import json
import tempfile
import unittest
import zipfile
from datetime import date, datetime, timezone
from pathlib import Path
from xml.sax.saxutils import escape

from src.integration.knowledge_graph_adapter import (
    normalized_jd_to_graph_payload,
    normalized_jd_to_graph_record,
)
from src.integration.contracts import canonical_normalized_jd
from src.integration.rag_adapter import (
    normalized_jd_to_rag_record,
    rag_definition_to_graph_payload,
)
from src.integration.source_hub_adapter import candidate_to_normalization_envelope
from src.integration.trust import assess_evidence_group
from src.matching.service import MatchingService
from src.platform.review_store import ReviewConflict, ReviewStore
from src.recommendation.learning_path import LearningPathService
from src.resume.parser import MAX_TEXT_CHARS, ResumeParseError, ResumeParser


PROJECT_ROOT = Path(__file__).resolve().parents[1]
CONTRACT_ROOT = PROJECT_ROOT / "contracts"
DEVELOPMENT_ROOT = PROJECT_ROOT / "data" / "evaluation" / "development"


def _normalized_record(lineage: dict[str, object]) -> dict[str, object]:
    """Representative output of the existing cross-year normalizer."""

    return {
        "jd_id": "JD2026_INTEGRATION_001",
        "year": 2026,
        "raw_job_title": "企业知识库研发工程师",
        "standard_job_id": "JOB_RAG_ENGINEER",
        "standard_job_name": "RAG工程师",
        "job_family": "大模型应用",
        "company": "星图科技",
        "city": "北京",
        "district": "海淀区",
        "salary_min": 20000,
        "salary_max": 35000,
        "cleaned_description": "负责企业知识库、RAG检索和Python服务开发。",
        "normalized_education": "本科",
        "normalized_experience": "3年以上",
        "recruitment_count": 2,
        "source_platform": "公开招聘平台A",
        "source_name": "公开招聘平台A",
        "source_type": "api",
        "source_url": "https://example.test/jobs/42",
        "published_at": "2026-07-18",
        "dictionary_version": "v3_frozen",
        "extraction_confidence": 0.91,
        "unique_skill_names": ["Python", "RAG"],
        "normalized_skills": [
            {
                "skill_id": "SKILL_PYTHON",
                "standard_name": "Python",
                "category": "编程语言",
                "evidence": "需要熟练使用 Python",
                "confidence": 0.93,
            },
            {
                "skill_id": "SKILL_PYTORCH",
                "standard_name": "PyTorch",
                "category": "AI框架与计算库",
                "evidence": "熟悉 PyTorch 框架",
                "confidence": 0.92,
            },
            {
                "skill_id": "SKILL_GIT",
                "standard_name": "Git",
                "category": "开发运维工具",
                "evidence": "使用 Git 协作",
                "confidence": 0.91,
            },
            {"skill_id": "SKILL_RAG", "standard_name": "RAG", "confidence": 0.90},
        ],
        "normalized_responsibilities": [
            {
                "responsibility_id": "RESP_KB",
                "standard_name": "企业知识库研发",
                "evidence": "负责企业知识库研发",
                "confidence": 0.94,
            }
        ],
        "normalized_scenarios": [
            {
                "scenario_id": "SCENE_ENTERPRISE_KB",
                "standard_name": "企业知识库",
                "evidence": "面向企业知识库场景",
                "confidence": 0.89,
            }
        ],
        "lineage": lineage,
    }


def _docx_bytes(paragraphs: list[str]) -> bytes:
    """Create the minimal in-memory DOCX structure consumed by ResumeParser."""

    body = "".join(
        f"<w:p><w:r><w:t>{escape(paragraph)}</w:t></w:r></w:p>"
        for paragraph in paragraphs
    )
    document = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/'
        f'wordprocessingml/2006/main"><w:body>{body}</w:body></w:document>'
    )
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("word/document.xml", document)
    return buffer.getvalue()


class PlatformAdapterIntegrationTests(unittest.TestCase):
    def test_source_lineage_survives_rag_and_knowledge_graph_adapters(self) -> None:
        candidate = {
            "source_name": "public-demo",
            "source_type": "api",
            "source_url": "https://example.test/jobs/42",
            "fetched_at": datetime(2026, 7, 20, 8, 30, tzinfo=timezone.utc),
            "fetch_status": "success",
            "title_raw": "企业知识库研发工程师",
            "company_raw": "星图科技",
            "location_raw": "北京·海淀区",
            "publish_time_raw": "2026-07-18",
            "full_text": "负责企业知识库、RAG检索和Python服务开发。",
            "structured_data": {
                "education": "本科",
                "experience": "3年以上",
                "min_salary": 20000,
                "max_salary": 35000,
            },
            "identity_hash": "identity-hash-42",
            "content_hash": "content-hash-v3",
        }
        persisted = {"raw_job_id": "raw_job_42", "version_id": "raw_version_3"}

        envelope = candidate_to_normalization_envelope(candidate, persisted)
        self.assertEqual(envelope.year, 2026)
        self.assertEqual(envelope.source_row["工作城市"], "北京")
        self.assertEqual(envelope.source_row["工作区域"], "海淀区")
        self.assertEqual(envelope.source_row["职位描述"], candidate["full_text"])
        self.assertEqual(envelope.lineage.raw_job_id, "raw_job_42")
        self.assertEqual(envelope.lineage.raw_job_version_id, "raw_version_3")

        normalized_stub = {"jd_id": "JD2026_INTEGRATION_001", "year": 2026}
        lineage = envelope.lineage.attach_normalized(normalized_stub).to_dict()
        normalized = _normalized_record(lineage)
        contract = canonical_normalized_jd(normalized)
        normalized_schema = json.loads(
            (CONTRACT_ROOT / "normalized_jd.schema.json").read_text(encoding="utf-8")
        )
        self.assertTrue(set(normalized_schema["required"]).issubset(contract))
        rag_record = normalized_jd_to_rag_record(normalized)
        graph_record = normalized_jd_to_graph_record(normalized)
        graph_payload = normalized_jd_to_graph_payload(normalized)

        expected = {
            "raw_job_id": "raw_job_42",
            "raw_job_version_id": "raw_version_3",
            "source_identity_hash": "identity-hash-42",
            "source_content_hash": "content-hash-v3",
            "normalized_jd_id": "JD2026_INTEGRATION_001",
            "evidence_id": "JD2026_INTEGRATION_001",
            "graph_job_key": "job:JD2026_INTEGRATION_001",
        }
        for key, value in expected.items():
            self.assertEqual(contract["lineage"][key], value)
            self.assertEqual(rag_record["lineage"][key], value)
            self.assertEqual(graph_record["lineage"][key], value)
            self.assertEqual(graph_payload["lineage"][key], value)

        self.assertEqual(rag_record["title"], "RAG工程师")
        self.assertEqual(contract["normalized_jd_id"], "JD2026_INTEGRATION_001")
        self.assertEqual(
            [item["standard_name"] for item in contract["skills"]],
            ["Python", "PyTorch", "Git", "RAG"],
        )
        self.assertEqual(rag_record["provider"], "公开招聘平台A")
        self.assertEqual(graph_record["job_key"], expected["graph_job_key"])
        self.assertEqual(graph_record["skills"], ["Python", "PyTorch", "Git", "RAG"])
        evidence = next(node for node in graph_payload["nodes"] if node["label"] == "Evidence")
        self.assertEqual(evidence["key"], expected["evidence_id"])
        self.assertEqual(evidence["properties"]["raw_job_version_id"], "raw_version_3")

        failed = dict(candidate, fetch_status="failed")
        with self.assertRaisesRegex(ValueError, "failed acquisition"):
            candidate_to_normalization_envelope(failed, persisted)

    def test_normalized_jd_graph_uses_typed_entities_and_traceable_edges(self) -> None:
        normalized = _normalized_record(
            {
                "raw_job_id": "raw_job_42",
                "raw_job_version_id": "raw_version_3",
                "source_identity_hash": "identity-hash-42",
                "source_content_hash": "content-hash-v3",
                "normalized_jd_id": "JD2026_INTEGRATION_001",
                "evidence_id": "JD2026_INTEGRATION_001",
                "graph_job_key": "job:JD2026_INTEGRATION_001",
            }
        )

        contract = canonical_normalized_jd(normalized)
        payload = normalized_jd_to_graph_payload(normalized)

        self.assertEqual(
            contract["responsibilities"][0]["standard_name"],
            "企业知识库研发",
        )
        self.assertEqual(contract["scenarios"][0]["standard_name"], "企业知识库")
        self.assertEqual(contract["source"]["url"], "https://example.test/jobs/42")

        nodes = {(node["label"], node["properties"].get("name")): node for node in payload["nodes"]}
        self.assertIn(("Job", "RAG工程师"), nodes)
        self.assertIn(("Domain", "大模型应用"), nodes)
        self.assertIn(("Skill", "Python"), nodes)
        self.assertIn(("Framework", "PyTorch"), nodes)
        self.assertIn(("Tool", "Git"), nodes)
        self.assertIn(("Responsibility", "企业知识库研发"), nodes)
        self.assertIn(("Scenario", "企业知识库"), nodes)
        self.assertIn(("DataSource", "公开招聘平台A"), nodes)
        self.assertNotIn(("Position", "RAG工程师"), nodes)
        self.assertTrue(
            all(
                node["properties"].get("name")
                for node in payload["nodes"]
                if node["label"] in {"Evidence", "JobPosting"}
            )
        )

        relation_types = {relation["type"] for relation in payload["relationships"]}
        self.assertTrue(
            {
                "BELONGS_TO",
                "REQUIRES",
                "USES_FRAMEWORK",
                "USES_TOOL",
                "HAS_RESPONSIBILITY",
                "APPLIES_IN",
                "FROM_SOURCE",
            }.issubset(relation_types)
        )
        self.assertTrue(
            any(
                relation["type"] == "FROM_SOURCE"
                and relation["from"]["label"] == "Job"
                and relation["to"]["label"] == "DataSource"
                for relation in payload["relationships"]
            )
        )
        ability_relations = [
            relation
            for relation in payload["relationships"]
            if relation["type"]
            in {"REQUIRES", "USES_FRAMEWORK", "USES_TOOL", "HAS_RESPONSIBILITY", "APPLIES_IN"}
        ]
        self.assertTrue(ability_relations)
        self.assertTrue(
            all(
                relation["properties"]["evidence_ids"]
                and relation["properties"]["source_url"]
                for relation in ability_relations
            )
        )

    def test_rag_pending_skill_never_becomes_a_formal_graph_edge(self) -> None:
        definition = {
            "role_name": "RAG工程师",
            "generation_mode": "llm_double_agent_verified",
            "validation_policy": "证据约束",
            "evidence_summary": {"evidence_ids": ["JD_A", "JD_B"]},
            "required_skills": [
                {
                    "skill": "Python",
                    "status": "已验证",
                    "confidence": 0.92,
                    "evidence_ids": ["JD_A", "JD_B"],
                    "snippets": ["精通Python"],
                },
                {
                    "skill": "未核验框架",
                    "status": "待审核",
                    "confidence": 0.99,
                    "evidence_ids": ["JD_A"],
                    "snippets": ["模型提出但证据不足"],
                },
            ],
            "bonus_skills": [],
            "core_responsibilities": [
                {
                    "text": "构建未经核验的通用智能平台",
                    "status": "待审核",
                    "evidence_ids": [],
                }
            ],
            "typical_scenarios": [
                {"text": "企业知识库", "status": "已验证", "evidence_ids": ["JD_A"]}
            ],
        }

        payload = rag_definition_to_graph_payload(definition)
        skills = {
            node["properties"]["name"]: node["key"]
            for node in payload["nodes"]
            if node["label"] == "Skill"
        }
        formal_targets = {
            relation["to"]["key"]
            for relation in payload["relationships"]
            if relation["type"] == "REQUIRES"
        }
        candidate_targets = {
            relation["to"]["key"]
            for relation in payload["relationships"]
            if relation["type"] == "CANDIDATE_REQUIRES"
        }
        self.assertIn(skills["Python"], formal_targets)
        self.assertNotIn(skills["未核验框架"], formal_targets)
        self.assertIn(skills["未核验框架"], candidate_targets)
        self.assertTrue(
            any(
                relation["type"] == "CANDIDATE_HAS_RESPONSIBILITY"
                for relation in payload["relationships"]
            )
        )
        self.assertTrue(
            any(
                relation["type"] == "APPLIES_IN"
                for relation in payload["relationships"]
            )
        )


class TrustAssessmentIntegrationTests(unittest.TestCase):
    def test_trust_rewards_independent_corroboration_and_flags_duplicates(self) -> None:
        reference = date(2026, 7, 25)
        strong = assess_evidence_group(
            [
                {
                    "title": "RAG工程师",
                    "company": "甲公司",
                    "description": "负责Python与RAG平台开发",
                    "provider": "平台A",
                    "published_at": "2026-07-01",
                    "content_hash": "hash-a",
                },
                {
                    "title": "知识库工程师",
                    "company": "乙公司",
                    "description": "负责向量数据库与检索服务",
                    "provider": "平台B",
                    "published_at": "2026-07-02",
                    "content_hash": "hash-b",
                },
            ],
            reference_date=reference,
        )
        weak_row = {
            "title": "RAG工程师",
            "company": "甲公司",
            "description": "复制的岗位描述",
            "provider": "平台A",
            "published_at": "2026-07-01",
            "content_hash": "same-hash",
        }
        weak = assess_evidence_group([weak_row, dict(weak_row)], reference_date=reference)

        self.assertEqual(strong.source_count, 2)
        self.assertEqual(strong.company_count, 2)
        self.assertEqual(strong.duplicate_independence, 1.0)
        self.assertGreater(strong.overall_score, weak.overall_score)
        self.assertIn("疑似复制JD占比较高", weak.flags)
        self.assertIn("缺少跨来源交叉验证", weak.flags)
        self.assertIn("证据集中于单一企业", weak.flags)


class ResumeMatchingLearningPathTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.parser = ResumeParser(dictionary_version="production")

    def test_txt_resume_redacts_pii_and_extracts_experience_and_skill_levels(self) -> None:
        text = (
            "本科，5年开发经验。精通 Python，联系邮箱 zhang@example.com，"
            "手机号 13800138000，身份证 11010519491231002X；熟练掌握 Docker。"
        )
        profile = self.parser.parse_bytes(text.encode("utf-8"), filename="resume.txt")
        serialized = json.dumps(profile.to_dict(), ensure_ascii=False)
        by_name = {skill.name: skill for skill in profile.skills}

        self.assertEqual(profile.source_type, "txt")
        self.assertEqual(profile.education_level, "本科")
        self.assertEqual(profile.experience_years, 5.0)
        self.assertEqual(by_name["Python"].level, "expert")
        self.assertEqual(by_name["Docker"].level, "proficient")
        self.assertNotIn("zhang@example.com", serialized)
        self.assertNotIn("13800138000", serialized)
        self.assertNotIn("11010519491231002X", serialized)
        self.assertIn("[邮箱已脱敏]", serialized)
        self.assertIn("[手机号已脱敏]", serialized)
        self.assertIn("[证件号已脱敏]", serialized)

    def test_in_memory_docx_is_parsed_without_persisting_raw_resume(self) -> None:
        payload = _docx_bytes(
            [
                "硕士，3年工作经验。",
                "熟悉 Python，了解 Docker。邮箱 docx@example.com。",
            ]
        )
        profile = self.parser.parse_bytes(payload, filename="candidate.docx")
        serialized = json.dumps(profile.to_dict(), ensure_ascii=False)
        levels = {skill.name: skill.level for skill in profile.skills}

        self.assertEqual(profile.source_type, "docx")
        self.assertEqual(profile.education_level, "硕士")
        self.assertEqual(profile.experience_years, 3.0)
        self.assertEqual(levels["Python"], "familiar")
        self.assertEqual(levels["Docker"], "basic")
        self.assertNotIn("docx@example.com", serialized)
        self.assertNotIn("raw_text", profile.to_dict())

    def test_resume_parser_rejects_text_bombs_and_docx_entities(self) -> None:
        with self.assertRaisesRegex(ResumeParseError, "20万字符"):
            self.parser.parse_text("Python" + "a" * MAX_TEXT_CHARS)

        payload = io.BytesIO()
        with zipfile.ZipFile(payload, "w", compression=zipfile.ZIP_DEFLATED) as archive:
            archive.writestr(
                "word/document.xml",
                '<!DOCTYPE x [<!ENTITY bomb "Python">]>'
                '<w:document xmlns:w="http://schemas.openxmlformats.org/'
                'wordprocessingml/2006/main"><w:body><w:p><w:r><w:t>'
                '&bomb;</w:t></w:r></w:p></w:body></w:document>',
            )
        with self.assertRaisesRegex(ResumeParseError, "XML实体"):
            self.parser.parse_bytes(payload.getvalue(), filename="unsafe.docx")

    def test_matching_excludes_pending_skills_and_learning_path_uses_verified_gaps(self) -> None:
        profile = {
            "skills": [{"name": "Python", "level": "proficient", "confidence": 0.9}],
            "education_level": "本科",
            "experience_years": 4.0,
            "parse_confidence": 0.9,
        }
        target = {
            "role_name": "RAG工程师",
            "required_skills": [
                {
                    "skill": "Python",
                    "status": "已验证",
                    "confidence": 0.95,
                    "minimum_level": "familiar",
                    "evidence_ids": ["JD_PY"],
                },
                {
                    "skill": "RAG",
                    "status": "已验证",
                    "confidence": 0.90,
                    "evidence_ids": ["JD_RAG"],
                },
                {
                    "skill": "Kubernetes",
                    "status": "待审核",
                    "confidence": 1.0,
                    "evidence_ids": ["JD_PENDING"],
                },
            ],
            "bonus_skills": [],
        }
        target_without_pending = dict(
            target,
            required_skills=target["required_skills"][:2],
        )

        result = MatchingService().match(profile, target)
        control = MatchingService().match(profile, target_without_pending)
        self.assertEqual(result.score, control.score)
        self.assertEqual(result.missing_required_skills, ["RAG"])
        self.assertEqual(result.excluded_pending_skills, ["Kubernetes"])
        self.assertNotIn("JD_PENDING", result.target_evidence_ids)
        self.assertIn("待审核能力未计分", result.explanation)

        path = LearningPathService().build(result, known_skills=["Python"])
        ordered_skills = [step.skill for step in path.steps]
        self.assertIn("向量数据库", ordered_skills)
        self.assertIn("LLM", ordered_skills)
        self.assertIn("RAG", ordered_skills)
        self.assertNotIn("Kubernetes", ordered_skills)
        self.assertLess(ordered_skills.index("向量数据库"), ordered_skills.index("RAG"))
        self.assertLess(ordered_skills.index("LLM"), ordered_skills.index("RAG"))
        self.assertEqual(path.evidence_ids, ["JD_PY", "JD_RAG"])
        self.assertIn("待审核能力不进入必修路径", path.note)

        with self.assertRaisesRegex(ValueError, "verified required skill"):
            MatchingService().match(
                profile,
                {"role_name": "无证据岗位", "required_skills": ["Python"]},
            )


class ReviewContractAndDatasetTests(unittest.TestCase):
    def test_review_store_rejects_a_stale_concurrent_revision(self) -> None:
        with tempfile.TemporaryDirectory() as temporary:
            database = Path(temporary) / "reviews.sqlite3"
            first_client = ReviewStore(database)
            second_client = ReviewStore(database)
            created = first_client.create(
                item_type="job_definition",
                payload={"role_name": "RAG工程师"},
                status="pending",
            )
            first_snapshot = first_client.get(created["item_id"])
            second_snapshot = second_client.get(created["item_id"])

            approved = first_client.revise(
                created["item_id"],
                expected_version=first_snapshot["version"],
                status="approved",
                reviewer_note="证据充分",
            )
            with self.assertRaisesRegex(ReviewConflict, "version conflict"):
                second_client.revise(
                    created["item_id"],
                    expected_version=second_snapshot["version"],
                    status="rejected",
                    reviewer_note="过期客户端提交",
                )

            self.assertEqual(approved["version"], 2)
            self.assertEqual(second_client.get(created["item_id"])["status"], "approved")
            audit = first_client.audit(created["item_id"])
            self.assertEqual([entry["to_version"] for entry in audit], [1, 2])

    def test_contract_json_files_are_readable_and_structurally_complete(self) -> None:
        expected = {
            "normalized_jd.schema.json",
            "job_definition.schema.json",
            "graph_payload.schema.json",
            "resume_profile.schema.json",
        }
        actual = {path.name for path in CONTRACT_ROOT.glob("*.schema.json")}
        self.assertTrue(expected.issubset(actual))
        for name in sorted(expected):
            with self.subTest(contract=name):
                value = json.loads((CONTRACT_ROOT / name).read_text(encoding="utf-8"))
                self.assertEqual(value["$schema"], "https://json-schema.org/draft/2020-12/schema")
                self.assertTrue(value["$id"].endswith(name))
                self.assertEqual(value["type"], "object")
                self.assertIsInstance(value.get("required"), list)
                self.assertTrue(value["required"])
                if name == "resume_profile.schema.json":
                    profile = (
                        ResumeParser().parse_text("本科，3年Python开发经验。").to_dict()
                    )
                    self.assertEqual(
                        profile["schema_version"],
                        value["properties"]["schema_version"]["const"],
                    )
                    self.assertTrue(set(value["required"]).issubset(profile))
                    self.assertTrue(set(profile).issubset(value["properties"]))
                    self.assertIn(
                        profile["document_parser"],
                        value["properties"]["document_parser"]["enum"],
                    )
                    self.assertIn(
                        profile["document_parser_status"],
                        value["properties"]["document_parser_status"]["enum"],
                    )

    def test_development_evaluation_set_contains_at_least_one_hundred_rows(self) -> None:
        manifest = json.loads(
            (DEVELOPMENT_ROOT / "manifest.json").read_text(encoding="utf-8")
        )
        actual_total = 0
        declared_total = 0
        for item in manifest["files"]:
            path = PROJECT_ROOT / item["path"]
            with path.open("r", encoding="utf-8-sig", newline="") as handle:
                row_count = sum(1 for _ in csv.DictReader(handle))
            self.assertEqual(row_count, item["rows"], path.as_posix())
            actual_total += row_count
            declared_total += int(item["rows"])

        self.assertEqual(actual_total, declared_total)
        self.assertEqual(actual_total, manifest["total_unique_target_rows"])
        self.assertGreaterEqual(actual_total, 100)


if __name__ == "__main__":
    unittest.main()
