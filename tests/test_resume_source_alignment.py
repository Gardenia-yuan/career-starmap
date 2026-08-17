"""Evidence alignment tests that never expose the raw resume source."""

from __future__ import annotations

from src.resume.source_alignment import evaluate_resume_source


def test_source_alignment_flags_unsupported_skill() -> None:
    report = evaluate_resume_source(
        {"skills": [{"name": "Python"}, {"name": "Kubernetes"}]},
        "技能：Python。",
    )

    assert report["skill_evidence"]["supported"] == 1
    assert report["skill_evidence"]["unsupported"] == 1


def test_source_alignment_accepts_string_skills_case_insensitively() -> None:
    report = evaluate_resume_source(
        {"skills": ["Python", "FastAPI"]},
        "Built services with python and FASTAPI.",
    )

    assert report["skill_evidence"] == {
        "total": 2,
        "supported": 2,
        "unsupported": 0,
        "supported_skills": ["Python", "FastAPI"],
        "unsupported_skills": [],
    }


def test_source_alignment_uses_dictionary_aliases_without_substring_matches() -> None:
    alias_report = evaluate_resume_source(
        {"skills": ["Kubernetes"]},
        "Platform skills: K8s.",
    )
    substring_report = evaluate_resume_source(
        {"skills": ["Go"]},
        "Built services at Google.",
    )

    assert alias_report["skill_evidence"]["supported"] == 1
    assert substring_report["skill_evidence"]["unsupported"] == 1


def test_source_alignment_does_not_return_raw_source() -> None:
    raw_text = "private-user@example.com used Python"

    report = evaluate_resume_source({"skills": ["Python"]}, raw_text)

    assert raw_text not in repr(report)
    assert "raw_text" not in report
