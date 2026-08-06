from pathlib import Path
import unittest

from src.discovery.job_governance_main import build_plan


class JobGovernancePlanTests(unittest.TestCase):
    def test_governance_plan_is_non_executing_and_review_gated(self) -> None:
        plan = build_plan(
            Path("structured.jsonl"),
            Path("discovery"),
            Path("governance"),
            Path("position_dictionary.json"),
            Path("flash.json"),
            Path("pro.json"),
            2026,
        )

        self.assertEqual(plan["status"], "plan_only_not_executed")
        self.assertFalse(plan["safety"]["api_called"])
        self.assertFalse(plan["safety"]["automatic_dictionary_publication"])
        self.assertEqual(plan["stages"][-1]["name"], "human_review")
        self.assertEqual(plan["stages"][-1]["execution"], "human_approval_required")

    def test_governance_plan_uses_guarded_llm_entry_only(self) -> None:
        plan = build_plan(
            Path("structured.jsonl"), Path("discovery"), Path("governance"),
            Path("position_dictionary.json"), Path("flash.json"), Path("pro.json"), None,
        )

        api_stages = [
            row for row in plan["stages"]
            if row["execution"] == "explicit_api_budget_required"
        ]
        self.assertTrue(api_stages)
        self.assertEqual(
            {row["entry"] for row in api_stages},
            {"src/discovery/run_guarded_llm_tasks.py"},
        )
        self.assertTrue(
            plan["module_policy"]["src/discovery/llm_workflow.py"].endswith("only")
        )


if __name__ == "__main__":
    unittest.main()
