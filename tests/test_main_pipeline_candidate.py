from __future__ import annotations

import unittest
from pathlib import Path

from src.pipeline.jd_structured_main import DEFAULT_CONFIG, MainPipeline, assert_safe_input


class MainPipelineCandidateTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.pipeline = MainPipeline(DEFAULT_CONFIG)

    def test_synthetic_jd_contract(self) -> None:
        row = self.pipeline.transform({
            "年份": 2026,
            "公司名称": "合成样例公司",
            "招聘岗位": "图像算法工程师",
            "职位描述": (
                "负责智能制造场景中的目标检测模型研发和模型部署，"
                "熟练使用Python、PyTorch和OpenCV。"
            ),
        }, 1)
        self.assertEqual(row["standard_job_name"], "图像算法工程师")
        self.assertIn("Python", row["unique_skill_names"])
        self.assertTrue(row["pipeline_version"])
        self.assertIn("normalized_responsibilities", row)
        self.assertIn("normalized_scenarios", row)
        self.assertEqual(row["normalized_responsibilities"], [])
        self.assertIn("SCENE_003", row["unique_scenario_ids"])
        self.assertIn("skill_extraction_route", row)
        self.assertEqual(row["year"], 2026)

    def test_v2_assets_are_selected(self) -> None:
        self.assertEqual(self.pipeline.config["pipeline_version"], "main_pipeline_candidate_v2")
        self.assertIn("position_dictionary_v1_6_boundary_gold_aligned", self.pipeline.position_path.name)
        self.assertEqual(len(self.pipeline.position.standards), 126)
        self.assertEqual(len(self.pipeline.skill.standards), 5897)
        self.assertFalse(self.pipeline.responsibility_enabled)

    def test_pending_review_skill_is_not_directly_published(self) -> None:
        self.assertTrue(self.pipeline.skill._candidate_only({
            "standard_name": "待审核技能",
            "label_type": "hard_skill",
            "category_name": "编程语言",
            "status": "candidate",
            "structure_review_status": "PENDING",
        }, "待审核技能", None))

    def test_gold_like_paths_are_blocked_by_default(self) -> None:
        with self.assertRaises(ValueError):
            assert_safe_input(Path("D:/example/gold/input.csv"), False)

    def test_ambiguous_short_skill_surfaces_require_technical_context(self) -> None:
        rejected, _ = self.pipeline.skill.extract(
            "负责大规模C端产品建设，落实SDL安全检查，并完成项目事务性工作。"
        )
        rejected_names = {item["standard_name"] for item in rejected}
        self.assertNotIn("C", rejected_names)
        self.assertNotIn("Simple DirectMedia Layer(SDL)", rejected_names)
        self.assertNotIn("数据库事务", rejected_names)

        accepted, _ = self.pipeline.skill.extract(
            "熟悉C语言，使用SDL库进行跨平台多媒体开发，掌握数据库事务的提交、回滚与隔离级别。"
        )
        accepted_names = {item["standard_name"] for item in accepted}
        self.assertIn("C", accepted_names)
        self.assertIn("Simple DirectMedia Layer(SDL)", accepted_names)
        self.assertIn("数据库事务", accepted_names)

    def test_position_candidate_alias_is_not_published_without_semantic_stage(self) -> None:
        result = self.pipeline.position.extract(
            "机器学习平台研发工程师",
            "负责训练平台、推理加速与模型工程化。",
            "SYNTHETIC_UNSEEN_POSITION",
        )
        self.assertTrue(result["job_is_pending"])
        self.assertEqual(result["job_normalization_method"], "NO_SEMANTIC_POSITION_RESULT")

    def test_position_hard_alias_remains_local_and_deterministic(self) -> None:
        result = self.pipeline.position.extract(
            "图像算法工程师",
            "负责目标检测算法研发。",
            "SYNTHETIC_HARD_POSITION",
        )
        self.assertFalse(result["job_is_pending"])
        self.assertEqual(result["standard_job_name"], "图像算法工程师")
        self.assertEqual(result["job_normalization_rule"], "V13_HARD_EXACT")


if __name__ == "__main__":
    unittest.main()
