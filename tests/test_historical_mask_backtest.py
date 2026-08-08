import json
import tempfile
import unittest
from pathlib import Path

from src.discovery.new_job_discovery import DiscoveryConfig
from tools.evaluation.build_historical_snapshot import title_key, token_is_technical
from tools.evaluation.historical_mask_backtest import dictionary_audit, is_llm_agent_record, run_backtest
from tools.evaluation.multi_target_mask_backtest import (
    annotate_capability_emergence,
    cluster_target_families,
    eligible_title,
)


def make_record(jd_id, year, title, skills, company, pending=False, description=""):
    return {
        "jd_id": jd_id,
        "year": year,
        "raw_job_title": title,
        "company": company,
        "cleaned_description": description,
        "standard_job_id": "JOB_PENDING" if pending else "JOB_JAVA",
        "standard_job_name": title if pending else "Java开发工程师",
        "job_is_pending": pending,
        "unique_skill_ids": [item[0] for item in skills],
        "unique_skill_names": [item[1] for item in skills],
        "normalized_skills": [
            {
                "skill_id": skill_id,
                "standard_name": name,
                "evidence": f"使用{name}开发",
                "confidence": 0.9,
            }
            for skill_id, name in skills
        ],
        "unique_responsibility_ids": ["D_DEV"],
        "unique_responsibility_names": ["智能体应用开发" if pending else "后端开发"],
        "normalized_responsibilities": [{
            "responsibility_id": "D_DEV",
            "standard_name": "智能体应用开发" if pending else "后端开发",
            "evidence": description or "负责系统开发",
            "confidence": 0.9,
        }],
        "unique_scenario_ids": [],
        "normalized_scenarios": [],
    }


