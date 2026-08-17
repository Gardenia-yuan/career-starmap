"""Validated request contracts for the unified platform API.

The core services intentionally continue to consume mappings.  These Pydantic
models therefore implement ``Mapping`` and expose their validated values as
plain dictionaries, allowing the HTTP boundary to become stricter without
changing matching, recommendation, or graph algorithms.
"""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Annotated, Any, Literal

from pydantic import (
    AliasChoices,
    BaseModel,
    ConfigDict,
    Field,
    FiniteFloat,
    StringConstraints,
    model_validator,
)

ShortText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=300),
]
SkillName = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
]
EvidenceId = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=300),
]
EvidenceSnippet = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=2_000),
]
ClaimText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=2_000),
]
DocumentText = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=200_000),
]
UnitInterval = Annotated[FiniteFloat, Field(ge=0.0, le=1.0)]
NonNegativeNumber = Annotated[FiniteFloat, Field(ge=0.0)]
ExperienceYears = Annotated[FiniteFloat, Field(ge=0.0, le=80.0)]
Year = Annotated[int, Field(ge=1900, le=2100)]
SkillLevel = Literal["unknown", "basic", "familiar", "proficient", "expert"]
SkillStatus = Literal[
    "已验证",
    "待审核",
    "已批准",
    "verified",
    "pending",
    "approved",
    "supported",
    "rejected",
    "已驳回",
]

RESUME_UPLOAD_CONTENT_TYPES: dict[str, frozenset[str]] = {
    ".pdf": frozenset(
        {
            "application/pdf",
            "application/x-pdf",
            "application/octet-stream",
            "binary/octet-stream",
        }
    ),
    ".docx": frozenset(
        {
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            "application/octet-stream",
            "binary/octet-stream",
        }
    ),
    ".txt": frozenset({"text/plain", "application/octet-stream"}),
    ".md": frozenset(
        {"text/markdown", "text/plain", "application/octet-stream"}
    ),
    ".json": frozenset(
        {"application/json", "text/json", "application/octet-stream"}
    ),
}


class ResumeUploadMetadata(BaseModel):
    """Small request-boundary allowlist for resume multipart metadata."""

    filename: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=255),
    ]
    content_type: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=200),
    ]

    @model_validator(mode="after")
    def validate_extension_and_content_type(self) -> ResumeUploadMetadata:
        if "\x00" in self.filename:
            raise ValueError("简历文件名无效")
        suffix = Path(self.filename).suffix.lower()
        allowed_types = RESUME_UPLOAD_CONTENT_TYPES.get(suffix)
        if allowed_types is None:
            raise ValueError("仅支持PDF、DOCX、TXT、Markdown和JSON简历")
        # Extension remains authoritative for backward compatibility. The
        # allowlist documents known media types without rejecting legacy or
        # browser-supplied alternatives before the existing parser sees them.
        return self


class PayloadModel(BaseModel, Mapping[str, Any]):
    """A validated model that remains compatible with mapping-based services."""

    model_config = ConfigDict(
        extra="allow",
        populate_by_name=True,
        str_strip_whitespace=True,
    )

    def to_payload(self) -> dict[str, Any]:
        return self.model_dump(mode="python", exclude_none=True)

    def __getitem__(self, key: str) -> Any:
        return self.to_payload()[key]

    def __iter__(self) -> Iterator[str]:
        return iter(self.to_payload())

    def __len__(self) -> int:
        return len(self.to_payload())


class ResumeSkillInput(PayloadModel):
    name: SkillName = Field(validation_alias=AliasChoices("name", "skill"))
    skill_id: ShortText | None = None
    category: ShortText | None = None
    layer: ShortText | None = None
    level: SkillLevel = "unknown"
    confidence: UnitInterval = 1.0
    evidence: EvidenceSnippet | None = None


class ResumeProfileInput(PayloadModel):
    skills: list[ResumeSkillInput | SkillName] = Field(
        default_factory=list,
        max_length=500,
    )
    education_level: ShortText | None = None
    experience_years: ExperienceYears | None = None
    parse_confidence: UnitInterval = 0.7


class TargetSkillInput(PayloadModel):
    skill: SkillName = Field(validation_alias=AliasChoices("skill", "name"))
    minimum_level: SkillLevel = Field(
        default="unknown",
        validation_alias=AliasChoices("minimum_level", "level"),
    )
    confidence: UnitInterval = 1.0
    status: SkillStatus = "待审核"
    evidence_ids: list[EvidenceId] = Field(default_factory=list, max_length=100)
    snippets: list[EvidenceSnippet] = Field(default_factory=list, max_length=100)


TargetSkillValue = TargetSkillInput | SkillName


def _skill_value_name(value: TargetSkillValue) -> str:
    return value if isinstance(value, str) else value.skill


class TargetRoleInput(PayloadModel):
    role_name: ShortText = Field(validation_alias=AliasChoices("role_name", "job_name"))
    required_skills: list[TargetSkillValue] = Field(min_length=1, max_length=200)
    bonus_skills: list[TargetSkillValue] = Field(default_factory=list, max_length=200)
    minimum_education: ShortText | None = None
    minimum_experience_years: ExperienceYears | None = None

    @model_validator(mode="after")
    def reject_duplicate_skills(self) -> TargetRoleInput:
        seen: dict[str, str] = {}
        for group_name, skills in (
            ("required_skills", self.required_skills),
            ("bonus_skills", self.bonus_skills),
        ):
            for skill in skills:
                name = _skill_value_name(skill)
                normalized = " ".join(name.casefold().split())
                previous = seen.get(normalized)
                if previous is not None:
                    raise ValueError(
                        f"duplicate skill {name!r} appears in {previous} and {group_name}"
                    )
                seen[normalized] = group_name
        return self


