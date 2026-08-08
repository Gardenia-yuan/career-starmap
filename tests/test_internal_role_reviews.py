from __future__ import annotations

import unittest

from src.discovery.finalize_internal_role_reviews import finalize_reviews


def candidate() -> dict:
    return {
        "candidate_id": "C1",
        "classification": "待LLM语义判定",
        "required_skills": ["技能甲", "技能乙", "技能丙"],
        "window_support": {"support_jd_count": 10, "support_company_count": 5},
        "nearest_existing_job": "算法工程师",
        "sim_final": 0.1,
    }


def review(name: str = "新型工程师") -> dict:
    return {
        "candidate_id": "C1",
        "expected_required_skills": ["技能甲", "技能乙", "技能丙"],
        "proposed_job_name": name,
        "definition": "一个证据约束的岗位定义。",
        "core_responsibilities": [
            {"responsibility": value, "evidence_ids": ["E1"]}
            for value in ("职责一", "职责二", "职责三")
        ],
        "required_skills": [
            {"skill": value, "evidence_ids": ["E1"]}
            for value in ("技能甲", "技能乙", "技能丙")
        ],
        "bonus_skills": [{"skill": "加分技能", "evidence_ids": ["E1"]}],
        "typical_scenarios": [
            {"scenario": value, "evidence_ids": ["E1"]}
            for value in ("场景一", "场景二", "场景三")
        ],
        "difference_from_existing_job": "边界不同。",
    }


class InternalRoleReviewTests(unittest.TestCase):
    def setUp(self) -> None:
        self.evidence = [{"candidate_id": "C1", "evidence_id": "E1"}]
        self.config = {"review_method": "test", "reviews": [review()]}

    def test_complete_cited_review_becomes_human_approval_candidate(self) -> None:
        definitions, collisions = finalize_reviews(
            [candidate()], self.evidence, self.config, {}
        )
        self.assertEqual(definitions[0]["classification"], "潜在独立岗位候选")
        self.assertTrue(definitions[0]["evidence_validation_passed"])
        self.assertTrue(definitions[0]["human_approval_required"])
        self.assertFalse(definitions[0]["external_api_called"])
        self.assertEqual(collisions, [])

    def test_missing_evidence_is_rejected(self) -> None:
        value = review()
        value["required_skills"][0]["evidence_ids"] = ["MISSING"]
        with self.assertRaisesRegex(ValueError, "不存在的证据"):
            finalize_reviews(
                [candidate()], self.evidence, {"reviews": [value]}, {}
            )

    def test_existing_position_name_collision_is_downgraded(self) -> None:
        definitions, collisions = finalize_reviews(
            [candidate()],
            self.evidence,
            {"reviews": [review("AI智能体开发工程师")]},
            {"ai智能体开发工程师": "AI应用开发工程师"},
        )
        self.assertEqual(definitions[0]["classification"], "既有岗位能力更新")
        self.assertEqual(collisions[0]["existing_standard_job"], "AI应用开发工程师")


if __name__ == "__main__":
    unittest.main()
