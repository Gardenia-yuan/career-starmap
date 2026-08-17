"""Offline semantic audit traces for existing-role ability changes.

Adapted from ``candidate-main-pipeline-v1@686350c`` without its optional BGE
embedder or cache.  It uses deterministic structural signals only.
"""

from __future__ import annotations

from typing import Any, Mapping, Sequence


def build_existing_role_semantic_trace(
    change: Mapping[str, Any], evidence_records: Sequence[Mapping[str, Any]],
) -> dict[str, Any]:
    """Describe evidence-bound role-change semantics without governing it."""

    evidence_ids = sorted({
        str(record.get("evidence_id"))
        for record in evidence_records
        if record.get("evidence_id") not in (None, "")
    })
    return {
        "algorithm": "phase5_5_structural_semantic_boundary",
        "source_ref": "686350c",
        "standard_job_name": change.get("standard_job_name"),
        "item_name": change.get("item_name"),
        "change_type": change.get("change_type"),
        "evidence_ids": evidence_ids,
        "execution_mode": "offline_deterministic_fallback",
        "semantic_backend": "structural_rules",
        "semantic_similarity_used_for_recall_only": False,
        "embedding_direct_governance_decision": False,
        "all_claims_evidence_bound": bool(evidence_ids),
        "offline_deterministic": True,
    }
