from __future__ import annotations

import unittest

from src.preprocessing.prepare_cross_year_data import SkillMatcher
from src.preprocessing.skill_extraction_router import route_skill_extraction


class SkillExtractionRouterTests(unittest.TestCase):
    def test_direct_match_disabled_skill_enters_candidate_channel(self):
        matcher = SkillMatcher({
            "skills": {
                "数据挖掘": {
                    "direct_match_enabled": False,
                    "category": "数据",
                }
            },
            "skill_synonyms": {"数据挖掘": ["Data Mining"]},
        })
        source = "要求掌握数据挖掘和统计分析方法。"
        self.assertEqual(matcher.match(source), [])
        candidates = matcher.match_candidate_only(source)
        self.assertEqual(
            [item["standard_name"] for item in candidates],
            ["数据挖掘"],
        )
        self.assertTrue(candidates[0]["candidate_only"])

    def test_technical_zero_skill_routes_to_flash(self):
        route = route_skill_extraction(
            raw_title="算法工程师",
            jd_text="负责新型模型研究与落地",
            keyword_count=0,
            candidate_only_count=0,
        )
        self.assertTrue(route["run_embedding"])
        self.assertTrue(route["run_flash"])
        self.assertFalse(route["run_pro"])

    def test_sparse_candidate_skill_is_flash_high_risk_without_forcing_pro(self):
        route = route_skill_extraction(
            raw_title="数据工程师",
            jd_text="要求熟悉数据处理",
            keyword_count=2,
            candidate_only_count=1,
        )
        self.assertTrue(route["run_embedding"])
        self.assertTrue(route["run_flash"])
        self.assertFalse(route["run_pro"])
        self.assertEqual(route["stage"], "flash_open_extraction")

    def test_pro_is_disagreement_only(self):
        route = route_skill_extraction(
            raw_title="算法工程师",
            jd_text="熟悉Python",
            keyword_count=1,
            candidate_only_count=0,
            normalization_disagreement=True,
        )
        self.assertTrue(route["run_pro"])
        self.assertEqual(route["stage"], "pro_adjudication")


if __name__ == "__main__":
    unittest.main()
