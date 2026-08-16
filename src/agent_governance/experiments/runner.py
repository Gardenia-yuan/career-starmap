"""Fairness checks and deterministic metrics for sealed ablation observations."""

from __future__ import annotations

from collections import defaultdict
from typing import Sequence

from ..schemas import EntailmentStatus, GovernanceDecision
from .schemas import (
    AblationObservation,
    AblationProtocol,
    AblationReport,
    AblationVariant,
    C1C2Comparison,
    EvidenceSlice,
    VariantMetrics,
)


REQUIRED_CELLS = {
    (AblationVariant.A, EvidenceSlice.INITIAL),
    (AblationVariant.B, EvidenceSlice.INITIAL),
    (AblationVariant.C1, EvidenceSlice.INITIAL),
    (AblationVariant.C1, EvidenceSlice.FIXED_EXTENDED),
    (AblationVariant.C2, EvidenceSlice.AUTONOMOUS_TOOLS),
    (AblationVariant.D, EvidenceSlice.EVOLVED_POLICY),
}


def validate_protocol_fairness(
    protocol: AblationProtocol,
    observations: Sequence[AblationObservation],
) -> None:
    case_by_id = {case.case_id: case for case in protocol.cases}
    seen: set[tuple[str, AblationVariant, EvidenceSlice]] = set()
    caps = protocol.shared_resource_caps
    for row in observations:
        case = case_by_id.get(row.case_id)
        if case is None:
            raise ValueError(f"OBSERVATION_CASE_NOT_IN_PROTOCOL:{row.case_id}")
        cell = (row.case_id, row.variant, row.evidence_slice)
        if cell in seen:
            raise ValueError("DUPLICATE_ABLATION_CELL")
        seen.add(cell)
        if row.input_tokens > caps.max_input_tokens:
            raise ValueError("INPUT_TOKEN_CAP_EXCEEDED")
        if row.output_tokens > caps.max_output_tokens:
            raise ValueError("OUTPUT_TOKEN_CAP_EXCEEDED")
        if row.cost_cny > caps.max_cost_cny:
            raise ValueError("COST_CAP_EXCEEDED")
        if row.latency_ms > caps.max_latency_ms:
            raise ValueError("LATENCY_CAP_EXCEEDED")
        observed = set(row.observed_evidence_ids)
        if not observed.issubset(set(case.fixed_extended_evidence_ids)):
            raise ValueError("OBSERVED_EVIDENCE_OUTSIDE_SHARED_SCOPE")
        if row.evidence_slice is EvidenceSlice.INITIAL and not observed.issubset(
            set(case.initial_evidence_ids)
        ):
            raise ValueError("INITIAL_SLICE_USED_EXTENDED_EVIDENCE")
    expected = {
        (case.case_id, variant, evidence_slice)
        for case in protocol.cases
        for variant, evidence_slice in REQUIRED_CELLS
    }
    missing = expected - seen
    extra = seen - expected
    if missing or extra:
        raise ValueError(
            f"INCOMPLETE_ABLATION_MATRIX:missing={len(missing)}:extra={len(extra)}"
        )


def _metrics(
    protocol: AblationProtocol,
    variant: AblationVariant,
    evidence_slice: EvidenceSlice,
    rows: Sequence[AblationObservation],
) -> VariantMetrics:
    case_by_id = {case.case_id: case for case in protocol.cases}
    total = len(rows)
    correct = sum(row.decision is case_by_id[row.case_id].human_decision for row in rows)
    over_created = sum(
        row.decision is GovernanceDecision.NEW_POSITION_CANDIDATE
        and case_by_id[row.case_id].human_decision
        is not GovernanceDecision.NEW_POSITION_CANDIDATE
        for row in rows
    )
    missed_new = sum(
        row.decision is not GovernanceDecision.NEW_POSITION_CANDIDATE
        and case_by_id[row.case_id].human_decision
        is GovernanceDecision.NEW_POSITION_CANDIDATE
        for row in rows
    )
    statuses = [status for row in rows for status in row.claim_statuses]
    supported = sum(status is EntailmentStatus.SUPPORTED for status in statuses)
    rate = lambda value: value / total if total else 0.0
    return VariantMetrics(
        variant=variant,
        evidence_slice=evidence_slice,
        sample_count=total,
        accuracy=rate(correct),
        over_created_position_rate=rate(over_created),
        missed_new_position_rate=rate(missed_new),
        supported_claim_rate=(supported / len(statuses) if statuses else 0.0),
        average_tool_calls=rate(sum(row.tool_call_count for row in rows)),
        average_input_tokens=rate(sum(row.input_tokens for row in rows)),
        average_output_tokens=rate(sum(row.output_tokens for row in rows)),
        average_cost_cny=rate(sum(row.cost_cny for row in rows)),
        average_latency_ms=rate(sum(row.latency_ms for row in rows)),
        average_observed_evidence=rate(sum(len(set(row.observed_evidence_ids)) for row in rows)),
    )


def run_offline_ablation(
    protocol: AblationProtocol,
    observations: Sequence[AblationObservation],
) -> AblationReport:
    validate_protocol_fairness(protocol, observations)
    grouped = defaultdict(list)
    for row in observations:
        grouped[(row.variant, row.evidence_slice)].append(row)
    metrics = [
        _metrics(protocol, variant, evidence_slice, grouped[(variant, evidence_slice)])
        for variant, evidence_slice in sorted(
            REQUIRED_CELLS, key=lambda item: (item[0].value, item[1].value)
        )
    ]
    metric_by_cell = {(row.variant, row.evidence_slice): row for row in metrics}
    c1 = metric_by_cell[(AblationVariant.C1, EvidenceSlice.FIXED_EXTENDED)]
    c2 = metric_by_cell[(AblationVariant.C2, EvidenceSlice.AUTONOMOUS_TOOLS)]
    case_by_id = {case.case_id: case for case in protocol.cases}
    c2_rows = grouped[(AblationVariant.C2, EvidenceSlice.AUTONOMOUS_TOOLS)]
    new_evidence = sum(
        len(
            set(row.observed_evidence_ids)
            - set(case_by_id[row.case_id].initial_evidence_ids)
        )
        for row in c2_rows
    ) / len(c2_rows)
    comparison = C1C2Comparison(
        sample_count=len(c2_rows),
        accuracy_delta=c2.accuracy - c1.accuracy,
        over_created_position_rate_delta=(
            c2.over_created_position_rate - c1.over_created_position_rate
        ),
        supported_claim_rate_delta=c2.supported_claim_rate - c1.supported_claim_rate,
        average_tool_call_delta=c2.average_tool_calls - c1.average_tool_calls,
        average_new_evidence_from_tools=new_evidence,
        causal_effect_claim_allowed=False,
    )
    limitations = [
        "OFFLINE_REPLAY_ONLY",
        "NO_CAUSAL_EFFECT_CLAIM",
        "ACTUAL_RESOURCE_USAGE_MAY_DIFFER_WITHIN_SHARED_CAPS",
    ]
    limitations.append("FORMAL_EVALUATION_CLAIM_NOT_ALLOWED")
    return AblationReport(
        protocol_id=protocol.protocol_id,
        dataset_role=protocol.dataset_role,
        metrics=metrics,
        c1_c2=comparison,
        complete_cell_count=len(observations),
        api_called=False,
        formal_evaluation_claim_allowed=False,
        limitations=limitations,
    )
