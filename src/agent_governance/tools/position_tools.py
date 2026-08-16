"""Deterministic read-only access to the frozen position boundary dictionary."""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Mapping

from pydantic import Field

from ..schemas import GovernanceBundle, StrictModel


class PositionIdInput(StrictModel):
    position_id: str = Field(min_length=1)


class PositionSearchInput(StrictModel):
    subject_id: str = Field(min_length=1)
    title_terms: list[str] = Field(default_factory=list, max_length=10)
    skill_terms: list[str] = Field(default_factory=list, max_length=20)
    responsibility_terms: list[str] = Field(default_factory=list, max_length=20)
    top_k: int = Field(default=3, ge=1, le=5)


class ComparePositionInput(StrictModel):
    subject_id: str = Field(min_length=1)
    position_id: str = Field(min_length=1)


class PositionSummary(StrictModel):
    position_id: str
    position_name: str
    position_family: str
    score: float = Field(ge=0, le=1)
    definition: str
    core_responsibility_profile: str
    core_skill_profile: str


def _text(value: Any) -> str:
    return str(value or "").strip()


def _normalized(value: Any) -> str:
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", _text(value).casefold())


def _bigrams(values: Iterable[Any]) -> set[str]:
    text = "".join(_normalized(value) for value in values)
    if len(text) < 2:
        return {text} if text else set()
    return {text[index:index + 2] for index in range(len(text) - 1)}


def _similarity(left: set[str], right: set[str]) -> float:
    union = left | right
    return len(left & right) / len(union) if union else 0.0


@dataclass(frozen=True)
class PositionRepository:
    rows_by_id: dict[str, dict[str, Any]]
    alias_to_id: dict[str, str]
    dictionary_hash: str

    @classmethod
    def from_path(cls, path: Path) -> "PositionRepository":
        raw = path.read_bytes()
        value = json.loads(raw.decode("utf-8"))
        rows = [dict(row) for row in value.get("standards") or [] if isinstance(row, Mapping)]
        rows_by_id = {
            _text(row.get("standard_position_id")): row
            for row in rows if _text(row.get("standard_position_id"))
        }
        aliases: dict[str, str] = {}
        for position_id, row in rows_by_id.items():
            for name in [row.get("standard_position_name"), *(row.get("aliases") or [])]:
                key = _normalized(name)
                if key:
                    aliases.setdefault(key, position_id)
        return cls(rows_by_id, aliases, hashlib.sha256(raw).hexdigest())

    def get(self, position_id: str) -> dict[str, Any] | None:
        row = self.rows_by_id.get(position_id)
        return dict(row) if row else None


def _row_terms(row: Mapping[str, Any]) -> list[Any]:
    return [
        row.get("standard_position_name"),
        *(row.get("aliases") or []),
        row.get("definition"),
        row.get("core_definition"),
        row.get("core_responsibility_profile"),
        row.get("core_skill_profile"),
        row.get("positive_signals"),
        row.get("negative_signals"),
    ]


def search_existing_positions(
    repository: PositionRepository, request: PositionSearchInput
) -> list[PositionSummary]:
    query_terms = [*request.title_terms, *request.skill_terms, *request.responsibility_terms]
    query = _bigrams(query_terms)
    exact_ids = {
        repository.alias_to_id[key]
        for value in request.title_terms
        if (key := _normalized(value)) in repository.alias_to_id
    }
    ranked = []
    for position_id, row in repository.rows_by_id.items():
        score = _similarity(query, _bigrams(_row_terms(row)))
        if position_id in exact_ids:
            score = 1.0
        ranked.append((score, position_id, row))
    ranked.sort(key=lambda item: (-item[0], _text(item[2].get("standard_position_name"))))
    return [PositionSummary(
        position_id=position_id,
        position_name=_text(row.get("standard_position_name")),
        position_family=_text(row.get("position_family_name")),
        score=round(score, 6),
        definition=_text(row.get("definition") or row.get("core_definition")),
        core_responsibility_profile=_text(row.get("core_responsibility_profile")),
        core_skill_profile=_text(row.get("core_skill_profile")),
    ) for score, position_id, row in ranked[:request.top_k]]


def get_position_definition(
    repository: PositionRepository, request: PositionIdInput
) -> dict[str, Any] | None:
    row = repository.get(request.position_id)
    if row is None:
        return None
    return {
        "position_id": request.position_id,
        "position_name": row.get("standard_position_name"),
        "definition": row.get("definition"),
        "core_definition": row.get("core_definition"),
        "review_status": row.get("review_status"),
        "dictionary_hash": repository.dictionary_hash,
    }


def get_position_aliases(
    repository: PositionRepository, request: PositionIdInput
) -> dict[str, Any] | None:
    row = repository.get(request.position_id)
    if row is None:
        return None
    return {
        "position_id": request.position_id,
        "position_name": row.get("standard_position_name"),
        "aliases": list(row.get("aliases") or []),
    }


def get_position_boundary(
    repository: PositionRepository, request: PositionIdInput
) -> dict[str, Any] | None:
    row = repository.get(request.position_id)
    if row is None:
        return None
    return {
        "position_id": request.position_id,
        "positive_signals": row.get("positive_signals"),
        "negative_signals": row.get("negative_signals"),
        "easily_confused_with": row.get("easily_confused_with"),
        "fallback_or_specialized": row.get("fallback_or_specialized"),
        "boundary_audit_note": row.get("boundary_audit_note"),
    }


def get_position_skill_profile(
    repository: PositionRepository, request: PositionIdInput
) -> dict[str, Any] | None:
    row = repository.get(request.position_id)
    if row is None:
        return None
    return {
        "position_id": request.position_id,
        "core_skill_profile": row.get("core_skill_profile"),
        "core_responsibility_profile": row.get("core_responsibility_profile"),
    }


def compare_candidate_position(
    repository: PositionRepository,
    bundle: GovernanceBundle,
    request: ComparePositionInput,
) -> dict[str, Any] | None:
    if request.subject_id != bundle.subject_id:
        raise PermissionError("请求subject不属于当前GovernanceBundle")
    row = repository.get(request.position_id)
    if row is None:
        return None
    source = bundle.source_candidate
    candidate_terms = [
        source.get("tentative_name"),
        *(source.get("aliases") or []),
        *(source.get("required_skills") or []),
        *(source.get("core_responsibilities") or []),
    ]
    score = _similarity(_bigrams(candidate_terms), _bigrams(_row_terms(row)))
    return {
        "subject_id": bundle.subject_id,
        "position_id": request.position_id,
        "position_name": row.get("standard_position_name"),
        "deterministic_text_similarity": round(score, 6),
        "boundary": get_position_boundary(repository, PositionIdInput(position_id=request.position_id)),
        "algorithm_baseline": next(
            (
                item for item in bundle.baseline_candidates
                if _text(item.get("job_id")) == request.position_id
                or _text(item.get("job_name")) == _text(row.get("standard_position_name"))
            ),
            None,
        ),
    }

