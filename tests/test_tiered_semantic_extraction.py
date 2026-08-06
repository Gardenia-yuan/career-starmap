from __future__ import annotations

import unittest

from src.preprocessing.tiered_semantic_extraction import (
    build_llm_task,
    compact_clauses,
    validate_llm_result,
)
from src.preprocessing.open_skill_recall import (
    build_normalization_task,
    exact_skill_lookup,
    is_output_skill,
    validate_normalization,
    validate_open_spans,
)


class TieredSemanticExtractionTests(unittest.TestCase):
    def test_compact_clauses_deduplicates_and_filters_benefits(self) -> None:
        source = (
            "1.负责模型部署与在线推理；负责模型部署与在线推理；"
            "五险一金、带薪年假；2.熟练使用Python。"
        )
        self.assertEqual(
            compact_clauses(source),
            ["负责模型部署与在线推理", "熟练使用Python"],
        )

    def test_llm_task_only_contains_controlled_candidates(self) -> None:
        task = build_llm_task(
            task_id="JD1",
            raw_title="算法工程师",
            description="负责模型量化部署，熟练使用Python。",
            candidates={
                "rule_position": {"name": "算法工程师", "pending": False},
                "rule_skills": [{"standard_name": "Python"}],
                "semantic_skill_candidates": [
                    {"standard_name": "模型量化"},
                    {"standard_name": "Python"},
                ],
                "semantic_position_candidates": [],
                "semantic_responsibility_candidates": [],
                "semantic_scenario_candidates": [],
            },
        )
        self.assertEqual(
            task["allowed_skill_labels"],
            ["Python", "模型量化"],
        )
        self.assertEqual(task["allowed_position_labels"], ["算法工程师"])

    def test_llm_result_rejects_hallucinated_label_and_nonverbatim_evidence(self) -> None:
        task = {
            "task_id": "JD1",
            "raw_title": "算法工程师",
            "jd_text": "负责模型量化部署，熟练使用Python。",
            "allowed_position_labels": ["算法工程师"],
            "allowed_skill_labels": ["Python", "模型量化"],
            "allowed_responsibility_labels": [],
            "allowed_scenario_labels": [],
        }
        result = {
            "position": {
                "name": "算法工程师",
                "confidence": 0.95,
                "evidence": "算法工程师",
            },
            "skills": [
                {"name": "模型量化", "confidence": 0.88, "evidence": "模型量化部署"},
                {"name": "CUDA", "confidence": 0.99, "evidence": "模型量化部署"},
                {"name": "Python", "confidence": 0.99, "evidence": "熟练掌握Python"},
            ],
        }
        checked = validate_llm_result(task, result)
        self.assertEqual(
            [row["name"] for row in checked["skills"]],
            ["模型量化"],
        )
        self.assertEqual(len(checked["rejected"]), 2)

    def test_open_extraction_requires_literal_span_and_evidence(self) -> None:
        task = {
            "task_id": "JD1",
            "jd_text": "要求熟练使用Python和PyTorch完成模型训练。",
        }
        checked = validate_open_spans(task, {
            "spans": [
                {
                    "raw_span": "Python",
                    "evidence": "熟练使用Python和PyTorch",
                    "label_type": "hard_skill",
                    "requirement_status": "required",
                    "confidence": 0.95,
                },
                {
                    "raw_span": "CUDA",
                    "evidence": "熟练使用Python和PyTorch",
                    "label_type": "hard_skill",
                    "requirement_status": "required",
                    "confidence": 0.99,
                },
            ],
        })
        self.assertEqual([row["raw_span"] for row in checked], ["Python"])

    def test_open_normalization_can_keep_unmapped_instead_of_forcing_candidate(self) -> None:
        span = {
            "raw_span": "新型工具X",
            "evidence": "熟练使用新型工具X",
            "label_type": "hard_skill",
            "requirement_status": "required",
            "extraction_confidence": 0.9,
        }
        task = build_normalization_task(
            extraction_id="JD1",
            span=span,
            candidates=[{
                "standard_name": "Python",
                "embedding_score": 0.61,
                "dictionary_text": "技能名称：Python",
            }],
        )
        checked = validate_normalization(task, {
            "decision": "unmapped",
            "standard_name": "",
            "confidence": 0.96,
            "reason": "候选不等价",
        })
        self.assertEqual(checked["decision"], "unmapped")
        self.assertEqual(checked["standard_name"], "")

    def test_exact_alias_normalization_precedes_embedding(self) -> None:
        lookup = exact_skill_lookup({
            "skills": {"Kubernetes": {}},
            "skill_synonyms": {"Kubernetes": ["K8s"]},
        })
        self.assertEqual(lookup["k8s"], "Kubernetes")

    def test_literal_positive_mention_is_eligible_for_open_recall(self) -> None:
        self.assertTrue(is_output_skill({
            "label_type": "hard_skill",
            "requirement_status": "mentioned",
            "extraction_confidence": 0.95,
        }, 0.9))
        self.assertFalse(is_output_skill({
            "label_type": "hard_skill",
            "requirement_status": "negated",
            "extraction_confidence": 0.99,
        }, 0.9))


if __name__ == "__main__":
    unittest.main()
