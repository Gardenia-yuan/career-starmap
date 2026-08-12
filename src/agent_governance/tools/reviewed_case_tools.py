"""Read-only search over explicitly approved development ReviewedCase memory."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping, Sequence

from pydantic import Field

from ..evolution.schemas import ReviewedCase
from ..schemas import DatasetRole, StrictModel


class ReviewedCaseSearchInput(StrictModel):
    subject_id: str = Field(min_length=1)
    top_k: int = Field(default=3, ge=1, le=3)


def _text_features(snapshot: Mapping[str, Any]) -> set[str]:
    values: list[str] = []
    for field in ("tentative_name", "required_skills", "core_responsibilities"):
        value = snapshot.get(field)
        if isinstance(value, str):
            values.append(value)
        elif isinstance(value, list):
            values.extend(str(item) for item in value)
    normalized = re.sub(r"\s+", "", "|".join(values).lower())
    characters = [char for char in normalized if char not in "|,，;；、"]
    bigrams = {
        "".join(characters[index:index + 2])
        for index in range(len(characters) - 1)
    }
    words = set(re.findall(r"[a-z0-9_+#.-]+", normalized))
    return bigrams | words


def _jaccard(left: set[str], right: set[str]) -> float:
    if not left or not right:
        return 0.0
    return len(left & right) / len(left | right)


@dataclass(frozen=True)
class ReviewedCaseRepository:
    cases: tuple[ReviewedCase, ...]

    @classmethod
    def from_cases(cls, cases: Sequence[ReviewedCase]) -> "ReviewedCaseRepository":
        rows = tuple(cases)
        if any(row.dataset_role is not DatasetRole.DEVELOPMENT for row in rows):
            raise ValueError("REVIEWED_CASE_DATASET_ROLE_NOT_DEVELOPMENT")
        if any(not row.approved_for_memory or row.source_is_synthetic for row in rows):
            raise ValueError("REVIEWED_CASE_NOT_APPROVED_OR_SYNTHETIC")
        case_ids = [row.case_id for row in rows]
        if len(set(case_ids)) != len(case_ids):
            raise ValueError("DUPLICATE_REVIEWED_CASE_ID")
        return cls(rows)

    def search(self, snapshot: Mapping[str, Any], top_k: int) -> list[dict[str, object]]:
        query_features = _text_features(snapshot)
        ranked = sorted(
            (
                (_jaccard(query_features, _text_features(row.candidate_snapshot)), row)
                for row in self.cases
            ),
            key=lambda item: (-item[0], item[1].case_id),
        )
        return [
            {
                "case_id": row.case_id,
                "agent_decision": row.agent_decision.value,
                "human_decision": row.human_decision.value,
                "target_position_id": row.target_position_id,
                "target_position_name": row.target_position_name,
                "error_type": row.error_type.value,
                "major_error": row.major_error,
                "similarity": round(score, 6),
            }
            for score, row in ranked[:top_k]
            if score > 0
        ]


def search_similar_reviewed_cases(
    request: ReviewedCaseSearchInput,
    repository: ReviewedCaseRepository | None = None,
    candidate_snapshot: Mapping[str, Any] | None = None,
) -> dict[str, object]:
    if repository is None:
        return {
            "status": "TOOL_UNAVAILABLE",
            "subject_id": request.subject_id,
            "reason": "Approved development ReviewedCase repository is unavailable",
            "cases": [],
        }
    return {
        "status": "OK",
        "subject_id": request.subject_id,
        "cases": repository.search(candidate_snapshot or {}, request.top_k),
    }
