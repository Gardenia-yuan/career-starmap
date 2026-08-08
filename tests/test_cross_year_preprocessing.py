import json
import sqlite3
import tempfile
import unittest
import csv
from pathlib import Path

from tools.dictionary_maintenance.compare_dictionary_reviews import classify
from src.common.data_isolation import assert_allowed_path
from tools.dictionary_maintenance.auto_dictionary_update import (
    create_pro_publication_review,
    load_update_sets,
)
from tools.dictionary_maintenance.deepseek_low_confidence_workflow import select_records, validate_result
from tools.dictionary_maintenance.dictionary_update_workflow import (
    apply_approved,
    ensure_non_blind_source,
    extract_open_vocabulary_phrases,
    mine_candidates,
    normalize_title,
)
from src.preprocessing.prepare_cross_year_data import (
    SkillMatcher,
    extraction_assessment,
    position_family,
    record_hash,
)
from tools.dictionary_maintenance.prepare_consensus_publication import create_publication_review
from src.analytics.skill_trend_metrics import load_records as load_skill_trend_records
from src.common.dictionary_paths import dictionary_paths


class CrossYearPreprocessingTest(unittest.TestCase):
    def setUp(self):
        root = Path(__file__).resolve().parents[1]
        self.skill_data = json.loads(
            dictionary_paths("seed")["skill"].read_text(encoding="utf-8")
        )

    def test_cross_year_hash_preserves_same_company_job_in_different_years(self):
        hash_2025 = record_hash(2025, "甲公司", "算法工程师", "负责模型训练")
        hash_2026 = record_hash(2026, "甲公司", "算法工程师", "负责模型训练")
        self.assertNotEqual(hash_2025, hash_2026)
        self.assertEqual(hash_2025, record_hash(2025, "甲公司", "算法工程师", "负责模型训练"))

    def test_skill_matcher_merges_k8s_and_avoids_es_substring(self):
        matcher = SkillMatcher(self.skill_data)
        rows = matcher.match("负责services平台建设，使用K8s和Elasticsearch部署服务")
        names = [row["standard_name"] for row in rows]
        self.assertIn("Kubernetes", names)
        self.assertIn("Elasticsearch", names)
        self.assertNotIn("K8s", names)
        self.assertEqual(names.count("Elasticsearch"), 1)

    def test_skill_matcher_recognizes_chinese_ai_aliases(self):
        matcher = SkillMatcher(self.skill_data)
        rows = matcher.match("负责大语言模型与自然语言处理系统研发，采用检索增强生成技术")
        names = {row["standard_name"] for row in rows}
        self.assertTrue({"LLM", "NLP", "RAG"}.issubset(names))

    def test_agent_skill_requires_llm_application_context(self):
        skill_data = {
            "skills": {"Agent": {"category": "AI算法", "layer": "ai"}},
            "skill_synonyms": {"Agent": ["Agent"]},
        }
        matcher = SkillMatcher(skill_data)
        positive = matcher.match("使用大模型、RAG和智能体工作流开发企业知识助手")
        negative = matcher.match("研究游戏NPC、行为树和多智能体强化学习算法")
        misleading = matcher.match("负责门店智能体验顾问的客户接待工作")
        self.assertIn("Agent", {row["standard_name"] for row in positive})
        self.assertNotIn("Agent", {row["standard_name"] for row in negative})
        self.assertNotIn("Agent", {row["standard_name"] for row in misleading})

    def test_skill_matcher_distinguishes_soc_case_and_skips_negation(self):
        skill_data = {
            "skills": {
                "SOC": {"category": "信息安全", "layer": "security"},
                "SoC": {"category": "硬件开发", "layer": "hardware"},
                "Python": {"category": "编程语言", "layer": "language"},
            },
            "skill_synonyms": {"SOC": ["SOC"], "SoC": ["SoC"], "Python": ["Python"]},
        }
        matcher = SkillMatcher(skill_data)
        security = {row["standard_name"] for row in matcher.match("负责SOC安全运营平台建设")}
        hardware = {row["standard_name"] for row in matcher.match("负责SoC芯片设计和验证")}
        negated = {row["standard_name"] for row in matcher.match("本岗位不要求Python，主要负责销售")}
        self.assertEqual(security, {"SOC"})
        self.assertEqual(hardware, {"SoC"})
        self.assertNotIn("Python", negated)

    def test_skill_matcher_requires_context_for_ambiguous_v52_aliases(self):
        skill_data = {
            "skills": {
                "CAN总线": {"category": "通信协议", "layer": "protocol"},
                "Spring Framework": {"category": "开发框架", "layer": "framework"},
                "Hadoop YARN": {"category": "大数据", "layer": "bigdata"},
            },
            "skill_synonyms": {
                "CAN总线": ["CAN"],
                "Spring Framework": ["spring"],
                "Hadoop YARN": ["Yarn"],
            },
        }
        matcher = SkillMatcher(skill_data)
        negative = {
            row["standard_name"]
            for row in matcher.match("We can deliver the spring campaign using Yarn scripts.")
        }
        positive = {
            row["standard_name"]
            for row in matcher.match(
                "负责车载CAN总线通信，使用Java Spring开发后端，并维护Hadoop YARN资源调度。"
            )
        }
        self.assertEqual(negative, set())
        self.assertEqual(
            positive,
            {"CAN总线", "Spring Framework", "Hadoop YARN"},
        )

    def test_skill_matcher_marks_awareness_separately(self):
        skill_data = {
            "skills": {"RAG": {"category": "AI算法", "layer": "ai"}},
            "skill_synonyms": {"RAG": ["RAG"]},
        }
        rows = SkillMatcher(skill_data).match("了解RAG相关技术，有实际项目经验者优先")
        self.assertEqual(rows[0]["source_type"], "awareness")
        self.assertLess(rows[0]["confidence"], 0.8)

    def test_skill_matcher_uses_only_explicit_hierarchy_implications(self):
        skill_data = {
            "skills": {
                "MySQL": {"category": "数据库", "layer": "database"},
                "SQL": {"category": "编程语言", "layer": "language"},
            },
            "skill_synonyms": {"MySQL": ["MySQL"], "SQL": ["SQL"]},
            "skill_implications": {"MySQL": ["SQL"]},
        }
        rows = SkillMatcher(skill_data).match("熟练使用MySQL进行数据库开发")
        by_name = {row["standard_name"]: row for row in rows}
        self.assertEqual(set(by_name), {"MySQL", "SQL"})
        self.assertEqual(by_name["SQL"]["source_type"], "inferred")
        self.assertEqual(by_name["SQL"]["inferred_from"], "MySQL")

    def test_position_family_prefers_standard_mapping(self):
        data = {
            "position_family_by_standard": {"人工智能讲师": "研发"},
            "position_type_map": {"销售": ["讲师"]},
        }
        self.assertEqual(position_family("人工智能讲师", "人工智能讲师", data), "研发")

    def test_llm_result_requires_dictionary_and_verbatim_evidence(self):
        task = {
            "task_id": "JD_TEST",
            "jd_text": "负责使用Python建设RAG知识库。",
            "allowed_standard_skills": ["Python", "RAG"],
            "allowed_standard_jobs": ["AI应用开发工程师"],
        }
        result = {
            "job": {"decision": "existing", "standard_name": "AI应用开发工程师"},
            "skills": [
                {"standard_name": "Python", "evidence": "使用Python"},
                {"standard_name": "不存在技能", "evidence": "建设RAG知识库"},
                {"standard_name": "RAG", "evidence": "原文没有的句子"},
            ],
            "dictionary_candidates": [
                {"type": "responsibility", "raw_term": "知识库建设", "evidence": "建设RAG知识库"},
                {"type": "skill", "raw_term": "幻觉技能", "evidence": "不存在"},
            ],
        }
        checked = validate_result(task, result)
        self.assertEqual([row["standard_name"] for row in checked["validated_skills"]], ["Python"])
        self.assertEqual(len(checked["rejected_skills"]), 2)
        self.assertEqual(len(checked["dictionary_candidates"]), 1)

    def test_dictionary_miner_requires_frequency_and_company_coverage(self):
        rows = [
            {
                "jd_id": f"JD_{index}", "year": 2026, "company": company,
                "raw_job_title": "智能体工程师", "job_is_pending": True,
                "cleaned_description": "负责使用DifyX构建企业智能体平台",
            }
            for index, company in enumerate(["甲公司", "乙公司", "甲公司"], start=1)
        ]
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "records.jsonl"
            path.write_text("\n".join(json.dumps(row, ensure_ascii=False) for row in rows), encoding="utf-8")
            candidates = mine_candidates(path, min_frequency=2, min_companies=2, max_records=0)
        keys = {(row["candidate_type"], row["raw_term"]) for row in candidates}
        self.assertIn(("skill", "DifyX"), keys)
        self.assertIn(("position", "智能体工程师"), keys)

    def test_open_vocabulary_miner_extracts_chinese_skill_responsibility_and_scenario(self):
        found = extract_open_vocabulary_phrases(
            "熟悉特征工程、模型压缩和知识蒸馏经验；"
            "负责模型部署与性能优化；面向智能制造场景提供算法方案。"
        )
        keys = {(candidate_type, term) for candidate_type, term, _ in found}
        self.assertIn(("skill", "特征工程"), keys)
        self.assertIn(("skill", "模型压缩"), keys)
        self.assertIn(("skill", "知识蒸馏"), keys)
        self.assertIn(("responsibility", "模型部署与性能优化"), keys)
        self.assertIn(("scenario", "智能制造"), keys)

    def test_dictionary_miner_aggregates_variants_by_jd_and_keeps_long_tail_observation(self):
        rows = [
            {
                "jd_id": "JD_1", "year": 2025, "company": "甲公司",
                "raw_job_title": "算法工程师", "job_is_pending": False,
                "cleaned_description": "使用LangGraph和lang-graph构建智能体。",
            },
            {
                "jd_id": "JD_2", "year": 2026, "company": "乙公司",
                "raw_job_title": "算法工程师", "job_is_pending": False,
                "cleaned_description": "使用LANGGRAPH构建智能体。",
            },
            {
                "jd_id": "JD_3", "year": 2026, "company": "甲公司",
                "raw_job_title": "算法工程师", "job_is_pending": False,
                "cleaned_description": "熟悉冷门蒸馏方法。",
            },
        ]
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            path = root / "records.jsonl"
            skill_dict = root / "skill.json"
            responsibility_dict = root / "responsibility.json"
            scenario_dict = root / "scenario.json"
            aggregation_db = root / "candidate_aggregation.sqlite3"
            path.write_text(
                "\n".join(json.dumps(row, ensure_ascii=False) for row in rows),
                encoding="utf-8",
            )
            skill_dict.write_text('{"skills":{},"skill_synonyms":{}}', encoding="utf-8")
            responsibility_dict.write_text('{"responsibility_taxonomy":[]}', encoding="utf-8")
            scenario_dict.write_text('{"scenario_dictionary":[]}', encoding="utf-8")
            inventory = mine_candidates(
                path, min_frequency=2, min_companies=2, max_records=0,
                skill_dict_path=skill_dict,
                responsibility_dict_path=responsibility_dict,
                scenario_dict_path=scenario_dict,
                include_observations=True,
            )
            sqlite_inventory = mine_candidates(
                path, min_frequency=2, min_companies=2, max_records=0,
                skill_dict_path=skill_dict,
                responsibility_dict_path=responsibility_dict,
                scenario_dict_path=scenario_dict,
                include_observations=True,
                aggregation_backend="sqlite",
                observation_limit=100,
                aggregation_db_path=aggregation_db,
            )
            aggregation_report = dict(mine_candidates.last_report)
            connection = sqlite3.connect(aggregation_db)
            try:
                ledger_candidate_count = connection.execute(
                    "SELECT COUNT(*) FROM candidate"
                ).fetchone()[0]
            finally:
                connection.close()
            ledger_was_retained = aggregation_db.exists()
        summary = lambda rows: {
            (row["candidate_type"], row["candidate_id"]): (
                row["frequency"], row["company_count"], row["status"]
            )
            for row in rows
        }
        self.assertEqual(summary(inventory), summary(sqlite_inventory))
        self.assertTrue(ledger_was_retained)
        self.assertEqual(
            ledger_candidate_count,
            aggregation_report["discovered_candidate_count"],
        )
        self.assertEqual(
            aggregation_report["observation_total_count"],
            sum(row["status"] == "observe" for row in inventory),
        )
        langgraph = next(
            row for row in inventory
            if row["candidate_type"] == "skill" and row["raw_term"].casefold() == "langgraph"
        )
        self.assertEqual(langgraph["frequency"], 2)
        self.assertEqual(langgraph["company_count"], 2)
        self.assertEqual(langgraph["status"], "review")
        long_tail = next(
            row for row in inventory
            if row["candidate_type"] == "skill" and row["raw_term"] == "冷门蒸馏方法"
        )
        self.assertEqual(long_tail["status"], "observe")
        self.assertTrue(long_tail["observation_reasons"])

    def test_dictionary_update_rejects_blind_source_path(self):
        with self.assertRaises(ValueError):
            ensure_non_blind_source(Path("data/evaluation/blind/future_300_holdout.jsonl"))
        with self.assertRaises(ValueError):
            assert_allowed_path(Path("data/evaluation/development_copyblind/source.csv"))
        with self.assertRaises(ValueError):
            assert_allowed_path(Path("data/evaluation/开发盲测副本/source.csv"))
        with self.assertRaises(ValueError):
            assert_allowed_path(Path("data/evaluation/NEWTEST/final_200.xlsx"))

    def test_dictionary_candidate_title_removes_bracketed_annotations(self):
        self.assertEqual(
            normalize_title("Python算法工程师（急聘）【上海】{MJ001}"),
            "Python算法工程师",
        )

    def test_human_approval_writes_four_versioned_dictionaries(self):
        fields = [
            "candidate_id", "candidate_type", "raw_term", "decision",
            "suggested_standard_name", "definition", "aliases", "human_decision",
            "frequency", "company_count", "evidence_ids", "evidence_summary",
            "validation_errors",
        ]
        rows = [
            {
                "candidate_id": "R1", "candidate_type": "responsibility", "raw_term": "模型红队评测",
                "decision": "add", "suggested_standard_name": "模型红队评测",
                "definition": "评估模型安全风险", "aliases": "[]", "human_decision": "approve",
                "frequency": "2", "company_count": "2",
                "evidence_ids": '["EV1","EV2"]',
                "evidence_summary": '["JD1证据","JD2证据"]', "validation_errors": "[]",
            },
            {
                "candidate_id": "S1", "candidate_type": "scenario", "raw_term": "科研助手",
                "decision": "add", "suggested_standard_name": "科研助手",
                "definition": "面向科研流程的智能辅助", "aliases": "[]", "human_decision": "approve",
                "frequency": "2", "company_count": "2",
                "evidence_ids": '["EV1","EV2"]',
                "evidence_summary": '["JD1证据","JD2证据"]', "validation_errors": "[]",
            },
        ]
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            review = root / "review.csv"
            with review.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=fields)
                writer.writeheader()
                writer.writerows(rows)
            output = root / "reviewed"
            counts = apply_approved(review, output)
            self.assertEqual(counts["responsibilities_added"], 1)
            self.assertEqual(counts["scenarios_added"], 1)
            for name in (
                "skill_dict.reviewed.json", "position_dict.reviewed.json",
                "responsibility_dict.reviewed.json", "scenario_dict.reviewed.json",
            ):
                self.assertTrue((output / name).exists())

    def test_llm_review_requires_focused_ai_title_not_generic_missing_field(self):
        generic = extraction_assessment(
            "软件开发工程师", "负责技术平台开发与系统维护。" * 8, "甲公司",
            {"confidence": 0.62, "pending": True}, [], [], [],
        )
        focused = extraction_assessment(
            "大模型智能体算法工程师", "负责新一代智能系统的研发、落地和持续优化。" * 8, "甲公司",
            {"confidence": 0.62, "pending": True}, [], [], [],
        )
        self.assertEqual(generic["review_priority"], 1)
        self.assertFalse(generic["llm_review_required"])
        self.assertEqual(focused["review_priority"], 3)
        self.assertTrue(focused["llm_review_required"])
        self.assertIn("skill", focused["components"])

    def test_llm_selection_is_year_balanced_and_priority_filtered(self):
        rows = []
        for year in (2025, 2026):
            for index in range(4):
                rows.append({
                    "jd_id": f"JD_{year}_{index}", "year": year,
                    "review_priority": 2, "extraction_confidence": 0.5 + index / 100,
                })
            rows.append({
                "jd_id": f"JD_{year}_LOW", "year": year,
                "review_priority": 1, "extraction_confidence": 0.1,
            })
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "low.jsonl"
            path.write_text(
                "\n".join(json.dumps(row, ensure_ascii=False) for row in rows), encoding="utf-8"
            )
            selected, report = select_records(path, max_records=4, min_priority=2)
        self.assertEqual(report["eligible_rows"], 8)
        self.assertEqual(report["selected_by_year"], {2025: 2, 2026: 2})
        self.assertTrue(all(row["review_priority"] >= 2 for row in selected))

    def test_dictionary_publication_inherits_custom_previous_version(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            bases = {
                "skill": root / "skill.json",
                "position": root / "position.json",
                "responsibility": root / "responsibility.json",
                "scenario": root / "scenario.json",
            }
            bases["skill"].write_text(json.dumps({
                "skills": {"CustomSeed": {"category": "测试", "layer": "tools"}},
                "skill_synonyms": {"CustomSeed": ["customseed"]},
            }, ensure_ascii=False), encoding="utf-8")
            bases["position"].write_text(json.dumps({
                "position_standard": {"自定义岗位": ["自定义岗位"]}
            }, ensure_ascii=False), encoding="utf-8")
            bases["responsibility"].write_text(json.dumps({
                "responsibility_taxonomy": [{"responsibility_id": "RESP_001", "standard_name": "自定义职责", "aliases": []}]
            }, ensure_ascii=False), encoding="utf-8")
            bases["scenario"].write_text(json.dumps({
                "scenario_dictionary": [{"scenario_id": "SCENE_001", "standard_name": "自定义场景", "aliases": []}]
            }, ensure_ascii=False), encoding="utf-8")
            review = root / "review.csv"
            review.write_text("human_decision,candidate_type,decision,raw_term,suggested_standard_name\n", encoding="utf-8-sig")
            output = root / "out"
            apply_approved(
                review, output, bases["skill"], bases["position"],
                bases["responsibility"], bases["scenario"],
            )
            inherited = json.loads((output / "skill_dict.reviewed.json").read_text(encoding="utf-8"))
            self.assertIn("CustomSeed", inherited["skills"])

    def test_dual_model_review_requires_valid_matching_action_and_target(self):
        flash = {
            "candidate_type": "skill", "decision": "add",
            "suggested_standard_name": "LangGraph", "category": "AI框架",
            "layer": "tools", "confidence": "0.91", "validation_errors": "[]",
        }
        pro = dict(flash, confidence="0.88")
        self.assertEqual(classify(flash, pro)[0], "strong_action_consensus")

        conflicting = dict(pro, decision="observe")
        self.assertEqual(classify(flash, conflicting)[0], "decision_conflict")

        invalid = dict(pro, validation_errors='["标准名缺少依据"]')
        self.assertEqual(classify(flash, invalid)[0], "validation_attention")

    def test_consensus_publication_only_approves_strong_actions(self):
        fields = [
            "candidate_id", "candidate_type", "raw_term", "frequency", "company_count",
            "years", "evidence_summary", "pro_decision", "pro_standard_name", "pro_category",
            "pro_layer", "pro_confidence", "pro_reason", "pro_aliases", "pro_definition",
            "pro_evidence_ids", "pro_validation_errors", "consensus_status",
        ]
        rows = [
            {
                "candidate_id": "A", "candidate_type": "skill", "raw_term": "LangGraph",
                "pro_decision": "add", "pro_standard_name": "LangGraph", "pro_category": "AI框架",
                "pro_layer": "tools", "pro_confidence": "0.9", "pro_aliases": "[]",
                "pro_evidence_ids": "[]", "pro_validation_errors": "[]",
                "consensus_status": "strong_action_consensus",
            },
            {
                "candidate_id": "B", "candidate_type": "skill", "raw_term": "噪声",
                "pro_decision": "add", "pro_standard_name": "噪声", "pro_category": "其他",
                "pro_layer": "tools", "pro_confidence": "0.9", "pro_aliases": "[]",
                "pro_evidence_ids": "[]", "pro_validation_errors": "[]",
                "consensus_status": "decision_conflict",
            },
        ]
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "consensus.csv"
            output = Path(temp_dir) / "publication.csv"
            with source.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=fields)
                writer.writeheader()
                writer.writerows(rows)
            report = create_publication_review(source, output)
            with output.open(encoding="utf-8-sig", newline="") as handle:
                published = list(csv.DictReader(handle))
        self.assertEqual(report["approved"], 1)
        self.assertEqual(published[0]["publication_decision"], "approve")
        self.assertEqual(published[1]["publication_decision"], "hold")

    def test_skill_trend_loader_accepts_jsonl(self):
        with tempfile.TemporaryDirectory() as temp_dir:
            path = Path(temp_dir) / "records.jsonl"
            path.write_text('{"jd_id":"A"}\n{"jd_id":"B"}\n', encoding="utf-8")
            rows = load_skill_trend_records(path)
        self.assertEqual([row["jd_id"] for row in rows], ["A", "B"])

    def test_auto_update_deduplicates_sources_and_rejects_blind_file(self):
        fields = ["企业名称", "招聘岗位", "职位描述", "招聘发布年份", "标注技能标签"]
        row = {
            "企业名称": "甲公司", "招聘岗位": "智能体工程师",
            "职位描述": "负责LangGraph智能体应用开发", "招聘发布年份": "2026",
            "标注技能标签": "LangGraph",
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            first = root / "old_test_2026.csv"
            duplicate = root / "old_test_copy_2026.csv"
            for path in (first, duplicate):
                with path.open("w", encoding="utf-8-sig", newline="") as handle:
                    writer = csv.DictWriter(handle, fieldnames=fields)
                    writer.writeheader()
                    writer.writerow(row)
            rows, manifest = load_update_sets([first, duplicate])
            blind = root / "future_300_blind.csv"
            blind.write_text("x\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                load_update_sets([blind])
        self.assertEqual(len(rows), 1)
        self.assertEqual(manifest["duplicates_skipped"], 1)

    def test_pro_publication_requires_cross_evidence_and_holds_distinct_merge(self):
        safe = {
            "candidate_id": "SAFE", "candidate_type": "skill", "raw_term": "LangGraph",
            "frequency": 3, "company_count": 3, "years": [2025, 2026],
            "evidence_summary": ["EV1 | LangGraph开发", "EV2 | 熟悉LangGraph"],
            "decision": "add", "suggested_standard_name": "LangGraph",
            "category": "AI算法", "layer": "ai", "aliases": ["langgraph"],
            "definition": "智能体工作流框架", "reason": "跨企业证据充分",
            "confidence": 0.98, "evidence_ids": ["EV1", "EV2"],
            "validation_errors": [],
        }
        unsafe_merge = {
            **safe,
            "candidate_id": "UNSAFE", "raw_term": "Caffe",
            "decision": "merge_alias", "suggested_standard_name": "TensorFlow",
            "evidence_summary": [
                "EV1 | 熟悉Caffe、TensorFlow框架",
                "EV2 | 使用Caffe和TensorFlow",
            ],
        }
        with tempfile.TemporaryDirectory() as temp_dir:
            output = Path(temp_dir) / "publication.csv"
            report = create_pro_publication_review([safe, unsafe_merge], output)
            with output.open(encoding="utf-8-sig", newline="") as handle:
                rows = list(csv.DictReader(handle))
        self.assertEqual(report["approved"], 1)
        self.assertEqual(rows[0]["publication_decision"], "approve")
        self.assertEqual(rows[1]["publication_decision"], "hold")
        self.assertIn("raw_and_target_cooccur_as_distinct_terms", rows[1]["hold_reasons"])


if __name__ == "__main__":
    unittest.main()
