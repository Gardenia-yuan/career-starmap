"""Structured resume-preference filters for recalled JD evidence."""

from __future__ import annotations

import re
from typing import Any

from app.models import JobPreferences
from rag.models import JobRecord


_EDUCATION_RANK = {
    "大专": 1,
    "专科": 1,
    "本科": 2,
    "学士": 2,
    "硕士": 3,
    "研究生": 3,
    "博士": 4,
}
_NO_EXPERIENCE_REQUIREMENT = re.compile(
    r"无需经验|无经验|不限经验|经验不限|应届生|应届毕业生|本科生|在校生|实习生",
    re.IGNORECASE,
)
_NUMBER_WITH_SALARY_UNIT = re.compile(r"(\d+(?:\.\d+)?)\s*(k|千|万)?", re.IGNORECASE)
_YEAR_NUMBER = re.compile(r"(\d+(?:\.\d+)?)\s*(?:年|years?)", re.IGNORECASE)
_YEAR_RANGE = re.compile(
    r"(\d+(?:\.\d+)?)\s*(?:-|—|–|~|至|到)\s*(\d+(?:\.\d+)?)\s*(?:年|years?)",
    re.IGNORECASE,
)


def _clean(value: Any) -> str:
    return "".join(str(value or "").split())


def salary_to_monthly_yuan(value: Any) -> float | None:
    """Parse a salary value to RMB/month without inferring a missing unit."""
    text = _clean(value).lower()
    if not text:
        return None
    match = _NUMBER_WITH_SALARY_UNIT.search(text)
    if not match:
        return None
    amount = float(match.group(1))
    unit = match.group(2)
    if unit in {"k", "千"}:
        return amount * 1000
    if unit == "万":
        return amount * 10000
    # Chroma's min_salary metadata is stored in RMB/month as a bare number.
    return amount


def education_rank(value: Any) -> int | None:
    text = _clean(value)
    for token, rank in _EDUCATION_RANK.items():
        if token in text:
            return rank
    return None


def required_experience_years(value: Any) -> float | None:
    """Return the JD's lowest explicit year threshold, or None when unrestricted."""
    text = _clean(value)
    if not text or _NO_EXPERIENCE_REQUIREMENT.search(text):
        return 0.0
    range_match = _YEAR_RANGE.search(text)
    if range_match:
        return float(range_match.group(1))
    values = [float(match.group(1)) for match in _YEAR_NUMBER.finditer(text)]
    return min(values) if values else None


def candidate_experience_years(value: Any) -> float | None:
    """Return the candidate's explicit experience duration without date inference."""
    text = _clean(value)
    match = _YEAR_NUMBER.search(text)
    return float(match.group(1)) if match else None


def _preference_value(preferences: JobPreferences | dict[str, Any] | None, field: str) -> str:
    if preferences is None:
        return ""
    if isinstance(preferences, dict):
        return str(preferences.get(field, "") or "").strip()
    return str(getattr(preferences, field, "") or "").strip()


def matches_job_preferences(
    record: JobRecord,
    preferences: JobPreferences | dict[str, Any] | None,
) -> bool:
    """Return whether a recalled JD meets every parseable resume preference."""
    city = _clean(_preference_value(preferences, "expected_work_city"))
    if city and _clean(record.city) != city:
        return False

    minimum_salary = salary_to_monthly_yuan(
        _preference_value(preferences, "minimum_acceptable_salary")
    )
    if minimum_salary is not None:
        job_min_salary = salary_to_monthly_yuan(record.min_salary)
        if job_min_salary is None or job_min_salary < minimum_salary:
            return False

    candidate_education = education_rank(_preference_value(preferences, "education"))
    if candidate_education is not None:
        job_education = education_rank(record.education_requirement)
        if job_education is not None and candidate_education < job_education:
            return False

    candidate_experience = candidate_experience_years(
        _preference_value(preferences, "experience_duration")
    )
    if candidate_experience is not None:
        job_experience = required_experience_years(record.experience_requirement)
        if job_experience is not None and candidate_experience < job_experience:
            return False

    return True


__all__ = [
    "candidate_experience_years",
    "education_rank",
    "matches_job_preferences",
    "required_experience_years",
    "salary_to_monthly_yuan",
]
