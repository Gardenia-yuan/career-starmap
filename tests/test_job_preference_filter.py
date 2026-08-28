"""Tests for metadata filters applied before matcher RRF fusion."""

from __future__ import annotations

from app.models import JobPreferences
from app.services.job_preference_filter import (
    candidate_experience_years,
    education_rank,
    matches_job_preferences,
    required_experience_years,
    salary_to_monthly_yuan,
)
from rag.models import JobRecord


def _record(**values: str) -> JobRecord:
    return JobRecord(
        evidence_id="jd-1",
        title="Engineer",
        description="Example JD",
        **values,
    )


def test_parses_salary_education_and_experience_thresholds() -> None:
    assert salary_to_monthly_yuan("15K") == 15000
    assert salary_to_monthly_yuan("1.5万") == 15000
    assert salary_to_monthly_yuan("12000.0") == 12000
    assert education_rank("硕士研究生") == 3
    assert education_rank("本科及以上") == 2
    assert required_experience_years("3-5年") == 3
    assert required_experience_years("5年及以上") == 5
    assert required_experience_years("无需经验") == 0
    assert required_experience_years("应届生/本科生") == 0
    assert candidate_experience_years("具有4年相关经验") == 4


def test_matches_all_explicit_preferences() -> None:
    preferences = JobPreferences(
        expected_work_city="北京",
        minimum_acceptable_salary="15K",
        education="硕士",
        experience_duration="4年",
    )
    eligible = _record(
        city="北京",
        min_salary="16000",
        education_requirement="本科",
        experience_requirement="3-5年",
    )
    assert matches_job_preferences(eligible, preferences)
    assert not matches_job_preferences(_record(city="上海"), preferences)
    assert not matches_job_preferences(_record(city="北京", min_salary="14000"), preferences)
    assert not matches_job_preferences(
        _record(city="北京", min_salary="16000", education_requirement="博士"), preferences
    )
    assert not matches_job_preferences(
        _record(city="北京", min_salary="16000", education_requirement="本科", experience_requirement="5年及以上"),
        preferences,
    )


def test_unrestricted_experience_and_missing_nonmandatory_metadata_are_eligible() -> None:
    preferences = JobPreferences(education="本科", experience_duration="1年")
    assert matches_job_preferences(
        _record(education_requirement="", experience_requirement="应届毕业生"), preferences
    )
    assert matches_job_preferences(
        _record(education_requirement="大专及以上", experience_requirement="无需经验"), preferences
    )
