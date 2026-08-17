"""Evidence-scoped adapters for discovery candidates and ability changes."""

from __future__ import annotations

import copy
from typing import Any, Mapping, Sequence

from src.discovery.phase5_5_existing_role_semantic import (
    build_existing_role_semantic_trace,
)
from src.discovery.phase5_semantic_enrichment import build_candidate_semantic_trace


class CandidatePipelineAdapter:
    """Keep semantic outputs review-gated without performing storage writes."""

    @staticmethod
    def _normalize_evidence_id(value: Any) -> str:
        return "" if value is None else str(value).strip()

    @staticmethod
    def _evidence_ids(
        candidate: Mapping[str, Any], evidence_records: Sequence[Mapping[str, Any]],
    ) -> list[str]:
        record_ids = {
            evidence_id
            for item in evidence_records
            if (evidence_id := CandidatePipelineAdapter._normalize_evidence_id(
                item.get("evidence_id")
            ))
        }
        candidate_ids = {
            evidence_id
            for item in candidate.get("evidence_ids") or []
            if (evidence_id := CandidatePipelineAdapter._normalize_evidence_id(item))
        }
        return sorted(record_ids | candidate_ids)

    def enrich_candidate(
        self, candidate: Mapping[str, Any], evidence_records: Sequence[Mapping[str, Any]],
    ) -> dict[str, Any]:
        enriched = dict(candidate)
        enriched["evidence_ids"] = self._evidence_ids(candidate, evidence_records)
        inherited_trace = candidate.get("semantic_enrichment")
        enriched["semantic_enrichment"] = (
            copy.deepcopy(dict(inherited_trace))
            if isinstance(inherited_trace, Mapping)
            else build_candidate_semantic_trace(enriched, evidence_records)
        )
        return enriched

    @staticmethod
    def _governance(
        record: Mapping[str, Any], semantic_trace: Mapping[str, Any]
    ) -> dict[str, Any]:
        existing = record.get("governance")
        governance = copy.deepcopy(dict(existing)) if isinstance(existing, Mapping) else {}
        source_trace = copy.deepcopy(dict(semantic_trace))
        existing_source_traces = governance.get("source_decision_traces")
        source_traces = (
            copy.deepcopy(list(existing_source_traces))
            if isinstance(existing_source_traces, (list, tuple))
            else ([copy.deepcopy(existing_source_traces)] if existing_source_traces else [])
        )
        if source_trace and source_trace not in source_traces:
            source_traces.append(source_trace)
        existing_adapter_decisions = governance.get("adapter_decisions")
        adapter_decisions = (
            copy.deepcopy(list(existing_adapter_decisions))
            if isinstance(existing_adapter_decisions, (list, tuple))
            else ([copy.deepcopy(existing_adapter_decisions)] if existing_adapter_decisions else [])
        )
        adapter_decision = {
            "adapter": "CandidatePipelineAdapter",
            "mode": "evidence_scoped_publication_gate",
            "source_ref": "686350c",
            "publication_review_status": "待人工审核",
            "published": False,
        }
        if adapter_decision not in adapter_decisions:
            adapter_decisions.append(adapter_decision)
        governance.setdefault("mode", "evidence_scoped")
        governance.setdefault("source_ref", "686350c")
        semantic_source_ref = semantic_trace.get("source_ref")
        if semantic_source_ref:
            governance.setdefault("semantic_source_ref", semantic_source_ref)
        governance.setdefault("decision_trace", source_trace)
        governance.setdefault("semantic_decision_trace", source_trace)
        governance["source_decision_traces"] = source_traces
        governance["adapter_decisions"] = adapter_decisions
        return governance

    def govern(
        self, candidate: Mapping[str, Any], evidence_records: Sequence[Mapping[str, Any]],
    ) -> dict[str, Any]:
        enriched = self.enrich_candidate(candidate, evidence_records)
        return {
            **enriched,
            "review_status": enriched.get("review_status") or "待人工审核",
            "publication_review_status": "待人工审核",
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
                evidence_id
                for item in update.get("evidence_ids") or []
                if (evidence_id := self._normalize_evidence_id(item))
            })
            update["evidence_ids"] = ids
            inherited_trace = update.get("semantic_enrichment")
            trace = (
                copy.deepcopy(dict(inherited_trace))
                if isinstance(inherited_trace, Mapping)
                else build_existing_role_semantic_trace(
                    update, [{"evidence_id": item} for item in ids]
                )
            )
            update["semantic_enrichment"] = copy.deepcopy(trace)
            updates.append({
                **update,
                "review_status": update.get("review_status") or "待人工审核",
                "publication_review_status": "待人工审核",
                "published": False,
                "governance": self._governance(update, trace),
            })
        return updates
