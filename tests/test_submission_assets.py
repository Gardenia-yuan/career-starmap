from __future__ import annotations

import json
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class SubmissionAssetsTests(unittest.TestCase):
    def test_regression_bundle_has_declared_case_counts(self) -> None:
        directory = ROOT / "data" / "evaluation" / "submission"
        report = json.loads((directory / "validation_report.json").read_text())

        self.assertEqual(report["total_case_count"], 600)
        self.assertTrue(report["coverage_requirement"]["minimum_satisfied"])
        for filename, count in (
            ("jd_regression_cases.jsonl", 200),
            ("resume_regression_cases.jsonl", 100),
            ("matching_regression_cases.jsonl", 300),
        ):
            rows = (directory / filename).read_text(encoding="utf-8").splitlines()
            self.assertEqual(len(rows), count)
            self.assertTrue(all(json.loads(row)["case_id"] for row in rows))

    def test_new_and_existing_job_cases_include_sources_and_graphs(self) -> None:
        directory = ROOT / "examples" / "competition_demo"
        new_job = json.loads((directory / "new_job_case.json").read_text())
        existing = json.loads((directory / "existing_job_case.json").read_text())

        self.assertGreaterEqual(len(new_job["source_records"]), 1)
        self.assertTrue(new_job["job_definition"]["required_skills"])
        self.assertTrue(new_job["graph_payload"]["relationships"])
        self.assertGreaterEqual(len(existing["source_records"]), 2)
        self.assertTrue(existing["ability_changes"])
        self.assertTrue(existing["graph_payload"]["relationships"])


if __name__ == "__main__":
    unittest.main()
