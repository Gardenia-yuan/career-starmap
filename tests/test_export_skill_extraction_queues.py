from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from src.preprocessing.export_skill_extraction_queues import export_queues


class ExportSkillExtractionQueuesTests(unittest.TestCase):
    def test_llm_queues_obey_global_caps_and_priority(self):
        records = []
        for index in range(100):
            records.append({
                "jd_id": f"JD_{index:03d}",
                "raw_job_title": "算法工程师",
                "cleaned_description": "负责模型研发",
                "unique_skill_names": [],
                "skill_candidate_only_matches": [],
                "skill_extraction_route": {
                    "run_embedding": index < 20,
                    "run_flash": index < 30,
                    "run_pro": index < 10,
                    "review_priority": index,
                    "reasons": ["test"],
                },
            })
        with tempfile.TemporaryDirectory() as temp_dir:
            output_dir = Path(temp_dir)
            report = export_queues(records, output_dir)
            self.assertEqual(report["embedding"]["eligible_and_selected"], 20)
            self.assertEqual(report["flash"]["selected"], 10)
            self.assertEqual(report["flash"]["selected_high_risk"], 8)
            self.assertEqual(report["flash"]["selected_exploration"], 2)
            self.assertEqual(report["pro"]["selected"], 2)
            flash = [
                json.loads(line)
                for line in (output_dir / "flash_queue.jsonl")
                .read_text(encoding="utf-8")
                .splitlines()
            ]
            self.assertEqual(
                [item["review_priority"] for item in flash[:8]],
                list(range(29, 21, -1)),
            )


if __name__ == "__main__":
    unittest.main()
