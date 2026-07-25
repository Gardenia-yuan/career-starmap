"""Deterministic, auditable multi-dimensional person-to-job matching."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Iterable, Mapping

from src.resume.parser import ResumeProfile


VERIFIED = {"已验证", "已批准", "verified", "approved", "supported"}
LEVEL_RANK = {"unknown": 0, "basic": 1, "familiar": 2, "proficient": 3, "expert": 4}
EDUCATION_RANK = {None: 0, "高中": 1, "中专": 1, "大专": 2, "专科": 2, "本科": 3, "硕士": 4, "研究生": 4, "博士": 5}
ALIASES = {
    "k8s": "kubernetes",
    "golang": "go",
    "sklearn": "scikit-learn",
    "postgres": "postgresql",
    "nodejs": "node.js",
}


def normalize_education(value: Any) -> str | None:
    """Map common requirement wording such as ``本科及以上`` to one rank."""
    source = str(value or "").strip()
    for level, pattern in (
        ("博士", ("博士", "ph.d", "phd")),
        ("硕士", ("硕士", "研究生", "master")),
        ("本科", ("本科", "学士", "bachelor")),
        ("大专", ("大专", "专科", "associate")),
        ("高中", ("高中",)),
        ("中专", ("中专",)),
    ):
        if any(token in source.casefold() for token in pattern):
            return level
    return source or None


def normalize_skill(value: str) -> str:
    normalized = " ".join(str(value or "").strip().casefold().split())
    return ALIASES.get(normalized, normalized)


@dataclass(frozen=True)
class TargetSkill:
    name: str
    minimum_level: str = "unknown"
    confidence: float = 1.0
    status: str = "待审核"
    evidence_ids: tuple[str, ...] = ()

    @classmethod
    def from_value(cls, value: str | Mapping[str, Any]) -> "TargetSkill":
        if isinstance(value, str):
            return cls(name=value, status="待审核")
        name = str(value.get("skill") or value.get("name") or "").strip()
        level = str(value.get("minimum_level") or value.get("level") or "unknown").lower()
        if level not in LEVEL_RANK:
            level = "unknown"
        return cls(
            name=name,
            minimum_level=level,
            confidence=max(0.0, min(1.0, float(value.get("confidence", 1.0) or 0.0))),
            status=str(value.get("status") or "待审核"),
            evidence_ids=tuple(str(item) for item in value.get("evidence_ids") or []),
        )

    @property
    def is_verified(self) -> bool:
        return self.status.casefold() in {status.casefold() for status in VERIFIED}


@dataclass(frozen=True)
class TargetRole:
    role_name: str
    required_skills: tuple[TargetSkill, ...]
    bonus_skills: tuple[TargetSkill, ...] = ()
    minimum_education: str | None = None
    minimum_experience_years: float | None = None
    pending_skills: tuple[TargetSkill, ...] = ()

    @classmethod
    def from_mapping(cls, value: Mapping[str, Any]) -> "TargetRole":
        role_name = str(value.get("role_name") or value.get("job_name") or "").strip()
        if not role_name:
            raise ValueError("target role_name is required")
        required_all = tuple(
            skill
            for item in value.get("required_skills") or []
            if (skill := TargetSkill.from_value(item)).name
        )
        bonus_all = tuple(
            skill
            for item in value.get("bonus_skills") or []
            if (skill := TargetSkill.from_value(item)).name
        )
        required = tuple(skill for skill in required_all if skill.is_verified)
        bonus = tuple(skill for skill in bonus_all if skill.is_verified)
        pending = tuple(skill for skill in required_all + bonus_all if not skill.is_verified)
        if not required:
            raise ValueError("target must contain at least one verified required skill")
        experience = value.get("minimum_experience_years")
        return cls(
            role_name=role_name,
            required_skills=required,
            bonus_skills=bonus,
            minimum_education=value.get("minimum_education"),
            minimum_experience_years=float(experience) if experience is not None else None,
            pending_skills=pending,
        )


@dataclass(frozen=True)
class MatchResult:
    schema_version: str
    role_name: str
    score: float
    decision: str
    dimension_scores: dict[str, float]
    dimension_weights: dict[str, float]
    matched_required_skills: list[str]
    missing_required_skills: list[str]
    matched_bonus_skills: list[str]
    level_gaps: list[dict[str, Any]]
    education_gap: str | None
    experience_gap: float | None
    excluded_pending_skills: list[str]
    target_evidence_ids: list[str]
    explanation: str
    confidence: float

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _weighted_coverage(
    target: Iterable[TargetSkill],
    resume: Mapping[str, Any],
) -> tuple[float, list[str], list[str]]:
    items = list(target)
    denominator = sum(max(0.1, item.confidence) for item in items)
    matched = [item.name for item in items if normalize_skill(item.name) in resume]
    missing = [item.name for item in items if normalize_skill(item.name) not in resume]
    numerator = sum(
        max(0.1, item.confidence)
        for item in items
        if normalize_skill(item.name) in resume
    )
    return (numerator / denominator if denominator else 1.0), matched, missing


class MatchingService:
    BASE_WEIGHTS = {
        "required_skills": 0.60,
        "bonus_skills": 0.15,
        "skill_level": 0.10,
        "education": 0.075,
        "experience": 0.075,
    }

    def match(
        self,
        profile: ResumeProfile | Mapping[str, Any],
        target: TargetRole | Mapping[str, Any],
    ) -> MatchResult:
        profile_data = profile.to_dict() if isinstance(profile, ResumeProfile) else dict(profile)
        target_role = target if isinstance(target, TargetRole) else TargetRole.from_mapping(target)
        resume_skills: dict[str, Mapping[str, Any]] = {}
        for skill in profile_data.get("skills") or []:
            if isinstance(skill, str):
                skill = {"name": skill, "level": "unknown", "confidence": 1.0}
            name = str(skill.get("name") or skill.get("skill") or "").strip()
            if name:
                resume_skills[normalize_skill(name)] = skill

        required_score, matched_required, missing_required = _weighted_coverage(
            target_role.required_skills, resume_skills
        )
        bonus_score, matched_bonus, _ = _weighted_coverage(
            target_role.bonus_skills, resume_skills
        )
        dimensions: dict[str, float] = {"required_skills": required_score}
        active_weights = {"required_skills": self.BASE_WEIGHTS["required_skills"]}
        if target_role.bonus_skills:
            dimensions["bonus_skills"] = bonus_score
            active_weights["bonus_skills"] = self.BASE_WEIGHTS["bonus_skills"]

        level_targets = [
            skill for skill in target_role.required_skills
            if skill.minimum_level != "unknown" and normalize_skill(skill.name) in resume_skills
        ]
        level_gaps: list[dict[str, Any]] = []
        if level_targets:
            ratios: list[float] = []
            for skill in level_targets:
                actual = str(resume_skills[normalize_skill(skill.name)].get("level") or "unknown")
                required_rank = LEVEL_RANK[skill.minimum_level]
                actual_rank = LEVEL_RANK.get(actual, 0)
                ratios.append(min(1.0, actual_rank / required_rank) if required_rank else 1.0)
                if actual_rank < required_rank:
                    level_gaps.append(
                        {"skill": skill.name, "current": actual, "required": skill.minimum_level}
                    )
            dimensions["skill_level"] = sum(ratios) / len(ratios)
            active_weights["skill_level"] = self.BASE_WEIGHTS["skill_level"]

        education_gap = None
        if target_role.minimum_education:
            actual = normalize_education(profile_data.get("education_level"))
            required = normalize_education(target_role.minimum_education)
            required_rank = EDUCATION_RANK.get(required, 0)
            actual_rank = EDUCATION_RANK.get(actual, 0)
            dimensions["education"] = 1.0 if actual_rank >= required_rank else (
                actual_rank / required_rank if required_rank else 1.0
            )
            active_weights["education"] = self.BASE_WEIGHTS["education"]
            if actual_rank < required_rank:
                education_gap = f"目标要求{target_role.minimum_education}，当前识别为{actual or '未知'}"

        experience_gap = None
        if target_role.minimum_experience_years is not None:
            actual_years = profile_data.get("experience_years")
            actual_number = float(actual_years) if actual_years is not None else 0.0
            required_years = target_role.minimum_experience_years
            dimensions["experience"] = min(1.0, actual_number / required_years) if required_years else 1.0
            active_weights["experience"] = self.BASE_WEIGHTS["experience"]
            if actual_number < required_years:
                experience_gap = round(required_years - actual_number, 2)

        weight_total = sum(active_weights.values())
        normalized_weights = {
            name: weight / weight_total for name, weight in active_weights.items()
        }
        score = 100 * sum(dimensions[name] * normalized_weights[name] for name in dimensions)
        if score >= 80 and not missing_required:
            decision = "高度匹配"
        elif score >= 65:
            decision = "接近岗位要求"
        else:
            decision = "存在明显能力差距"
        evidence_ids = sorted(
            {
                evidence_id
                for skill in target_role.required_skills + target_role.bonus_skills
                for evidence_id in skill.evidence_ids
            }
        )
        target_confidence = sum(skill.confidence for skill in target_role.required_skills) / len(
            target_role.required_skills
        )
        parse_confidence = float(profile_data.get("parse_confidence", 0.7) or 0.0)
        confidence = min(target_confidence, parse_confidence)
        explanation = (
            f"必备技能命中{len(matched_required)}/{len(target_role.required_skills)}，"
            f"缺失{len(missing_required)}项；评分仅使用已验证岗位能力，"
            f"另有{len(target_role.pending_skills)}项待审核能力未计分。"
        )
        return MatchResult(
            schema_version="1.0",
            role_name=target_role.role_name,
            score=round(score, 2),
            decision=decision,
            dimension_scores={name: round(value * 100, 2) for name, value in dimensions.items()},
            dimension_weights={name: round(value, 4) for name, value in normalized_weights.items()},
            matched_required_skills=matched_required,
            missing_required_skills=missing_required,
            matched_bonus_skills=matched_bonus,
            level_gaps=level_gaps,
            education_gap=education_gap,
            experience_gap=experience_gap,
            excluded_pending_skills=[skill.name for skill in target_role.pending_skills],
            target_evidence_ids=evidence_ids,
            explanation=explanation,
            confidence=round(confidence, 4),
        )
