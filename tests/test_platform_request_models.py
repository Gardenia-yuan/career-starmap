from __future__ import annotations

import json
import unittest
from pathlib import Path

from fastapi.testclient import TestClient
from pydantic import ValidationError

from src.integration.rag_adapter import rag_definition_to_graph_payload
from src.matching.service import MatchingService
from src.platform.api import app
from src.platform.request_models import (
    AbilityChangesGraphPreviewRequest,
    DiagnoseRequest,
    GraphPreviewRequest,
    LearningPathRequest,
    NormalizedJDGraphPreviewRequest,
)

ROOT = Path(__file__).resolve().parents[1]


class PlatformRequestBoundaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = TestClient(app, raise_server_exceptions=False)

    def test_previously_unhandled_nested_inputs_return_422(self) -> None:
        cases = (
            (
                "/api/v1/matches/diagnose",
                {
                    "resume_profile": {"skills": [7]},
                    "target_role": {
                        "role_name": "RAG工程师",
                        "required_skills": [{"skill": "Python", "status": "approved"}],
                    },
                },
            ),
            (
                "/api/v1/matches/diagnose",
                {
                    "resume_profile": {"skills": [{"name": "Python"}]},
                    "target_role": {
                        "role_name": "RAG工程师",
                        "required_skills": [{"skill": "Python", "status": "approved"}],
                        "minimum_experience_years": -2,
                    },
                },
            ),
            (
                "/api/v1/learning-paths",
                {"match_result": {"level_gaps": [7]}},
            ),
            (
                "/api/v1/graph/preview",
                {
                    "job_definition": {
                        "role_name": "RAG工程师",
                        "required_skills": [7],
                    }
                },
            ),
        )
        for path, payload in cases:
            with self.subTest(path=path, payload=payload):
                response = self.client.post(path, json=payload)
                self.assertEqual(response.status_code, 422, response.text)

    def test_string_resume_skills_remain_known_to_learning_path(self) -> None:
        response = self.client.post(
            "/api/v1/matches/diagnose",
            json={
                "resume_profile": {
                    "skills": ["Python"],
                    "parse_confidence": 0.9,
                },
                "target_role": {
                    "role_name": "RAG工程师",
                    "required_skills": [
                        {
                            "skill": "RAG",
                            "status": "已验证",
                            "evidence_ids": ["JD_A"],
                        }
                    ],
                },
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        steps = response.json()["data"]["learning_path"]["steps"]
        self.assertNotIn("Python", [step["skill"] for step in steps])


class PlatformRequestModelTests(unittest.TestCase):
    def test_existing_diagnosis_and_graph_happy_paths_remain_mapping_compatible(
        self,
    ) -> None:
        target = json.loads(
            (ROOT / "examples" / "system_demo" / "target_role.json").read_text(
                encoding="utf-8"
            )
        )
        request = DiagnoseRequest.model_validate(
            {
                "resume_profile": {
                    "skills": [
                        {
                            "name": "Python",
                            "level": "proficient",
                            "confidence": 0.9,
                        }
                    ],
                    "education_level": "本科",
                    "experience_years": 4,
                    "parse_confidence": 0.9,
                },
                "target_role": target,
            }
        )

        result = MatchingService().match(request.resume_profile, request.target_role)
        self.assertIn("Python", result.matched_required_skills)
        self.assertIn("Kubernetes", result.excluded_pending_skills)

        graph_request = GraphPreviewRequest.model_validate({"job_definition": target})
        payload = rag_definition_to_graph_payload(graph_request.job_definition)
        self.assertTrue(payload["nodes"])
        self.assertTrue(payload["relationships"])

    def test_malformed_nested_skill_items_are_rejected(self) -> None:
        with self.assertRaises(ValidationError):
            DiagnoseRequest.model_validate(
                {
                    "resume_profile": {"skills": [7]},
                    "target_role": {
                        "role_name": "RAG工程师",
                        "required_skills": [{"skill": "Python", "status": "approved"}],
                    },
                }
            )

        with self.assertRaises(ValidationError):
            GraphPreviewRequest.model_validate(
                {
                    "job_definition": {
                        "role_name": "RAG工程师",
                        "required_skills": [7],
                    }
                }
            )

    def test_learning_path_rejects_malformed_level_gap(self) -> None:
        with self.assertRaises(ValidationError):
            LearningPathRequest.model_validate(
                {
                    "match_result": {
                        "missing_required_skills": [],
                        "level_gaps": [7],
                    }
                }
            )

    def test_non_finite_out_of_range_and_duplicate_values_are_rejected(self) -> None:
        base = {
            "resume_profile": {"skills": [{"name": "Python"}]},
            "target_role": {
                "role_name": "RAG工程师",
                "required_skills": [{"skill": "Python", "status": "approved"}],
            },
        }
        invalid_values = (
            ("resume_profile", "parse_confidence", float("nan")),
            ("resume_profile", "experience_years", -1),
            ("target_role", "minimum_experience_years", -2),
            ("target_role", "minimum_experience_years", float("inf")),
        )
        for section, field, value in invalid_values:
            with self.subTest(field=field), self.assertRaises(ValidationError):
                payload = json.loads(json.dumps(base))
                payload[section][field] = value
                DiagnoseRequest.model_validate(payload)

        with self.assertRaises(ValidationError):
            DiagnoseRequest.model_validate(
                {
                    **base,
                    "target_role": {
                        **base["target_role"],
                        "required_skills": [
                            {"skill": "Python", "status": "approved"},
                            {"skill": " python ", "status": "已批准"},
                        ],
                    },
                }
            )

        with self.assertRaises(ValidationError):
            DiagnoseRequest.model_validate(
                {
                    **base,
                    "target_role": {
                        **base["target_role"],
                        "required_skills": [
                            {
                                "skill": "Python",
                                "status": "approved",
                                "confidence": 1.01,
                            }
                        ],
                    },
                }
            )

    def test_graph_batch_models_bound_and_validate_records(self) -> None:
        normalized = NormalizedJDGraphPreviewRequest.model_validate(
            {
                "records": [
                    {
                        "year": 2026,
                        "raw_job_title": "RAG工程师",
                        "standard_job_name": "RAG工程师",
                        "cleaned_description": "负责Python与RAG平台开发",
                        "normalized_skills": [
                            {"standard_name": "Python", "confidence": 0.9}
                        ],
                    }
                ]
            }
        )
        self.assertEqual(normalized.records[0].year, 2026)
        for level in ("skilled", "aware", "高级"):
            level_payload = normalized.records[0].to_payload()
            level_payload["normalized_skills"][0]["skill_level"] = level
            compatible = NormalizedJDGraphPreviewRequest.model_validate(
                {"records": [level_payload]}
            )
            self.assertEqual(
                compatible.records[0].normalized_skills[0].skill_level,
                level,
            )

        approved_change = AbilityChangesGraphPreviewRequest.model_validate(
            {
                "changes": [
                    {
                        "standard_job_name": "RAG工程师",
                        "item_name": "向量数据库",
                        "item_type": "技能",
                        "change_type": "新增候选",
                        "confidence": 0.9,
                        "review_status": "已批准",
                    }
                ]
            }
        )
        self.assertEqual(approved_change.changes[0].confidence, 0.9)

        with self.assertRaises(ValidationError):
            AbilityChangesGraphPreviewRequest.model_validate(
                {
                    "changes": [
                        {
                            "standard_job_name": "RAG工程师",
                            "item_name": "向量数据库",
                            "item_type": "未知类型",
                            "change_type": "新增候选",
                        }
                    ]
                }
            )

        normalized_row = normalized.records[0].to_payload()
        with self.assertRaises(ValidationError):
            NormalizedJDGraphPreviewRequest.model_validate(
                {"records": [normalized_row] * 501}
            )

        approved_change_payload = approved_change.changes[0].to_payload()
        approved_change_payload["confidence"] = float("nan")
        with self.assertRaises(ValidationError):
            AbilityChangesGraphPreviewRequest.model_validate(
                {"changes": [approved_change_payload]}
            )


class ApprovedStatusConsistencyTests(unittest.TestCase):
    def test_chinese_approved_skill_is_formal_in_matching_and_graph(self) -> None:
        target = {
            "role_name": "RAG工程师",
            "required_skills": [
                {
                    "skill": "Python",
                    "status": "已批准",
                    "confidence": 0.9,
                    "evidence_ids": ["JD_APPROVED"],
                }
            ],
            "bonus_skills": [],
        }
        result = MatchingService().match(
            {
                "skills": [{"name": "Python", "confidence": 0.9}],
                "parse_confidence": 0.9,
            },
            target,
        )
        self.assertEqual(result.matched_required_skills, ["Python"])
        self.assertEqual(result.excluded_pending_skills, [])

        graph = rag_definition_to_graph_payload(target)
        relation = next(
            item for item in graph["relationships"] if item["to"]["label"] == "Skill"
        )
        self.assertEqual(relation["type"], "REQUIRES")


if __name__ == "__main__":
    unittest.main()
