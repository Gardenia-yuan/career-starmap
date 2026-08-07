import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MODULE_PATH = ROOT / "src" / "discovery" / "new_job_discovery.py"
SPEC = importlib.util.spec_from_file_location("new_job_discovery", MODULE_PATH)
MODULE = importlib.util.module_from_spec(SPEC)
assert SPEC and SPEC.loader
sys.modules[SPEC.name] = MODULE
SPEC.loader.exec_module(MODULE)


def make_record(jd_id, year, title, job_id, job_name, skills, duty, company):
    return {
        "jd_id": jd_id,
        "year": year,
        "raw_job_title": title,
        "company": company,
        "standard_job_id": job_id,
        "standard_job_name": job_name,
        "unique_skill_ids": [item[0] for item in skills],
        "unique_skill_names": [item[1] for item in skills],
        "normalized_skills": [
            {
                "skill_id": skill_id,
                "standard_name": name,
                "evidence": f"需要{name}能力",
                "confidence": 0.9,
            }
            for skill_id, name in skills
        ],
        "unique_responsibility_ids": [duty[0]],
        "unique_responsibility_names": [duty[1]],
        "normalized_responsibilities": [{
            "responsibility_id": duty[0],
            "standard_name": duty[1],
            "evidence": duty[1],
            "confidence": 0.9,
        }],
        "unique_scenario_ids": ["SCENE_1"],
        "normalized_scenarios": [{
            "scenario_id": "SCENE_1",
            "standard_name": "企业智能应用",
        }],
    }


