"""Offline ability-evolution graph with interpretation then temporal audit."""

from __future__ import annotations

import operator
from typing import Annotated, Callable, Sequence, TypedDict

from langgraph.graph import END, START, StateGraph

from ..ability_schemas import (
    AbilityGovernanceAction,
    AbilityGovernanceCandidate,
    AbilityInterpretation,
    AbilityInterpretationType,
    TemporalEvidenceAudit,
)
from ..coordination import apply_semantic_audit
from ..evidence.claim_evidence_validator import validate_claim
from ..schemas import (
    BranchStatus,
    ClaimEvidenceLink,
    ClaimSemanticAudit,
    DeterministicStatus,
    EntailmentStatus,
    EvidenceScope,
    GovernanceBundle,
    SupportLevel,
    TaskType,
)


AbilityInterpreterRunner = Callable[[GovernanceBundle, EvidenceScope], AbilityInterpretation]
TemporalAuditorRunner = Callable[
    [GovernanceBundle, EvidenceScope, Sequence[ClaimEvidenceLink]],
    Sequence[ClaimSemanticAudit],
]


class AbilityGovernanceState(TypedDict, total=False):
    bundle: GovernanceBundle
    scope: EvidenceScope
    interpretation: AbilityInterpretation
    validated_links: list[ClaimEvidenceLink]
    temporal_audit: TemporalEvidenceAudit
    final_decision: AbilityGovernanceCandidate
    coordination_errors: list[str]
    events: Annotated[list[str], operator.add]
    api_called: bool


def _failed_interpretation(bundle: GovernanceBundle, limitation: str) -> AbilityInterpretation:
    return AbilityInterpretation(
        interpretation_id=f"FAILED_ABILITY_{bundle.subject_id}",
        subject_id=bundle.subject_id,
        branch_status=BranchStatus.FAILED,
        interpretation=AbilityInterpretationType.DEFER,
        claims=[],
        rationale="Ability interpretation was not completed",
        limitations=[limitation],
    )


def _merge_ability_decision(
    bundle: GovernanceBundle,
    interpretation: AbilityInterpretation,
    audit: TemporalEvidenceAudit,
    coordination_errors: Sequence[str],
) -> AbilityGovernanceCandidate:
    unsafe_claims = [
        row.claim_id
        for row in audit.links
        if row.deterministic_status is DeterministicStatus.INVALID
        or row.entailment_status is not EntailmentStatus.SUPPORTED
    ]
    reasons = list(coordination_errors)
    if interpretation.branch_status is BranchStatus.FAILED:
        reasons.append("ABILITY_INTERPRETER_FAILED")
    if audit.branch_status is BranchStatus.FAILED:
        reasons.append("TEMPORAL_AUDITOR_FAILED")
    if not audit.links:
        reasons.append("NO_AUDITED_ABILITY_CLAIMS")
    if unsafe_claims:
        reasons.append("UNSAFE_ABILITY_CLAIMS:" + ",".join(unsafe_claims))

    if reasons:
        action = AbilityGovernanceAction.DEFER
        final_interpretation = AbilityInterpretationType.DEFER
    elif (
        audit.partial_year
        and interpretation.interpretation is AbilityInterpretationType.DELETION_CANDIDATE
    ):
        action = AbilityGovernanceAction.OBSERVE_ONLY
        final_interpretation = interpretation.interpretation
        reasons.append("PARTIAL_YEAR_DELETION_OBSERVE_ONLY")
    elif interpretation.interpretation is AbilityInterpretationType.DEFER:
        action = AbilityGovernanceAction.DEFER
        final_interpretation = interpretation.interpretation
        reasons.append("INTERPRETER_DEFERRED")
    else:
        action = AbilityGovernanceAction.HUMAN_REVIEW_UPDATE
        final_interpretation = interpretation.interpretation
        reasons.append("SUPPORTED_ABILITY_CHANGE_REQUIRES_HUMAN_REVIEW")

    return AbilityGovernanceCandidate(
        subject_id=bundle.subject_id,
        interpretation=final_interpretation,
        action=action,
        requires_human_review=True,
        reasons=list(dict.fromkeys(reasons)),
        formal_publication_allowed=False,
    )


