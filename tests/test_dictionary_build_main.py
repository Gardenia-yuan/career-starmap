import csv
import json
from pathlib import Path
import tempfile
import unittest

from tools.dictionary_maintenance.dictionary_build_main import (
    assert_review_types_allowed,
    build_plan,
    load_config,
)
from tools.dictionary_maintenance.dictionary_update_workflow import apply_approved, position_standard_names


ROOT = Path(__file__).resolve().parents[1]


class DictionaryBuildMainTests(unittest.TestCase):
    def test_config_registers_exactly_fourteen_audited_modules(self) -> None:
        config = load_config(ROOT / "config" / "dictionary_build_candidate_v1.json")
        self.assertEqual(len(config["module_destinations"]), 14)
        self.assertEqual(config["default_candidate_types"], ["skill", "position"])
        self.assertEqual(config["deferred_candidate_types"], ["responsibility", "scenario"])

    def test_plan_never_executes_or_changes_registry(self) -> None:
        config = load_config(ROOT / "config" / "dictionary_build_candidate_v1.json")
        plan = build_plan(config, Path("out"))
        self.assertEqual(plan["status"], "plan_only_not_executed")
        self.assertFalse(plan["safety"]["api_called"])
        self.assertFalse(plan["safety"]["registry_changed"])
        self.assertFalse(plan["safety"]["automatic_publication_allowed"])

    def test_v13_position_names_are_visible_to_review_tasks(self) -> None:
        data = {
            "standards": [
                {"standard_position_id": "POS_1", "standard_position_name": "算法工程师"},
                {"standard_position_id": "POS_2", "standard_position_name": "MLOps工程师"},
            ],
            "aliases": [],
        }
        self.assertEqual(position_standard_names(data), ["MLOps工程师", "算法工程师"])

    def test_deferred_approved_type_is_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "review.csv"
            with path.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.DictWriter(
                    handle,
                    fieldnames=["candidate_type", "human_decision"],
                )
                writer.writeheader()
                writer.writerow({"candidate_type": "scenario", "human_decision": "approve"})
            with self.assertRaises(ValueError):
                assert_review_types_allowed(path, {"skill", "position"})

    def test_program_prefilled_publication_is_not_human_approval(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "review.csv"
            with path.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.DictWriter(
                    handle,
                    fieldnames=["candidate_type", "publication_decision", "human_decision"],
                )
                writer.writeheader()
                writer.writerow({
                    "candidate_type": "scenario",
                    "publication_decision": "approve",
                    "human_decision": "",
                })
            assert_review_types_allowed(path, {"skill", "position"})

    def test_apply_requires_explicit_human_decision_when_enabled(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            skill = root / "skill.json"
            position = root / "position.json"
            responsibility = root / "responsibility.json"
            scenario = root / "scenario.json"
            skill.write_text(json.dumps({"skills": {}, "skill_synonyms": {}}), encoding="utf-8")
            position.write_text(json.dumps({"standards": [], "aliases": []}), encoding="utf-8")
            responsibility.write_text(json.dumps({"responsibility_taxonomy": []}), encoding="utf-8")
            scenario.write_text(json.dumps({"scenario_dictionary": []}), encoding="utf-8")
            review = root / "review.csv"
            fields = [
                "candidate_type", "decision", "raw_term", "suggested_standard_name",
                "publication_decision", "human_decision", "evidence_ids",
                "evidence_summary", "validation_errors", "frequency", "company_count",
                "aliases", "category", "layer",
            ]
            with review.open("w", encoding="utf-8-sig", newline="") as handle:
                writer = csv.DictWriter(handle, fieldnames=fields)
                writer.writeheader()
                writer.writerow({
                    "candidate_type": "skill", "decision": "add", "raw_term": "测试技能",
                    "suggested_standard_name": "测试技能", "publication_decision": "approve",
                    "human_decision": "", "evidence_ids": '["E1"]',
                    "evidence_summary": '["evidence"]', "validation_errors": "[]",
                    "frequency": "2", "company_count": "2", "aliases": "[]",
                    "category": "其他", "layer": "tools",
                })
            output = root / "candidate"
            counts = apply_approved(
                review, output, skill, position, responsibility, scenario,
                require_human_approval=True,
            )
            self.assertEqual(counts, {})
            result = json.loads((output / "skill_dict.reviewed.json").read_text(encoding="utf-8"))
            self.assertNotIn("测试技能", result["skills"])


if __name__ == "__main__":
    unittest.main()