class HistoricalMaskBacktestTest(unittest.TestCase):
    def test_multi_target_title_filter_excludes_agent_and_recruitment_noise(self):
        self.assertEqual(eligible_title("AI Agent开发工程师"), "")
        self.assertEqual(eligible_title("数据分析师（业务方向）急招"), "")
        self.assertEqual(eligible_title("具身智能算法工程师"), "具身智能算法工程师")

    def test_multi_target_family_merges_duplicate_future_role_profiles(self):
        rows = [
            {
                "title_key": "大模型应用工程师", "future_title": "大模型应用工程师",
                "history_jds": 5, "future_jds": 30, "history_companies": 4, "future_companies": 20,
                "normalized_rate_lift": 5.0,
                "profile_skills": ["agent", "rag", "llm", "python"],
                "profile_skill_df": {"agent": 20, "rag": 18, "llm": 17, "python": 15},
            },
            {
                "title_key": "ai应用开发工程师", "future_title": "AI应用开发工程师",
                "history_jds": 6, "future_jds": 40, "history_companies": 5, "future_companies": 25,
                "normalized_rate_lift": 5.5,
                "profile_skills": ["agent", "rag", "llm", "langchain"],
                "profile_skill_df": {"agent": 25, "rag": 22, "llm": 20, "langchain": 12},
            },
        ]
        families = cluster_target_families(rows, 0.5, 10, 1000, 500)
        self.assertEqual(len(families), 1)
        self.assertEqual(families[0]["member_title_count"], 2)

    def test_capability_emergence_is_not_just_title_growth(self):
        rows = [
            {"profile_skills": ["a", "b", "c"]},
            {"profile_skills": ["x", "y", "z"]},
        ]
        records = [
            {"year": 2023, "unique_skill_names": ["x", "y", "z"]}
            for _ in range(20)
        ]
        records.extend(
            {"year": 2024, "unique_skill_names": ["x", "y", "z"]}
            for _ in range(20)
        )
        records.extend(
            {"year": 2024, "unique_skill_names": ["a", "b", "c"]}
            for _ in range(12)
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "records.jsonl"
            source.write_text(
                "\n".join(json.dumps(record) for record in records), encoding="utf-8"
            )
            annotate_capability_emergence(
                source, rows, 2023, 2024, 20, 32,
                min_future_pair_df=10, min_pair_lift=2.0, min_emerging_pairs=2,
            )
        self.assertEqual(rows[0]["target_type"], "capability_emergence")
        self.assertEqual(rows[1]["target_type"], "title_growth_only")

    def test_historical_open_vocabulary_filters_job_grades(self):
        source = "熟悉Agent框架与大模型应用开发，职级P4"
        agent_start = source.index("Agent")
        grade_start = source.index("P4")
        self.assertTrue(token_is_technical("Agent", source, agent_start, agent_start + 5))
        self.assertFalse(token_is_technical("P4", source, grade_start, grade_start + 2))
        self.assertEqual(title_key("高级算法工程师（北京）"), "算法工程师")

    def test_dictionary_audit_rejects_explicit_future_usage(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            manifest = Path(temp_dir) / "manifest.json"
            manifest.write_text(json.dumps({
                "years": [2022, 2023, 2024],
                "future_years_used": [2025],
                "future_data_used": True,
            }), encoding="utf-8")
            audit = dictionary_audit(manifest, 2024)
        self.assertFalse(audit["historical_dictionary_only"])
        self.assertTrue(audit["future_data_used"])

    def test_llm_agent_semantic_filter(self):
        self.assertTrue(is_llm_agent_record({
            "raw_job_title": "智能体应用工程师",
            "cleaned_description": "负责大模型RAG和工具调用工作流开发",
        }))
        self.assertFalse(is_llm_agent_record({
            "raw_job_title": "多智能体强化学习研究员",
            "cleaned_description": "研究游戏博弈与强化学习算法",
        }))
        self.assertFalse(is_llm_agent_record({
            "raw_job_title": "智能体验顾问",
            "cleaned_description": "负责客户接待和门店体验",
        }))

    def test_backtest_freezes_detection_before_future_reveal(self):
        old = [("S_JAVA", "Java"), ("S_SQL", "SQL"), ("S_SPRING", "Spring")]
        agent = [("S_AGENT", "Agent"), ("S_LLM", "LLM"), ("S_RAG", "RAG")]
        rows = [
            make_record(f"OLD_{index}", 2023, "Java开发工程师", old, f"旧公司{index}")
            for index in range(4)
        ]
        rows.extend(
            make_record(
                f"MASK_{index}", 2024, "智能体应用工程师", agent, f"新公司{index}", True,
                "负责大模型、RAG与Agent工具调用工作流开发",
            )
            for index in range(5)
        )
        rows.extend(
            make_record(
                f"FUTURE_{index}", 2025, "AI Agent开发工程师", agent, f"未来公司{index}", True,
                "负责LLM Agent平台和RAG知识库开发",
            )
            for index in range(8)
        )
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            source = root / "records.jsonl"
            source.write_text(
                "\n".join(json.dumps(row, ensure_ascii=False) for row in rows), encoding="utf-8"
            )
            manifest = root / "manifest.json"
            manifest.write_text(json.dumps({"years": [2022, 2023]}), encoding="utf-8")
            summary = run_backtest(
                source,
                root / "out",
                detection_year=2024,
                validation_end_year=2025,
                top_k=3,
                dictionary_manifest=manifest,
                config=DiscoveryConfig(
                    min_window_jds=1,
                    low_confidence_window_jds=1,
                    min_skill_df=2,
                    min_edge_cooccurrence=2,
                    min_cluster_support=2,
                    min_candidate_support=3,
                ),
            )
            candidates = json.loads((root / "out" / "检测窗口候选.json").read_text(encoding="utf-8"))
            validation = json.loads((root / "out" / "未来揭示验证.json").read_text(encoding="utf-8"))

        self.assertTrue(summary["hit_at_3"])
        self.assertEqual(summary["validity_grade"], "strict_historical_backtest")
        self.assertEqual(summary["history_record_count"], 9)
        self.assertTrue(any(row["is_concept_hit"] for row in candidates))
        self.assertEqual(next(row for row in validation if row["year"] == 2025)["phase"], "future_reveal")


if __name__ == "__main__":
    unittest.main()
