from pathlib import Path
import tempfile
import unittest

from src.discovery import job_governance_main
from src.discovery.job_governance_main import build_plan


class JobGovernancePlanTests(unittest.TestCase):
    def test_output_directory_rejects_repository_root(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            input_path = Path(directory) / "structured.jsonl"

            with self.assertRaisesRegex(ValueError, "repository root"):
                job_governance_main.validate_output_dir(
                    job_governance_main.ROOT,
                    [input_path],
                )

    def test_output_directory_rejects_an_input_ancestor(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output_dir = Path(directory)
            input_path = output_dir / "inputs" / "structured.jsonl"

            with self.assertRaisesRegex(ValueError, "ancestor of an input"):
                job_governance_main.validate_output_dir(output_dir, [input_path])

    def test_output_directory_rejects_non_empty_directory(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            output_dir = Path(directory) / "governance-output"
            output_dir.mkdir()
            (output_dir / "existing.txt").write_text("preserve me", encoding="utf-8")

            with self.assertRaisesRegex(ValueError, "must be empty"):
                job_governance_main.validate_output_dir(
                    output_dir,
                    [Path(directory) / "structured.jsonl"],
                )

            self.assertEqual(
                (output_dir / "existing.txt").read_text(encoding="utf-8"),
                "preserve me",
            )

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
