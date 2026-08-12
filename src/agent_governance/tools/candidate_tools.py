"""Read-only candidate facts exposed to novelty and falsifier agents."""

from __future__ import annotations

from collections import Counter
from typing import Any, Sequence

from pydantic import Field

from ..schemas import EvidenceRecord, EvidenceScope, GovernanceBundle, StrictModel


class SubjectInput(StrictModel):
    subject_id: str = Field(min_length=1)


def _assert_subject(bundle: GovernanceBundle, scope: EvidenceScope, request: SubjectInput) -> None:
    if request.subject_id != bundle.subject_id or request.subject_id != scope.subject_id:
        raise PermissionError("请求subject不在当前治理上下文中")


def get_candidate_profile(
    bundle: GovernanceBundle, scope: EvidenceScope, request: SubjectInput
) -> dict[str, Any]:
    _assert_subject(bundle, scope, request)
    source = bundle.source_candidate
    return {
        "subject_id": bundle.subject_id,
        "task_type": bundle.task_type.value,
        "current_rule_classification": bundle.current_rule_classification,
        "tentative_name": source.get("tentative_name") or source.get("standard_job_name"),
        "required_skills": source.get("required_skills") or [],
        "bonus_skills": source.get("bonus_skills") or [],
        "core_responsibilities": source.get("core_responsibilities") or [],
        "typical_scenarios": source.get("typical_scenarios") or [],
        "risk_flags": bundle.risk_flags,
        "formal_publication_allowed": False,
    }


def get_skill_structure(
    bundle: GovernanceBundle, scope: EvidenceScope, request: SubjectInput
) -> dict[str, Any]:
    _assert_subject(bundle, scope, request)
    source = bundle.source_candidate
    return {
        "required_skills": list(source.get("required_skills") or []),
        "bonus_skills": list(source.get("bonus_skills") or []),
        "anchored_existing_job": source.get("anchored_existing_job") or "",
        "anchored_skill_overlap": list(source.get("anchored_skill_overlap") or []),
    }


def get_cross_company_support(
    bundle: GovernanceBundle, scope: EvidenceScope, request: SubjectInput
) -> dict[str, Any]:
    _assert_subject(bundle, scope, request)
    return bundle.source_support.model_dump(mode="json")


def get_time_distribution(
    bundle: GovernanceBundle,
    scope: EvidenceScope,
    request: SubjectInput,
    catalog: Sequence[EvidenceRecord],
) -> dict[str, Any]:
    _assert_subject(bundle, scope, request)
    years = Counter(row.year for row in catalog if row.year is not None)
    return {
        "time_window": scope.time_window.model_dump(mode="json"),
        "year_counts": dict(sorted(years.items())),
        "partial_year": scope.time_window.partial_year,
    }

