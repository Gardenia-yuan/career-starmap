"""Evidence-scoped adapters for discovery candidates and ability changes."""

from __future__ import annotations

from typing import Any, Mapping, Sequence

from src.discovery.phase5_5_existing_role_semantic import (
    build_existing_role_semantic_trace,
)
from src.discovery.phase5_semantic_enrichment import build_candidate_semantic_trace


class CandidatePipelineAdapter:
    """Keep semantic outputs review-gated without performing storage writes."""

    @staticmethod
    def _evidence_ids(
        candidate: Mapping[str, Any], evidence_records: Sequence[Mapping[str, Any]],
    ) -> list[str]:
        record_ids = {
            str(item.get("evidence_id"))
            for item in evidence_records
            if item.get("evidence_id") not in (None, "")
        }
        candidate_ids = {
            str(item)
            for item in candidate.get("evidence_ids") or []
            if item not in (None, "")
        }
        return sorted(record_ids | candidate_ids)

    def enrich_candidate(
        self, candidate: Mapping[str, Any], evidence_records: Sequence[Mapping[str, Any]],
    ) -> dict[str, Any]:
        enriched = dict(candidate)
        enriched["evidence_ids"] = self._evidence_ids(candidate, evidence_records)
        enriched["semantic_enrichment"] = dict(
            candidate.get("semantic_enrichment")
            or build_candidate_semantic_trace(enriched, evidence_records)
        )
        return enriched

    @staticmethod
    def _governance(
        record: Mapping[str, Any], semantic_trace: Mapping[str, Any]
    ) -> dict[str, Any]:
        existing = record.get("governance")
        inherited = dict(existing) if isinstance(existing, Mapping) else {}
        return {
            **inherited,
            "mode": inherited.get("mode", "evidence_scoped"),
            "source_ref": inherited.get("source_ref", "686350c"),
            "semantic_source_ref": "686350c",
            "decision_trace": inherited.get("decision_trace", dict(semantic_trace)),
            "semantic_decision_trace": dict(semantic_trace),
        }

    def govern(
        self, candidate: Mapping[str, Any], evidence_records: Sequence[Mapping[str, Any]],
    ) -> dict[str, Any]:
        enriched = self.enrich_candidate(candidate, evidence_records)
        return {
            **enriched,
            "review_status": "待人工审核",
            "published": False,
            "governance": self._governance(
                enriched, enriched["semantic_enrichment"]
            ),
        }

    def ability_updates(self, records: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
        updates: list[dict[str, Any]] = []
        for record in records:
            update = dict(record)
            ids = sorted({
                str(item)
                for item in update.get("evidence_ids") or []
                if item not in (None, "")
            })
            update["evidence_ids"] = ids
            trace = build_existing_role_semantic_trace(
                update, [{"evidence_id": item} for item in ids]
            )
            updates.append({
                **update,
                "review_status": "待人工审核",
                "published": False,
                "governance": self._governance(update, trace),
            })
        return updates