class DiagnoseRequest(PayloadModel):
    resume_profile: ResumeProfileInput
    target_role: TargetRoleInput


class LevelGapInput(PayloadModel):
    skill: SkillName
    current: SkillLevel = "unknown"
    required: SkillLevel


class MatchResultInput(PayloadModel):
    role_name: ShortText = "目标岗位"
    score: Annotated[FiniteFloat, Field(ge=0.0, le=100.0)] = 0.0
    missing_required_skills: list[SkillName] = Field(
        default_factory=list,
        max_length=200,
    )
    level_gaps: list[LevelGapInput] = Field(default_factory=list, max_length=200)
    target_evidence_ids: list[EvidenceId] = Field(
        default_factory=list, max_length=1_000
    )


class LearningPathRequest(PayloadModel):
    match_result: MatchResultInput
    known_skills: list[SkillName] = Field(default_factory=list, max_length=500)


class EvidenceClaimInput(PayloadModel):
    text: ClaimText = Field(
        validation_alias=AliasChoices("text", "name", "responsibility", "scenario")
    )
    status: SkillStatus = "待审核"
    evidence_ids: list[EvidenceId] = Field(default_factory=list, max_length=100)
    confidence: UnitInterval | None = None


EvidenceClaimValue = EvidenceClaimInput | ShortText


class JobDefinitionInput(PayloadModel):
    role_name: ShortText = Field(validation_alias=AliasChoices("role_name", "job_name"))
    core_responsibilities: list[EvidenceClaimValue] = Field(
        default_factory=list,
        max_length=500,
    )
    required_skills: list[TargetSkillValue] = Field(
        default_factory=list, max_length=500
    )
    bonus_skills: list[TargetSkillValue] = Field(default_factory=list, max_length=500)
    typical_scenarios: list[EvidenceClaimValue] = Field(
        default_factory=list,
        max_length=500,
    )
    evidence_summary: dict[str, Any] = Field(default_factory=dict)
    generation_mode: ShortText | None = None
    validation_policy: (
        Annotated[
            str,
            StringConstraints(strip_whitespace=True, min_length=1, max_length=2_000),
        ]
        | None
    ) = None


class GraphPreviewRequest(PayloadModel):
    job_definition: JobDefinitionInput


class NormalizedSkillInput(PayloadModel):
    standard_name: SkillName = Field(
        validation_alias=AliasChoices("standard_name", "name")
    )
    skill_id: ShortText | None = None
    confidence: UnitInterval = 0.0
    evidence: EvidenceSnippet | None = None
    source_type: ShortText | None = None
    # Cross-year JD data contains Chinese labels and legacy values such as
    # ``skilled``/``aware``; it is not the five-level resume proficiency enum.
    skill_level: ShortText | None = None
    category: ShortText | None = None
    parent_skill: ShortText | None = Field(
        default=None,
        validation_alias=AliasChoices("parent_skill", "layer"),
    )
    is_pending: bool = False


NormalizedSkillValue = NormalizedSkillInput | SkillName


class NormalizedJDInput(PayloadModel):
    year: Year
    raw_job_title: ShortText
    cleaned_description: DocumentText
    standard_job_name: ShortText | None = None
    jd_id: ShortText | None = None
    normalized_jd_id: ShortText | None = None
    standard_job_id: ShortText | None = None
    skills: list[NormalizedSkillValue] = Field(default_factory=list, max_length=500)
    normalized_skills: list[NormalizedSkillValue] = Field(
        default_factory=list,
        max_length=500,
    )
    unique_skill_names: list[SkillName] = Field(default_factory=list, max_length=500)
    dictionary_version: ShortText = "production"
    extraction_confidence: UnitInterval | None = None
    normalized_experience: ShortText | NonNegativeNumber | None = None
    normalized_education: ShortText | None = None
    salary_min: NonNegativeNumber | None = None
    salary_max: NonNegativeNumber | None = None
    recruitment_count: Annotated[int, Field(ge=0)] | None = None
    source_row: Annotated[int, Field(ge=0)] | None = None
    lineage: dict[str, Any] | None = None


class NormalizedJDGraphPreviewRequest(PayloadModel):
    records: list[NormalizedJDInput] = Field(min_length=1, max_length=500)


# Plural alias is convenient for route implementations and backwards harmless.
NormalizedJDsGraphPreviewRequest = NormalizedJDGraphPreviewRequest


class AbilityChangeInput(PayloadModel):
    standard_job_name: ShortText
    item_name: SkillName
    item_type: Literal["技能", "职责"]
    change_type: Literal["新增候选", "增强", "弱化", "删除候选", "持续核心"]
    standard_job_id: ShortText | None = None
    item_id: ShortText | None = None
    change_id: ShortText | None = None
    category: ShortText | None = None
    parent_skill: ShortText | None = None
    target_year: Year | None = None
    baseline_years: list[Year] = Field(default_factory=list, max_length=20)
    baseline_frequency: UnitInterval | None = None
    current_frequency: UnitInterval | None = None
    change_strength: UnitInterval | None = None
    confidence: UnitInterval | None = None
    partial_year: bool = False
    review_status: ShortText = "待人工审核"
    representative_jd_ids: list[EvidenceId] = Field(
        default_factory=list, max_length=500
    )


class AbilityChangesGraphPreviewRequest(PayloadModel):
    changes: list[AbilityChangeInput] = Field(min_length=1, max_length=500)