class DiscoveryPipelineTest(unittest.TestCase):
    def test_skill_anchor_guardrail_maps_known_capability_cluster(self):
        matched = MODULE.anchored_existing_job({"MCP", "RAG", "LangChain"})
        self.assertEqual(matched["job_name"], "AI应用开发工程师")
        self.assertEqual(matched["overlap_count"], 3)

    def test_target_window_cluster_becomes_candidate_without_tracking(self):
        old_skills = [("S_JAVA", "Java"), ("S_SQL", "SQL"), ("S_SPRING", "Spring")]
        new_skills = [
            ("S_NOVEL", "NovelAgentKernel"),
            ("S_CONTEXT", "ContextFabric"),
            ("S_WORKFLOW", "WorkflowMesh"),
        ]
        records = []
        for index in range(6):
            records.append(make_record(
                f"2022_{index}", 2022, "Java后端工程师", "JOB_OLD", "Java后端开发工程师",
                old_skills, ("D_BACK", "后端服务开发"), f"旧企业{index}",
            ))
        for index in range(5):
            records.append(make_record(
                f"2024_{index}", 2024, "智能体应用开发工程师", "JOB_PENDING", "新方向待审核",
                new_skills, ("D_AGENT", "智能体工作流设计与开发"), f"新企业{index}",
            ))

        with tempfile.TemporaryDirectory() as temporary:
            input_path = Path(temporary) / "records.json"
            output_dir = Path(temporary) / "out"
            input_path.write_text(json.dumps({"records": records}, ensure_ascii=False), encoding="utf-8")
            config = MODULE.DiscoveryConfig(
                min_window_jds=1,
                low_confidence_window_jds=1,
                min_skill_df=2,
                min_edge_cooccurrence=2,
                min_cluster_support=2,
                min_candidate_support=3,
            )
            summary = MODULE.run_pipeline(input_path, output_dir, config, target_year=2024)
            candidates = json.loads((output_dir / "候选新岗位发现结果表.json").read_text(encoding="utf-8"))
            has_track_output = (output_dir / "跨年能力簇轨迹.json").exists()
            has_definition_tasks = (output_dir / "LLM岗位定义任务.json").exists()

        agent_candidates = [
            row for row in candidates
            if "NovelAgentKernel" in row["required_skills"]
        ]
        self.assertTrue(agent_candidates)
        candidate = agent_candidates[0]
        self.assertEqual(candidate["target_window"], 2024)
        self.assertTrue(candidate["source_cluster_id"].startswith("CLUSTER_2024_"))
        self.assertTrue(candidate["candidate_gate_passed"])
        self.assertEqual(candidate["classification"], "待LLM语义判定")
        self.assertEqual(candidate["nearest_existing_job"], "Java后端开发工程师")
        self.assertEqual(candidate["decision_source"], "llm_pending")
        self.assertGreater(len(candidate["evidence_ids"]), 0)
        self.assertNotIn("track_count", summary)
        self.assertEqual(summary["metadata"]["target_window"], 2024)
        self.assertFalse(has_track_output)
        self.assertTrue(has_definition_tasks)

    def test_llm_task_and_decision_are_evidence_constrained(self):
        candidate = {
            "candidate_id": "CAND_AUTO_001",
            "tentative_name": "Agent能力簇",
            "required_skills": ["Agent"],
            "bonus_skills": ["RAG"],
            "core_responsibilities": ["工作流开发"],
            "typical_scenarios": ["企业智能应用"],
            "window_support": {"support_jd_count": 5},
            "baseline_candidates": [{"job_name": "算法工程师", "sim_final": 0.42}],
            "nearest_existing_job": "算法工程师",
            "sim_final": 0.42,
            "difference_from_existing_job": "新增工具调用",
            "classification": "待LLM语义判定",
            "classification_reason": "模糊区间",
            "decision_source": "llm_pending",
            "llm_judgement_required": True,
            "llm_decision_applied": False,
            "llm_confidence": None,
            "llm_model": "",
            "review_status": "等待LLM语义判定",
        }
        evidence = [{
            "candidate_id": "CAND_AUTO_001",
            "evidence_id": "EV01",
            "jd_id": "JD01",
            "evidence_type": "技能",
            "standard_item": "Agent",
            "evidence_text": "负责Agent工作流开发",
        }]
        tasks = MODULE.build_llm_tasks([candidate], evidence)
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]["evidence"][0]["evidence_id"], "EV01")

        MODULE.apply_llm_decisions([candidate], {
            "CAND_AUTO_001": {
                "classification": "既有岗位能力更新",
                "reason": "核心职责仍属于算法工程师",
                "confidence": 0.8,
                "model": "test-model",
                "evidence_ids": ["EV01"],
            }
        }, evidence)
        self.assertEqual(candidate["classification"], "既有岗位能力更新")
        self.assertEqual(candidate["decision_source"], "llm")
        self.assertTrue(candidate["llm_decision_applied"])

    def test_pending_role_title_evidence_aggregates_case_variants(self):
        records = []
        for index, title in enumerate((
            "具身智能AI工程师", "具身智能ai工程师", "具身智能Ai工程师"
        )):
            record = make_record(
                f"JD{index}", 2026, title, "JOB_PENDING", title,
                [("S_AI", "AI"), ("S_AGENT", "Agent")],
                ("D_AI", "AI应用开发"), f"企业{index}",
            )
            record["job_is_pending"] = True
            records.append(record)
        evidence = MODULE.pending_role_title_evidence(records)
        self.assertTrue(evidence["role_title_evidence_passed"])
        self.assertEqual(len(evidence["repeated_cross_company_titles"]), 1)
        self.assertEqual(
            evidence["repeated_cross_company_titles"][0]["support_jd_count"], 3
        )

    def test_existing_dictionary_alias_blocks_new_role_at_candidate_entry(self):
        evidence = {
            "repeated_cross_company_titles": [{
                "title": "AI智能体开发工程师",
                "support_jd_count": 5,
                "support_company_count": 4,
            }]
        }
        matched = MODULE.match_existing_position_title(
            evidence, {"ai智能体开发工程师": "AI应用开发工程师"}
        )
        self.assertEqual(matched["existing_standard_job"], "AI应用开发工程师")
        self.assertEqual(matched["support_company_count"], 4)

    def test_generic_pending_title_cannot_validate_multiple_skill_clusters(self):
        def candidate(candidate_id):
            return {
                "candidate_id": candidate_id,
                "classification": "潜在独立岗位候选",
                "classification_reason": "模型判断",
                "decision_source": "llm",
                "review_status": "待人工审核",
                "role_title_evidence": {
                    "repeated_cross_company_titles": [{
                        "title": "AI工程师",
                        "title_key": "ai工程师",
                        "support_jd_count": 4,
                        "support_company_count": 3,
                    }],
                },
            }

        candidates = [candidate("A"), candidate("B")]
        MODULE.apply_role_title_collision_guardrail(candidates)
        self.assertTrue(all(
            row["classification"] == "既有岗位能力更新" for row in candidates
        ))
        self.assertTrue(all(
            "title_collision_guardrail" in row["decision_source"] for row in candidates
        ))

    def test_weighted_jaccard_uses_idf(self):
        score = MODULE.weighted_jaccard(
            {"generic", "rare"},
            {"generic", "other"},
            {"generic": 1.0, "rare": 4.0, "other": 4.0},
        )
        self.assertAlmostEqual(score, 1.0 / 9.0)

    def test_oversized_community_is_split_without_losing_nodes(self):
        nodes = {f"S{index}" for index in range(12)}
        adjacency = {
            node: {other: 1.0 for other in nodes if other != node}
            for node in nodes
        }
        parts = MODULE.split_oversized_community(
            adjacency, nodes, max_size=5, resolutions=(1.5, 2.0, 3.0)
        )
        self.assertTrue(parts)
        self.assertTrue(all(len(group) <= 5 for group, _, _ in parts))
        self.assertEqual(set().union(*(group for group, _, _ in parts)), nodes)
        self.assertTrue(all(was_split for _, _, was_split in parts))


if __name__ == "__main__":
    unittest.main()
