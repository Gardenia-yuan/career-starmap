"""Tests for reproducible matching evaluation metrics."""

from __future__ import annotations

from scripts.evaluate_matching import evaluate_cases, ndcg_at_k


def test_ndcg_at_k_perfect_order() -> None:
    assert ndcg_at_k(["jd_a", "jd_b"], {"jd_a", "jd_b"}, 2) == 1.0


def test_ndcg_at_k_penalizes_later_relevant_result() -> None:
    score = ndcg_at_k(["jd_x", "jd_a"], {"jd_a"}, 2)
    assert 0.0 < score < 1.0


def test_evaluate_cases_reports_top_k_hit_rate() -> None:
    class FakeMatcher:
        def match(self, resume, top_k, target_role):
            class Item:
                def __init__(self, evidence_id):
                    self.evidence_id = evidence_id

            class Result:
                matches = [Item("jd_a"), Item("jd_x")]

            return Result()

    cases = [
        {
            "resume": {"summary": "A", "technical_skills": ["Python"]},
            "relevant_evidence_ids": ["jd_a"],
        },
        {
            "resume": {"summary": "B", "technical_skills": ["Java"]},
            "relevant_evidence_ids": ["jd_b"],
        },
    ]
    metrics = evaluate_cases(FakeMatcher(), cases, top_k=2)

    assert metrics["sample_count"] == 2.0
    assert metrics["top_2_hit_rate"] == 0.5
    assert 0.0 < metrics["ndcg_at_2"] < 1.0