def build_ability_governance_graph(
    interpreter_runner: AbilityInterpreterRunner,
    temporal_auditor_runner: TemporalAuditorRunner,
):
    def deterministic_precheck(state: AbilityGovernanceState) -> AbilityGovernanceState:
        bundle = state["bundle"]
        scope = state["scope"]
        errors: list[str] = []
        if bundle.subject_id != scope.subject_id:
            errors.append("SUBJECT_SCOPE_MISMATCH")
        if bundle.task_type is not TaskType.ABILITY_CHANGE:
            errors.append("ABILITY_CHANGE_WORKFLOW_ONLY")
        if bundle.source_support.effective_support_level is SupportLevel.LOW:
            errors.append("LOW_SUPPORT_NOT_ELIGIBLE_FOR_ABILITY_GOVERNANCE")
        return {"coordination_errors": errors, "events": ["ability_precheck_completed"]}

    def route_precheck(state: AbilityGovernanceState) -> str:
        return "precheck_failure_guard" if state.get("coordination_errors") else "ability_interpreter"

    def precheck_failure_guard(state: AbilityGovernanceState) -> AbilityGovernanceState:
        bundle = state["bundle"]
        return {
            "interpretation": _failed_interpretation(bundle, "ABILITY_PRECHECK_REJECTED"),
            "temporal_audit": TemporalEvidenceAudit(
                subject_id=bundle.subject_id,
                branch_status=BranchStatus.FAILED,
                links=[],
                partial_year=bundle.time_window.partial_year,
                deletion_allowed=False,
                limitations=["TEMPORAL_AUDIT_SKIPPED_AFTER_PRECHECK"],
            ),
            "events": ["ability_precheck_rejected"],
        }

    def ability_interpreter_node(state: AbilityGovernanceState) -> AbilityGovernanceState:
        try:
            result = interpreter_runner(state["bundle"], state["scope"])
            if result.subject_id != state["bundle"].subject_id:
                raise ValueError("ABILITY_INTERPRETER_SUBJECT_MISMATCH")
        except Exception as exc:
            result = _failed_interpretation(
                state["bundle"], f"ABILITY_INTERPRETER_FAILED:{type(exc).__name__}"
            )
        return {"interpretation": result, "events": ["ability_interpreter_completed"]}

    def route_after_interpreter(state: AbilityGovernanceState) -> str:
        return (
            "interpreter_failure_guard"
            if state["interpretation"].branch_status is BranchStatus.FAILED
            else "ability_claim_validation"
        )

    def interpreter_failure_guard(state: AbilityGovernanceState) -> AbilityGovernanceState:
        bundle = state["bundle"]
        return {
            "temporal_audit": TemporalEvidenceAudit(
                subject_id=bundle.subject_id,
                branch_status=BranchStatus.FAILED,
                links=[],
                partial_year=bundle.time_window.partial_year,
                deletion_allowed=False,
                limitations=["TEMPORAL_AUDIT_SKIPPED_AFTER_INTERPRETER_FAILURE"],
            ),
            "events": ["temporal_audit_skipped_after_interpreter_failure"],
        }

    def claim_validation_node(state: AbilityGovernanceState) -> AbilityGovernanceState:
        links = [
            validate_claim(claim, state["bundle"])
            for claim in state["interpretation"].claims
        ]
        return {"validated_links": links, "events": ["ability_claims_validated"]}

    def temporal_auditor_node(state: AbilityGovernanceState) -> AbilityGovernanceState:
        bundle = state["bundle"]
        try:
            semantic = temporal_auditor_runner(
                bundle, state["scope"], state["validated_links"]
            )
            generic = apply_semantic_audit(bundle.subject_id, state["validated_links"], semantic)
            result = TemporalEvidenceAudit(
                subject_id=bundle.subject_id,
                branch_status=generic.branch_status,
                links=generic.links,
                partial_year=bundle.time_window.partial_year,
                deletion_allowed=not bundle.time_window.partial_year,
                limitations=generic.limitations,
            )
        except Exception as exc:
            result = TemporalEvidenceAudit(
                subject_id=bundle.subject_id,
                branch_status=BranchStatus.FAILED,
                links=list(state.get("validated_links") or []),
                partial_year=bundle.time_window.partial_year,
                deletion_allowed=False,
                limitations=[f"TEMPORAL_AUDITOR_FAILED:{type(exc).__name__}"],
            )
        return {"temporal_audit": result, "events": ["temporal_auditor_completed"]}

    def deterministic_merge_node(state: AbilityGovernanceState) -> AbilityGovernanceState:
        return {
            "final_decision": _merge_ability_decision(
                state["bundle"],
                state["interpretation"],
                state["temporal_audit"],
                state.get("coordination_errors") or [],
            ),
            "events": ["ability_deterministic_merge_completed"],
        }

    builder = StateGraph(AbilityGovernanceState)
    builder.add_node("deterministic_precheck", deterministic_precheck)
    builder.add_node("precheck_failure_guard", precheck_failure_guard)
    builder.add_node("ability_interpreter", ability_interpreter_node)
    builder.add_node("interpreter_failure_guard", interpreter_failure_guard)
    builder.add_node("ability_claim_validation", claim_validation_node)
    builder.add_node("temporal_evidence_auditor", temporal_auditor_node)
    builder.add_node("deterministic_merge", deterministic_merge_node)
    builder.add_edge(START, "deterministic_precheck")
    builder.add_conditional_edges(
        "deterministic_precheck",
        route_precheck,
        {
            "precheck_failure_guard": "precheck_failure_guard",
            "ability_interpreter": "ability_interpreter",
        },
    )
    builder.add_edge("precheck_failure_guard", "deterministic_merge")
    builder.add_conditional_edges(
        "ability_interpreter",
        route_after_interpreter,
        {
            "interpreter_failure_guard": "interpreter_failure_guard",
            "ability_claim_validation": "ability_claim_validation",
        },
    )
    builder.add_edge("interpreter_failure_guard", "deterministic_merge")
    builder.add_edge("ability_claim_validation", "temporal_evidence_auditor")
    builder.add_edge("temporal_evidence_auditor", "deterministic_merge")
    builder.add_edge("deterministic_merge", END)
    return builder.compile()


def run_ability_governance_workflow(
    bundle: GovernanceBundle,
    scope: EvidenceScope,
    interpreter_runner: AbilityInterpreterRunner,
    temporal_auditor_runner: TemporalAuditorRunner,
) -> AbilityGovernanceState:
    if bundle.subject_id != scope.subject_id:
        raise ValueError("GovernanceBundle and EvidenceScope subjects differ")
    graph = build_ability_governance_graph(interpreter_runner, temporal_auditor_runner)
    return graph.invoke({
        "bundle": bundle,
        "scope": scope,
        "coordination_errors": [],
        "events": [],
        "api_called": False,
    })
