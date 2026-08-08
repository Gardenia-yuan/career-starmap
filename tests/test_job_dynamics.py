import importlib.util
import sys
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def load_module(name, relative_path):
    path = ROOT / relative_path
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


HEAT = load_module("job_heat_metrics", Path("src/analytics/job_heat_metrics.py"))
EVOLUTION = load_module("job_ability_evolution", Path("src/analytics/job_ability_evolution.py"))


def make_record(jd_id, year, job_id, job_name, company, city, skills, duties=None):
    duties = duties or [("D_CORE", "核心业务开发")]
    return {
        "jd_id": jd_id,
        "year": year,
        "standard_job_id": job_id,
        "standard_job_name": job_name,
        "job_family": "测试岗位族",
        "raw_job_title": job_name,
        "company": company,
        "city": city,
        "normalized_skills": [
            {
                "skill_id": skill_id,
                "standard_name": skill_name,
                "category": category,
                "parent_skill": parent,
                "evidence": f"需要{skill_name}",
                "confidence": 0.9,
            }
            for skill_id, skill_name, category, parent in skills
        ],
        "normalized_responsibilities": [
            {
                "responsibility_id": duty_id,
                "standard_name": duty_name,
                "evidence": duty_name,
                "confidence": 0.9,
            }
            for duty_id, duty_name in duties
        ],
    }


class JobHeatTest(unittest.TestCase):
    def test_growing_job_has_higher_latest_heat(self):
        records = []
        for index in range(2):
            records.append(make_record(f"a23_{index}", 2023, "A", "岗位A", f"A{index}", "北京", [], []))
        for index in range(8):
            records.append(make_record(f"b23_{index}", 2023, "B", "岗位B", f"B{index}", "上海", [], []))
        for index in range(6):
            records.append(make_record(f"a24_{index}", 2024, "A", "岗位A", f"A{index}", "北京", [], []))
        for index in range(4):
            records.append(make_record(f"b24_{index}", 2024, "B", "岗位B", f"B{index}", "上海", [], []))

        result = HEAT.calculate_job_heat(records, HEAT.HeatConfig(), partial_years=[])
        latest = {
            row["standard_job_id"]: row
            for row in result["annual_rows"]
            if row["year"] == 2024
        }
        self.assertTrue(latest["A"]["yoy_comparable"])
        self.assertGreater(latest["A"]["heat_score"], latest["B"]["heat_score"])
        self.assertIn("company", latest["A"]["effective_weights"])

    def test_partial_year_disables_yoy_component(self):
        records = [
            make_record("a23", 2023, "A", "岗位A", "A", "北京", [], []),
            make_record("a24", 2024, "A", "岗位A", "A", "北京", [], []),
        ]
        result = HEAT.calculate_job_heat(records, HEAT.HeatConfig(), partial_years=[2024])
        latest = next(row for row in result["annual_rows"] if row["year"] == 2024)
        self.assertFalse(latest["yoy_comparable"])
        self.assertNotIn("growth", latest["effective_weights"])

    def test_pending_raw_titles_are_not_counted_as_standard_jobs(self):
        mapped = make_record("mapped", 2024, "A", "岗位A", "企业A", "北京", [], [])
        pending = make_record("pending", 2024, "RAW_1", "原始标题一", "企业B", "上海", [], [])
        pending["job_is_pending"] = True
        result = HEAT.calculate_job_heat([mapped, pending], HEAT.HeatConfig(), partial_years=[])
        self.assertEqual({row["standard_job_id"] for row in result["summary_rows"]}, {"A"})
        self.assertEqual(result["metadata"]["unmapped_job_records"], 1)


class JobEvolutionTest(unittest.TestCase):
    def test_generic_job_detects_added_enhanced_weakened_and_replacement(self):
        old_skill = ("S_OLD", "旧框架", "开发框架", "框架")
        shared_skill = ("S_SHARED", "共享能力", "通用能力", "能力")
        new_skill = ("S_NEW", "新框架", "开发框架", "框架")
        records = []
        for year in (2023, 2024):
            for index in range(4):
                skills = [old_skill]
                if index < 2:
                    skills.append(shared_skill)
                records.append(make_record(
                    f"{year}_{index}", year, "JOB_GENERIC", "通用测试工程师",
                    f"企业{index}", "北京", skills,
                ))
        for index in range(5):
            skills = [shared_skill]
            if index < 4:
                skills.append(new_skill)
            if index == 0:
                skills.append(old_skill)
            records.append(make_record(
                f"2025_{index}", 2025, "JOB_GENERIC", "通用测试工程师",
                f"企业{index}", "北京", skills,
            ))

        result = EVOLUTION.calculate_evolution(
            records,
            EVOLUTION.EvolutionConfig(),
            target_year=2025,
            partial_years=[],
        )
        changes = {(row["item_id"], row["change_type"]) for row in result["changes"]}
        self.assertIn(("S_NEW", "新增候选"), changes)
        self.assertEqual(EVOLUTION.competition_change_action("新增候选"), "新增")
        self.assertEqual(EVOLUTION.competition_change_action("删除候选"), "删除")
        self.assertEqual(EVOLUTION.competition_change_action("增强"), "修改")
        self.assertEqual(EVOLUTION.competition_change_action("弱化"), "修改")
        self.assertIn(("S_SHARED", "增强"), changes)
        self.assertIn(("S_OLD", "弱化"), changes)
        self.assertTrue(result["replacements"])
        self.assertEqual(result["summaries"][0]["standard_job_name"], "通用测试工程师")

    def test_partial_year_suppresses_deletion(self):
        old_skill = ("S_OLD", "旧框架", "开发框架", "框架")
        records = [
            make_record(f"2024_{index}", 2024, "JOB_GENERIC", "通用测试工程师", "企业", "北京", [old_skill])
            for index in range(3)
        ] + [
            make_record(f"2025_{index}", 2025, "JOB_GENERIC", "通用测试工程师", "企业", "北京", [])
            for index in range(3)
        ]
        result = EVOLUTION.calculate_evolution(
            records,
            EVOLUTION.EvolutionConfig(baseline_windows=1),
            target_year=2025,
            partial_years=[2025],
        )
        self.assertFalse(any(row["change_type"] == "删除候选" for row in result["changes"]))

    def test_pending_raw_titles_are_excluded_from_existing_job_updates(self):
        skill = ("S_NEW", "新技能", "开发框架", "框架")
        records = [
            make_record("base", 2024, "A", "岗位A", "企业A", "北京", [skill]),
            make_record("current", 2025, "A", "岗位A", "企业A", "北京", [skill]),
            make_record("raw", 2025, "RAW", "未归一化标题", "企业B", "上海", [skill]),
        ]
        records[-1]["job_is_pending"] = True
        result = EVOLUTION.calculate_evolution(
            records, EVOLUTION.EvolutionConfig(min_current_job_jds=1, min_baseline_job_jds=1),
            target_year=2025, partial_years=[],
        )
        self.assertNotIn("未归一化标题", {row["standard_job_name"] for row in result["summaries"]})


if __name__ == "__main__":
    unittest.main()
