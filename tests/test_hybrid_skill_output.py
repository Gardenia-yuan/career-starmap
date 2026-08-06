from __future__ import annotations

import unittest

from src.preprocessing.hybrid_skill_output import (
    assemble_hybrid_skill_output,
)


class HybridSkillOutputTests(unittest.TestCase):
    def test_unmapped_open_entity_is_retained_as_oov(self):
        result = assemble_hybrid_skill_output(
            open_spans=[{
                "raw_span": "新型推理框架X",
                "evidence": "熟练使用新型推理框架X",
                "label_type": "hard_skill",
                "requirement_status": "required",
                "extraction_confidence": 0.96,
            }],
            normalized_rows=[{
                "raw_span": "新型推理框架X",
                "decision": "unmapped",
                "normalization_confidence": 0.95,
            }],
        )
        self.assertEqual(result["counts"]["extracted_entities"], 1)
        self.assertEqual(result["counts"]["normalized_skills"], 0)
        self.assertEqual(result["counts"]["oov_or_unresolved_entities"], 1)

    def test_keyword_without_open_evidence_remains_candidate(self):
        result = assemble_hybrid_skill_output(
            open_spans=[],
            normalized_rows=[],
            keyword_rows=[{
                "raw_skill": "平台",
                "standard_name": "平台开发",
                "evidence": "负责平台建设",
                "confidence": 0.82,
            }],
        )
        self.assertEqual(
            result["keyword_candidates"][0]["publication_status"],
            "candidate_only",
        )

    def test_mapped_open_entity_has_both_entity_and_standard_outputs(self):
        result = assemble_hybrid_skill_output(
            open_spans=[{
                "raw_span": "机器学习",
                "evidence": "掌握机器学习",
                "label_type": "method_capability",
                "requirement_status": "required",
                "extraction_confidence": 0.98,
            }],
            normalized_rows=[{
                "raw_span": "机器学习",
                "decision": "map",
                "standard_name": "Machine Learning",
                "normalization_confidence": 0.99,
            }],
        )
        self.assertEqual(result["counts"]["extracted_entities"], 1)
        self.assertEqual(result["counts"]["normalized_skills"], 1)
        self.assertEqual(
            result["normalized_skills"][0]["standard_name"],
            "Machine Learning",
        )


if __name__ == "__main__":
    unittest.main()
