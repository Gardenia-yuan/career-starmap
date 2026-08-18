"""Deterministic error counting and bounded strategy-dimension suggestions."""

from __future__ import annotations

from collections import Counter, defaultdict
from typing import Sequence

from ..evidence.bundle_builder import canonical_hash
from ..schemas import AgentRole, ReviewErrorType
from .schemas import EvolutionDiagnosis, ReviewedCase


PATTERN_ROUTING = {
    ReviewErrorType.OVER_CREATE_NEW: (
        AgentRole.EXISTING_POSITION_FALSIFIER,
        ["falsifier.mandatory_boundary_check", "falsifier.reviewed_case_top_k"],
    ),
    ReviewErrorType.MISS_NEW: (
        AgentRole.NOVELTY_ADVOCATE,
        ["router.pro_similarity_lower", "memory.top_k"],
    ),
    ReviewErrorType.UPDATE_AS_NEW: (
        AgentRole.EXISTING_POSITION_FALSIFIER,
        ["falsifier.mandatory_boundary_check", "falsifier.reviewed_case_top_k"],
    ),
    ReviewErrorType.DIRECTION_AS_NEW: (
        AgentRole.EXISTING_POSITION_FALSIFIER,
        ["falsifier.reviewed_case_top_k", "falsifier.mandatory_boundary_check"],
    ),
    ReviewErrorType.EVIDENCE_INSUFFICIENT: (
        AgentRole.EVIDENCE_AUDITOR,
        ["auditor.max_extra_evidence", "auditor.source_risk_trigger"],
    ),
    ReviewErrorType.SOURCE_CONCENTRATED: (
        AgentRole.EVIDENCE_AUDITOR,
        ["auditor.source_risk_trigger", "auditor.max_extra_evidence"],
    ),
    ReviewErrorType.BOUNDARY_CHECK_MISSING: (
        AgentRole.EXISTING_POSITION_FALSIFIER,
        ["falsifier.mandatory_boundary_check", "falsifier.search_top_k"],
    ),
    ReviewErrorType.TOOL_RETRIEVAL_INSUFFICIENT: (
        AgentRole.EXISTING_POSITION_FALSIFIER,
        ["falsifier.search_top_k", "falsifier.reviewed_case_top_k"],
    ),
    ReviewErrorType.MULTI_CAUSE: (
        AgentRole.ARBITRATOR,
        ["memory.top_k"],
    ),
    ReviewErrorType.UNKNOWN: (
        AgentRole.ARBITRATOR,
        ["memory.top_k"],
    ),
    ReviewErrorType.OVER_CREATED_POSITION: (
        AgentRole.EXISTING_POSITION_FALSIFIER,
        ["falsifier.search_top_k", "falsifier.mandatory_boundary_check"],
    ),
    ReviewErrorType.MISSED_EXISTING_POSITION: (
        AgentRole.EXISTING_POSITION_FALSIFIER,
        ["falsifier.search_top_k", "falsifier.reviewed_case_top_k"],
    ),
    ReviewErrorType.TECH_SPECIALIZATION_AS_POSITION: (
        AgentRole.EXISTING_POSITION_FALSIFIER,
        ["falsifier.mandatory_boundary_check", "falsifier.reviewed_case_top_k"],
    ),
    ReviewErrorType.DOMAIN_VARIANT_AS_POSITION: (
        AgentRole.EXISTING_POSITION_FALSIFIER,
        ["falsifier.search_top_k", "falsifier.reviewed_case_top_k"],
    ),
    ReviewErrorType.TITLE_INFLATION: (
        AgentRole.EXISTING_POSITION_FALSIFIER,
        ["falsifier.mandatory_boundary_check"],
    ),
    ReviewErrorType.UNSUPPORTED_DEFINITION: (
        AgentRole.EVIDENCE_AUDITOR,
        ["auditor.max_extra_evidence"],
    ),
    ReviewErrorType.SOURCE_BIAS: (
        AgentRole.EVIDENCE_AUDITOR,
        ["auditor.source_risk_trigger"],
    ),
    ReviewErrorType.TIME_WINDOW_OVERCLAIM: (
        AgentRole.TEMPORAL_AUDITOR,
        ["auditor.source_risk_trigger"],
    ),
    ReviewErrorType.EVIDENCE_VIOLATION: (
        AgentRole.EVIDENCE_AUDITOR,
        ["auditor.max_extra_evidence"],
    ),
}


def diagnose_error_patterns(cases: Sequence[ReviewedCase]) -> list[EvolutionDiagnosis]:
    eligible = [case for case in cases if case.error_type is not ReviewErrorType.NO_ERROR]
    counts = Counter(case.error_type for case in eligible)
    ids: dict[ReviewErrorType, list[str]] = defaultdict(list)
    for case in eligible:
        ids[case.error_type].append(case.case_id)
    total = len(cases)
    output = []
    for pattern, frequency in sorted(counts.items(), key=lambda item: (-item[1], item[0].value)):
        role, dimensions = PATTERN_ROUTING[pattern]
        payload = {
            "pattern": pattern.value,
            "case_count": total,
            "frequency": frequency,
            "supporting_case_ids": sorted(ids[pattern]),
        }
        output.append(EvolutionDiagnosis(
            diagnosis_id="DIAG_" + canonical_hash(payload)[:24].upper(),
            pattern=pattern,
            case_count=total,
            frequency=frequency,
            rate=frequency / total if total else 0.0,
            affected_agent=role,
            suggested_strategy_dimensions=dimensions,
            supporting_case_ids=sorted(ids[pattern]),
            deterministic_statistics=True,
        ))
    return output
