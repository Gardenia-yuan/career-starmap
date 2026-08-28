"""Deterministic ATS scoring for resume-to-JD matching.

The score is intentionally independent from the LLM so it remains available
when the model endpoint is unavailable:

    ATS = 0.45 * keyword_match
        + 0.35 * skills_coverage
        + 0.20 * structure_completeness
"""

from __future__ import annotations

import re
from typing import Any

from app.models import ResumeData
from rag.config import SKILL_PATTERNS
from rag.models import JobRecord

KEYWORD_WEIGHT = 0.45
SKILL_COVERAGE_WEIGHT = 0.35
STRUCTURE_WEIGHT = 0.20


def get_resume_text(resume: ResumeData) -> str:
    """Flatten structured resume fields into text for retrieval and scoring."""
    parts = [*resume.technical_skills, *resume.technical_skill_levels, resume.raw_text, resume.summary, *resume.certifications]
    for experience in resume.work_experience:
        parts.extend((experience.company, experience.role, experience.years, *experience.description))
    for education in resume.education: 
        parts.extend((education.institution, education.degree, education.field, education.years))
    for project in resume.projects:
        parts.extend((project.name, project.description, *project.technologies))
    return " ".join(part.strip() for part in parts if part and part.strip())


def _contains_keyword(text: str, keyword: str) -> bool:
    """Match English tokens by boundary while keeping Chinese terms usable."""
    escaped = re.escape(keyword.lower())
    if re.fullmatch(r"[a-z0-9+#. -]+", keyword.lower()):
        return bool(re.search(rf"(?<![a-z0-9_]){escaped}(?![a-z0-9_])", text.lower()))
    return keyword.lower() in text.lower()


def _extract_catalog_skills(text: str) -> list[str]:
    """Return canonical skill names represented by the configured skill catalog."""
    return [
        skill
        for skill, keywords in SKILL_PATTERNS.items()
        # MySQL/PostgreSQL are specific database skills. Counting them again
        # as generic SQL would distort the Jaccard coverage denominator.
        if any(
            _contains_keyword(text, keyword)
            for keyword in (("sql",) if skill == "SQL" else keywords)
        )
    ]


def extract_jd_skills(jd_record: JobRecord) -> list[str]:
    """Extract canonical JD skills using the project's shared skill catalog."""
    return _extract_catalog_skills(jd_record.text)


def extract_resume_skills(resume: ResumeData) -> list[str]:
    """Extract canonical resume skills from all structured resume fields."""
    return _extract_catalog_skills(get_resume_text(resume))


def compute_keyword_match(resume: ResumeData, jd_skills: list[str]) -> float:
    """Percentage of JD catalogued skills that occur in the resume."""
    if not jd_skills:
        return 0.0
    resume_skills = {skill.casefold() for skill in extract_resume_skills(resume)}
    return round(100.0 * sum(skill.casefold() in resume_skills for skill in jd_skills) / len(jd_skills), 1)


def compute_skills_coverage(resume: ResumeData, jd_skills: list[str]) -> float:
    """Jaccard similarity between canonical resume and JD skill sets."""
    resume_set = {skill.casefold() for skill in extract_resume_skills(resume)}
    jd_set = {skill.casefold() for skill in jd_skills}
    if not resume_set and not jd_set:
        return 100.0
    if not jd_set:
        return 0.0
    return round(100.0 * len(resume_set & jd_set) / len(resume_set | jd_set), 1)


def compute_structure_completeness(resume: ResumeData) -> float:
    """Score presence of summary, experience, education, and skills equally."""
    sections = (
        bool(resume.summary.strip()),
        bool(resume.work_experience),
        bool(resume.education),
        bool(resume.technical_skills),
    )
    return round(25.0 * sum(sections), 1)


def compute_ats_score(resume: ResumeData, jd_record: JobRecord) -> dict[str, Any]:
    """Calculate ATS score and explain skill overlap for a single JD."""
    jd_skills = extract_jd_skills(jd_record)
    resume_skills = {skill.casefold() for skill in extract_resume_skills(resume)}
    keyword_match = compute_keyword_match(resume, jd_skills)
    skills_coverage = compute_skills_coverage(resume, jd_skills)
    structure_completeness = compute_structure_completeness(resume)
    overall = (
        KEYWORD_WEIGHT * keyword_match
        + SKILL_COVERAGE_WEIGHT * skills_coverage
        + STRUCTURE_WEIGHT * structure_completeness
    )
    skill_overlap = [skill for skill in jd_skills if skill.casefold() in resume_skills]
    missing_skills = [skill for skill in jd_skills if skill.casefold() not in resume_skills]
    return {
        "overall": round(overall, 1),
        "sub_scores": {
            "keyword_match": keyword_match,
            "skills_coverage": skills_coverage,
            "structure_completeness": structure_completeness,
        },
        "skill_overlap": skill_overlap,
        "missing_skills": missing_skills,
        "jd_skills": jd_skills,
    }


__all__ = [
    "compute_ats_score",
    "compute_keyword_match",
    "compute_skills_coverage",
    "compute_structure_completeness",
    "extract_jd_skills",
    "extract_resume_skills",
    "get_resume_text",
]
