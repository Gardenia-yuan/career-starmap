"""Pydantic models for the business layer."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class LevelCurrent(str, Enum):
    unlearned = "unlearned"
    beginner = "beginner"
    intermediate = "intermediate"
    advanced = "advanced"


# ── Resume ──

class WorkExperience(BaseModel):
    company: str = ""
    role: str = ""
    years: str = ""
    description: list[str] = Field(default_factory=list)


class Education(BaseModel):
    institution: str = ""
    degree: str = ""
    field: str = ""
    years: str = ""


class Project(BaseModel):
    name: str = ""
    description: str = ""
    technologies: list[str] = Field(default_factory=list)


class JobPreferences(BaseModel):
    """Resume-supported job-selection constraints; unknown values stay empty."""

    expected_work_city: str = ""
    minimum_acceptable_salary: str = ""
    education: str = ""
    experience_duration: str = ""


class ResumeData(BaseModel):
    summary: str = ""
    technical_skills: list[str] = Field(default_factory=list)
    technical_skill_levels: dict[str, LevelCurrent] = Field(default_factory=dict)
    work_experience: list[WorkExperience] = Field(default_factory=list)
    education: list[Education] = Field(default_factory=list)
    projects: list[Project] = Field(default_factory=list)
    certifications: list[str] = Field(default_factory=list)
    job_preferences: JobPreferences = Field(default_factory=JobPreferences)
    raw_text: str = ""


# ── Skill Gap ──

class LevelRequired(str, Enum):
    beginner = "beginner"
    intermediate = "intermediate"
    advanced = "advanced"


class Confidence(str, Enum):
    low = "low"
    medium = "medium"
    high = "high"


class SkillRequirement(BaseModel):
    name: str = Field(..., description="Skill name")
    required_level: LevelRequired


class SkillRequirements(BaseModel):
    skill_requirements: list[SkillRequirement]


class SkillGap(BaseModel):
    name: str
    is_gap: bool
    required_level: LevelRequired
    current_level: LevelCurrent
    reason: str = Field(..., description="Rationale for current level inference")
    level_confidence: Confidence


class SkillGaps(BaseModel):
    skill_gaps: list[SkillGap]


# ── Learning Path ──

class LearningResource(BaseModel):
    title: str
    url: str = ""
    resource_type: str = "article"
    provider: str = ""
    difficulty: str = ""
    estimated_hours: int = 0
    description: str = ""


class SkillFeatures(BaseModel):
    """Structured characteristics of one skill from the evidence catalog."""

    brief: str = ""
    value_proposition: str = ""
    use_cases: list[str] = Field(default_factory=list)
    core_topics: list[str] = Field(default_factory=list)


class TopicItem(BaseModel):
    name: str
    description: str = ""
    estimated_minutes: int = 0
    resources: list[LearningResource] = Field(default_factory=list)
    features: SkillFeatures | None = None


class LearnerProfile(BaseModel):
    """Fact-grounded learner profile built from resume and gap-analysis data."""

    target_role: str
    current_skills: list[str] = Field(default_factory=list)
    missing_skills: list[str] = Field(default_factory=list)
    skill_levels: dict[str, str] = Field(default_factory=dict)
    existing_strengths: list[str] = Field(default_factory=list)
    prerequisite_skills_to_learn: list[str] = Field(default_factory=list)
    resume_summary: str = ""
    profile_summary: str = ""
    learning_strategy: str = ""


class LearningSession(BaseModel):
    session_id: int
    title: str
    objectives: list[str] = Field(default_factory=list)
    topics: list[TopicItem] = Field(default_factory=list)
    estimated_hours: int = 0
    skills: list[str] = Field(default_factory=list)


class LearningPath(BaseModel):
    goal_role: str
    total_sessions: int
    total_estimated_hours: int = 0
    sessions: list[LearningSession] = Field(default_factory=list)
    overview: str = ""


class LearningPathNarrativeSession(BaseModel):
    """LLM-provided prose for one existing session; it cannot add skills or resources."""

    session_id: int
    title: str = ""
    objectives: list[str] = Field(default_factory=list)
    topic_descriptions: dict[str, str] = Field(default_factory=dict)


class LearningPathNarrative(BaseModel):
    """Non-factual enrichment that is merged into a rule-built profile and path."""

    profile_summary: str = ""
    learning_strategy: str = ""
    path_overview: str = ""
    sessions: list[LearningPathNarrativeSession] = Field(default_factory=list)


class LearningPlanResult(BaseModel):
    """Phase 5 service output before it is wrapped by a future API response."""

    learner_profile: LearnerProfile
    learning_path: LearningPath


# ── Match Result ──

class MatchScore(BaseModel):
    hybrid_score: float = 0.0
    llm_score: float = 0.0
    ats_score: float = 0.0
    overall: float = 0.0


class JDMatchResult(BaseModel):
    evidence_id: str
    title: str
    company: str = ""
    city: str = ""
    match_score: MatchScore
    skill_overlap: list[str] = Field(default_factory=list)
    missing_skills: list[str] = Field(default_factory=list)


class MatchResponse(BaseModel):
    resume: ResumeData
    matches: list[JDMatchResult]
    total_jds_considered: int = 0


# ── API Wrappers ──

class GapAnalysisResponse(BaseModel):
    resume: ResumeData
    target_role: str
    skill_requirements: SkillRequirements
    skill_gaps: SkillGaps
    overall_match_rate: float = 0.0


class LearningPathResponse(BaseModel):
    gap_analysis: GapAnalysisResponse
    learner_profile: LearnerProfile
    learning_path: LearningPath
    generated_at: str = Field(default_factory=lambda: datetime.now().isoformat())
