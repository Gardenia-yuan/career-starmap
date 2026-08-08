from __future__ import annotations

import unittest

from tools.evaluation.build_independent_skill_gold_v4 import (
    codex_singleton_decision,
)


class IndependentSkillGoldTests(unittest.TestCase):
    def test_accepts_high_confidence_technical_token_without_dictionary(self):
        decision, _ = codex_singleton_decision({
            "raw_span": "PyTorch",
            "extraction_confidence": 0.98,
        })
        self.assertEqual(decision, "accept")

    def test_rejects_generic_object(self):
        decision, reason = codex_singleton_decision({
            "raw_span": "图像",
            "extraction_confidence": 1.0,
        })
        self.assertEqual((decision, reason), ("reject", "generic_or_empty"))

    def test_rejects_credential_instead_of_treating_it_as_skill(self):
        decision, reason = codex_singleton_decision({
            "raw_span": "昇腾算子认证证书",
            "extraction_confidence": 1.0,
        })
        self.assertEqual(
            (decision, reason),
            ("reject", "credential_artifact_or_soft_requirement"),
        )

    def test_keeps_lower_confidence_single_model_entity_in_observe(self):
        decision, reason = codex_singleton_decision({
            "raw_span": "多传感器融合",
            "extraction_confidence": 0.9,
        })
        self.assertEqual(
            (decision, reason),
            ("observe", "single_model_below_0.95"),
        )


if __name__ == "__main__":
    unittest.main()
