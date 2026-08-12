"""Source metadata and independent-support inspection tools."""

from __future__ import annotations

from typing import Any, Sequence

from ..schemas import EvidenceRecord, GovernanceBundle
from .evidence_tools import EvidenceIdInput


def get_source_metadata(
    catalog: Sequence[EvidenceRecord], request: EvidenceIdInput
) -> dict[str, Any] | None:
    row = next((item for item in catalog if item.evidence_id == request.evidence_id), None)
    if row is None:
        return None
    return {
        "evidence_id": row.evidence_id,
        "jd_id": row.jd_id,
        "source_names": row.source_names,
        "source_locators": row.source_locators,
        "company_id": row.company_id,
        "published_at": row.published_at,
        "source_quality_flags": row.source_quality_flags,
        "duplicate_cluster_id": row.duplicate_cluster_id,
    }


def get_independent_support(bundle: GovernanceBundle) -> dict[str, Any]:
    return bundle.source_support.model_dump(mode="json")

