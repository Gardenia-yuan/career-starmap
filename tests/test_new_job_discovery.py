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

    def test_strict_data_views_keep_future_records_out_of_discovery(self):
        records = [
            make_record("H", 2022, "Java", "JOB_OLD", "Java工程师", [("S1", "Java"), ("S2", "SQL")], ("D1", "开发"), "企业H"),
            make_record("T", 2023, "Agent", "JOB_PENDING", "待审核", [("S3", "Agent"), ("S4", "RAG"), ("S5", "LLM")], ("D2", "智能体开发"), "企业T"),
            make_record("F", 2024, "Future", "JOB_PENDING", "待审核", [("SF", "FutureOnly"), ("S4", "RAG"), ("S5", "LLM")], ("D3", "未来职责"), "企业F"),
        ]
        views = MODULE.strict_data_views(records, 2023)
        self.assertEqual([row["jd_id"] for row in views["as_of_records"]], ["H", "T"])
        self.assertEqual([row["jd_id"] for row in views["future_validation_records"]], ["F"])

    def test_duplicate_aware_graph_and_support_count_each_repost_once(self):
        skills = [("S1", "Agent"), ("S2", "RAG"), ("S3", "LLM")]
        records = [
            make_record("A", 2023, "Agent", "JOB_PENDING", "待审核", skills, ("D", "开发"), "企业A"),
            make_record("B", 2023, "Agent repost", "JOB_PENDING", "待审核", skills, ("D", "开发"), "企业B"),
            make_record("C", 2023, "Agent", "JOB_PENDING", "待审核", skills, ("D", "开发"), "企业C"),
        ]
        records[0]["content_hash"] = records[1]["content_hash"] = "same-content"
        graph = MODULE.build_year_graph(records, MODULE.idf_weights(records), {item[0]: item[1] for item in skills}, MODULE.DiscoveryConfig(min_skill_df=1, min_edge_cooccurrence=1))
        self.assertEqual(graph["skill_document_frequency"]["S1"], 2)
        support = MODULE.supporting_records(records, {"S1", "S2", "S3"})
        self.assertEqual(len(support), 2)
        self.assertEqual(sum(row["duplicate_member_count"] for row in support), 3)

    def test_unified_v2_score_keeps_quality_flags_outside_the_rank_score(self):
        cluster = {"support_count": 3, "cohesion": 0.8, "skills": ["S1", "S2", "S3"]}
        records = [make_record(str(index), 2023, "Agent", "JOB_PENDING", "待审核", [("S1", "Agent"), ("S2", "RAG"), ("S3", "LLM")], ("D", "开发"), f"企业{index}") for index in range(3)]
        score, flags = MODULE.unified_score_v2(
            cluster, 0.3, records, [], 10,
            {"prior_support_count": 0, "emergence_score": 0.9}, True,
            MODULE.DiscoveryConfig(min_candidate_support=3, min_candidate_companies=2),
        )
        self.assertEqual(set(score), {"demand", "emergence", "cohesion", "skill_novelty", "market_diffusion", "overall"})
        self.assertIn("NO_PRIOR_SUPPORT_FOR_EMERGENCE", flags)

    def test_duplicate_cluster_counts_once_per_year_not_once_globally(self):
        records = [
            make_record("A", 2022, "旧", "JOB", "岗位", [("S1", "A")], ("D", "职责"), "企业A"),
            make_record("B", 2022, "旧转载", "JOB", "岗位", [("S1", "A")], ("D", "职责"), "企业B"),
            make_record("C", 2023, "新转载", "JOB", "岗位", [("S1", "A")], ("D", "职责"), "企业C"),
        ]
        for row in records:
            row["duplicate_cluster_id"] = "CROSS_YEAR_CLUSTER"
        units, audit = MODULE.duplicate_aware_records(records)
        self.assertEqual(len(units), 2)
        self.assertEqual(audit["duplicate_rows_excluded_from_statistics"], 1)

    def test_market_diffusion_fractionalizes_cross_company_copy(self):
        copied = make_record("A", 2023, "A", "JOB", "岗位", [("S1", "A")], ("D", "职责"), "企业A")
        copied["duplicate_member_companies"] = ["企业A", "企业B", "企业C"]
        copied["duplicate_member_count"] = 3
        effective, weights, risk = MODULE.effective_company_support([copied])
        self.assertAlmostEqual(effective, 1.0)
        self.assertTrue(risk)
        self.assertEqual(set(weights), {"企业A", "企业B", "企业C"})

    def test_skill_novelty_is_null_without_historical_role_baseline(self):
        cluster = {"support_count": 3, "cohesion": 0.8, "skills": ["S1", "S2", "S3"]}
        records = [make_record(str(i), 2023, "方向", "P", "待审", [("S1", "A"), ("S2", "B"), ("S3", "C")], ("D", "职责"), f"企业{i}") for i in range(3)]
        score, flags = MODULE.unified_score_v2(
            cluster, None, records, [], 100,
            {"prior_support_count": 0, "emergence_score": 0.8}, False,
            MODULE.DiscoveryConfig(),
        )
        self.assertIsNone(score["skill_novelty"])
        self.assertIsNone(score["overall"])
        self.assertIn("NO_HISTORICAL_BASELINE", flags)
        self.assertNotIn("universality", score)
        self.assertNotIn("independence", score)

    def test_cluster_emergence_uses_v3_smoothing_and_components(self):
        cluster = {"support_count": 20, "skills": ["S1", "S2", "S3"]}
        prior = [make_record(str(i), 2022, "旧", "JOB", "岗位", [("X", "X")], ("D", "职责"), f"企业{i}") for i in range(100)]
        metrics = MODULE.cluster_temporal_metrics(cluster, prior, 100)
        self.assertAlmostEqual(metrics["target_rate"], 21 / 200, places=6)
        self.assertAlmostEqual(metrics["prior_rate"], 1 / 200, places=6)
        self.assertEqual(metrics["lift_component"], 1.0)
        self.assertGreater(metrics["share_component"], 0.9)

    def test_asof_idf_excludes_future_years(self):
        historical = make_record(
            "H", 2022, "historical", "JOB", "existing",
            [("S1", "shared"), ("S2", "past-only")], ("D", "duty"), "A",
        )
        target = make_record(
            "T", 2023, "target", "JOB", "existing",
            [("S1", "shared"), ("S3", "target-only")], ("D", "duty"), "B",
        )
        future = make_record(
            "F", 2024, "future", "JOB", "existing",
            [("S1", "shared"), ("S4", "future-only")], ("D", "duty"), "C",
        )
        views = MODULE.strict_data_views([historical, target, future], 2023)
        weights = MODULE.idf_weights(views["as_of_records"])
        self.assertNotIn("S4", weights)
        self.assertEqual(weights, MODULE.idf_weights([historical, target]))

    def test_historical_baseline_no_future_fallback(self):
        target = make_record(
            "T", 2023, "target", "JOB_TARGET", "target role",
            [("S1", "target")], ("D", "duty"), "A",
        )
        future = make_record(
            "F", 2024, "future", "JOB_FUTURE", "future role",
            [("S2", "future")], ("D", "duty"), "B",
        )
        self.assertEqual(MODULE.comparison_baselines([target, future], 2023), [])

    def test_cluster_emergence_for_louvain(self):
        cluster = {
            "cluster_method": "louvain", "support_count": 10,
            "skills": ["S1", "S2", "S3"],
        }
        metrics = MODULE.cluster_temporal_metrics(cluster, [], 100)
        self.assertGreater(metrics["emergence_score"], 0)
        self.assertEqual(cluster["cluster_method"], "louvain")

    def test_cluster_emergence_for_emerging(self):
        cluster = {
            "cluster_method": "emerging_seed_ego", "support_count": 10,
            "skills": ["S1", "S2", "S3"],
        }
        metrics = MODULE.cluster_temporal_metrics(cluster, [], 100)
        self.assertGreater(metrics["emergence_score"], 0)
        self.assertEqual(cluster["cluster_method"], "emerging_seed_ego")

    def test_candidate_fingerprint_is_stable_and_channel_scoped(self):
        first = MODULE.stable_candidate_fingerprint(2023, ["S3", "S1", "S2"], "louvain")
        second = MODULE.stable_candidate_fingerprint(2023, ["S2", "S3", "S1"], "louvain")
        emerging = MODULE.stable_candidate_fingerprint(2023, ["S1", "S2", "S3"], "emerging_seed_ego")
        self.assertEqual(first, second)
        self.assertNotEqual(first, emerging)

    def test_future_validation_records_do_not_change_graph_or_ranking(self):
        historical = [make_record(f"H{i}", 2022, "历史岗位", "JOB_OLD", "历史岗位", [("O1", "OldA"), ("O2", "OldB"), ("O3", "OldC")], ("DO", "旧职责"), f"旧企业{i}") for i in range(3)]
        target = [make_record(f"T{i}", 2023, "新方向", "JOB_PENDING", "待审", [("N1", "NewA"), ("N2", "NewB"), ("N3", "NewC")], ("DN", "新职责"), f"新企业{i}") for i in range(3)]
        future = [make_record("F", 2024, "未来方向", "JOB_PENDING", "待审", [("F1", "FutureOnly"), ("N2", "NewB"), ("N3", "NewC")], ("DF", "未来职责"), "未来企业")]
        config = MODULE.DiscoveryConfig(
            min_window_jds=3, low_confidence_window_jds=3,
            min_skill_df=1, min_edge_cooccurrence=1,
            min_cluster_support=1, min_candidate_support=3,
            enable_emerging_seed_clusters=False,
        )
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            snapshots = []
            for name, rows in (("without_future", historical + target), ("with_future", historical + target + future)):
                input_path = root / f"{name}.json"
                output_dir = root / name
                input_path.write_text(json.dumps({"records": rows}, ensure_ascii=False), encoding="utf-8")
                MODULE.run_pipeline(input_path, output_dir, config, target_year=2023, discovery_only=True)
                graph = json.loads((output_dir / "目标窗口技能共现图.json").read_text(encoding="utf-8"))
                candidates = json.loads((output_dir / "候选新岗位发现结果表.json").read_text(encoding="utf-8"))
                snapshots.append((graph, [(row["stable_candidate_id"], row["overall_score"]) for row in candidates]))
            self.assertEqual(snapshots[0], snapshots[1])

    def test_unified_score_has_no_title_or_duty_dependency(self):
        historical = [make_record(f"H{i}", 2022, "历史岗位", "JOB_OLD", "历史岗位", [("O1", "OldA"), ("O2", "OldB"), ("O3", "OldC")], ("DO", "旧职责"), f"旧企业{i}") for i in range(3)]
        base_target = [make_record(f"T{i}", 2023, "标题甲", "JOB_PENDING", "待审", [("N1", "NewA"), ("N2", "NewB"), ("N3", "NewC")], ("D1", "职责甲"), f"新企业{i}") for i in range(3)]
        changed_target = [make_record(f"T{i}", 2023, "完全不同标题", "JOB_PENDING", "待审", [("N1", "NewA"), ("N2", "NewB"), ("N3", "NewC")], ("D2", "完全不同职责"), f"新企业{i}") for i in range(3)]
        config = MODULE.DiscoveryConfig(
            min_window_jds=3, low_confidence_window_jds=3,
            min_skill_df=1, min_edge_cooccurrence=1,
            min_cluster_support=1, min_candidate_support=3,
            enable_emerging_seed_clusters=False,
        )
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            scores = []
            for index, rows in enumerate((historical + base_target, historical + changed_target)):
                input_path = root / f"input_{index}.json"
                output_dir = root / f"out_{index}"
                input_path.write_text(json.dumps({"records": rows}, ensure_ascii=False), encoding="utf-8")
                MODULE.run_pipeline(input_path, output_dir, config, target_year=2023, discovery_only=True)
                candidates = json.loads((output_dir / "候选新岗位发现结果表.json").read_text(encoding="utf-8"))
                scores.append(candidates[0]["unified_v2"])
            self.assertEqual(scores[0], scores[1])

    def test_single_company_candidate_is_not_dropped_by_hard_gate(self):
        skills = [("N1", "NewA"), ("N2", "NewB"), ("N3", "NewC")]
        records = [make_record(f"T{i}", 2023, "新方向", "JOB_PENDING", "待审", skills, ("D", "职责"), "同一企业") for i in range(3)]
        config = MODULE.DiscoveryConfig(
            min_window_jds=3, low_confidence_window_jds=3,
            min_skill_df=1, min_edge_cooccurrence=1,
            min_cluster_support=1, min_candidate_support=3,
            enable_emerging_seed_clusters=False,
        )
        with tempfile.TemporaryDirectory() as temporary:
            input_path = Path(temporary) / "input.json"
            output_dir = Path(temporary) / "out"
            input_path.write_text(json.dumps({"records": records}, ensure_ascii=False), encoding="utf-8")
            MODULE.run_pipeline(input_path, output_dir, config, target_year=2023, discovery_only=True)
            candidate = json.loads((output_dir / "候选新岗位发现结果表.json").read_text(encoding="utf-8"))[0]
            self.assertTrue(candidate["candidate_gate_passed"])
            self.assertIn("SINGLE_COMPANY_SUPPORT", candidate["quality_flags"])

    def test_raw_and_deduplicated_ranking_behavior(self):
        historical = [
            make_record(
                f"H{i}", 2022, "historical", "JOB_OLD", "existing",
                [("O1", "OldA"), ("O2", "OldB"), ("O3", "OldC")],
                ("DO", "old duty"), f"OldCo{i}",
            )
            for i in range(3)
        ]
        target = []
        for index in range(3):
            row = make_record(
                f"A{index}", 2023, "cluster A", "JOB_PENDING", "pending",
                [("A1", "A1"), ("A2", "A2"), ("A3", "A3")],
                ("DA", "A duty"), f"A-Co-{index}",
            )
            row["duplicate_cluster_id"] = f"DUP_A{index}"
            target.append(row)
        for index in range(5):
            row = dict(target[0])
            row["jd_id"] = f"A-copy-{index}"
            target.append(row)
        for index in range(4):
            row = make_record(
                f"B{index}", 2023, "cluster B", "JOB_PENDING", "pending",
                [("B1", "B1"), ("B2", "B2"), ("B3", "B3")],
                ("DB", "B duty"), f"B-Co-{index}",
            )
            row["duplicate_cluster_id"] = f"DUP_B{index}"
            target.append(row)
        config = MODULE.DiscoveryConfig(
            min_window_jds=1, low_confidence_window_jds=1,
            min_skill_df=1, min_edge_cooccurrence=1,
            min_cluster_support=1, min_candidate_support=2,
            enable_emerging_seed_clusters=False,
        )
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            input_path = root / "input.json"
            input_path.write_text(
                json.dumps({"records": historical + target}, ensure_ascii=False),
                encoding="utf-8",
            )
            results = {}
            for label, duplicate_aware in (("deduplicated", True), ("raw", False)):
                output_dir = root / label
                MODULE.run_pipeline(
                    input_path, output_dir, config, target_year=2023,
                    discovery_only=True,
                    duplicate_aware_statistics=duplicate_aware,
                )
                table = json.loads(next(
                    path for path in output_dir.glob("*.json")
                    if path.stat().st_size > 1_000 and "LLM" not in path.name
                    and isinstance(json.loads(path.read_text(encoding="utf-8")), list)
                    and json.loads(path.read_text(encoding="utf-8"))
                    and "stable_candidate_id" in json.loads(path.read_text(encoding="utf-8"))[0]
                ).read_text(encoding="utf-8"))
                results[label] = {
                    frozenset(row["required_skills"]): row for row in table
                }
            cluster_a = frozenset({"A1", "A2", "A3"})
            self.assertEqual(results["deduplicated"][cluster_a]["window_support"]["support_jd_count"], 3)
            self.assertEqual(results["raw"][cluster_a]["window_support"]["support_jd_count"], 8)
            self.assertGreater(
                results["raw"][cluster_a]["overall_score"],
                results["deduplicated"][cluster_a]["overall_score"],
            )


if __name__ == "__main__":
    unittest.main()
