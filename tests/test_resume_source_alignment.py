"""Tests for reference-free resume source alignment evaluation."""

from __future__ import annotations

from app.models import Education, Project, ResumeData, WorkExperience
from scripts.evaluate_resume_source_alignment import evaluate_resume_source


def test_skills_are_supported_by_source_and_aliases_are_normalized() -> None:
    resume = ResumeData(
        technical_skills=["python3", "PyTorch"],
        raw_text="技能：Python、PyTorch。",
    )

    report = evaluate_resume_source(resume)

    assert report["components"]["skill_evidence"]["precision"] == 1.0
    assert report["components"]["skill_discoverable_recall"] == 1.0
    assert report["evidence_items"][0]["supported"] is True


def test_unsupported_skill_is_counted_as_false_positive() -> None:
    resume = ResumeData(
        technical_skills=["Python", "Kubernetes"],
        raw_text="技能：Python。",
    )

    report = evaluate_resume_source(resume)
    metric = report["components"]["skill_evidence"]

    assert metric["tp"] == 1
    assert metric["fp"] == 1
    assert metric["precision"] == 0.5
    assert report["components"]["skill_discoverable_recall"] == 1.0


def test_profile_fields_use_source_evidence_and_dates_are_normalized() -> None:
    resume = ResumeData(
        work_experience=[WorkExperience(company="ABC", role="算法工程师", years="2022 - 2024")],
        education=[Education(institution="北航", degree="硕士", field="计算机", years="2020")],
        projects=[Project(name="视觉项目", technologies=["Python"])],
        certifications=["AWS"] ,
        raw_text="ABC 算法工程师 2022-2024\n北航 硕士 计算机 2020\n视觉项目 Python\nAWS",
    )

    report = evaluate_resume_source(resume)

    assert report["components"]["profile_evidence"]["precision"] == 1.0
    assert report["components"]["schema_consistency"] == 1.0


def test_invalid_date_lowers_schema_consistency() -> None:
    resume = ResumeData(
        work_experience=[WorkExperience(role="工程师", years="2025 - 2020")],
        raw_text="工程师 2025 - 2020",
    )

    report = evaluate_resume_source(resume)

    assert report["components"]["schema_consistency"] < 1.0
    assert report["schema_errors"]


def test_raw_text_is_required() -> None:
    try:
        evaluate_resume_source(ResumeData(technical_skills=["Python"]))
    except ValueError as exc:
        assert "raw_text" in str(exc)
    else:
        raise AssertionError("Expected raw_text validation error")
