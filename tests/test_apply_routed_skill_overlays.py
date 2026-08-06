from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

from src.preprocessing.apply_routed_skill_overlays import apply_overlays


class ApplyRoutedSkillOverlaysTests(unittest.TestCase):
    def test_stream_merge_adds_mapped_and_retains_oov(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            source = root / "input.jsonl"
            overlays = root / "overlays.jsonl"
            output = root / "output.jsonl"
            source.write_text(json.dumps({
                "jd_id": "JD1",
                "normalized_skills": [],
                "unique_skill_names": [],
                "unique_skill_ids": [],
            }, ensure_ascii=False) + "\n", encoding="utf-8")
            overlays.write_text(json.dumps({
                "task_id": "JD1",
                "extracted_entities": [{"raw_span": "Python"}],
                "normalized_skills": [{
                    "standard_name": "Python",
                    "raw_span": "Python",
                    "evidence": "熟悉Python",
                    "normalization_confidence": 0.98,
                }],
                "oov_or_unresolved_entities": [{"raw_span": "新工具"}],
                "keyword_candidates": [],
            }, ensure_ascii=False) + "\n", encoding="utf-8")
            report = apply_overlays(
                input_path=source,
                overlay_path=overlays,
                output_path=output,
                skill_data={
                    "skills": {
                        "Python": {"category": "编程语言", "layer": "工具"}
                    }
                },
            )
            row = json.loads(output.read_text(encoding="utf-8"))
            self.assertEqual(row["unique_skill_names"], ["Python"])
            self.assertEqual(
                row["oov_or_unresolved_skill_entities"][0]["raw_span"],
                "新工具",
            )
            self.assertEqual(report["normalized_skills_added"], 1)


if __name__ == "__main__":
    unittest.main()
