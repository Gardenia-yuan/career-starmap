"""C1 fixed-role baseline with parallel stances and deterministic merge."""

from __future__ import annotations

import operator
from typing import Annotated, Callable, Sequence, TypedDict

from langgraph.graph import END, START, StateGraph

from ..coordination import apply_semantic_audit, detect_conflicts, merge_stance_opinions
from ..evidence.claim_evidence_validator import validate_claim
from ..schemas import (
    AgentRole,
    ArbitrationOpinion,
    BranchStatus,
    ClaimEvidenceLink,
    ClaimSemanticAudit,
    ConflictReport,
    EvidenceAuditReport,
    EvidenceScope,
    GovernanceBundle,
    GovernanceCandidateDecision,
    GovernanceDecision,
    StanceOpinion,
    SupportLevel,
    TaskType,
)


StanceRunner = Callable[[GovernanceBundle, EvidenceScope], StanceOpinion]
AuditRunner = Callable[
    [GovernanceBundle, EvidenceScope, Sequence[ClaimEvidenceLink]],
    Sequence[ClaimSemanticAudit],
]
ArbitratorRunner = Callable[
    [
        GovernanceBundle,
        EvidenceScope,
        StanceOpinion,
        StanceOpinion,
        EvidenceAuditReport,
        ConflictReport,
    ],
    ArbitrationOpinion,
]


class FixedGovernanceState(TypedDict, total=False):
    bundle: GovernanceBundle
    scope: EvidenceScope
    novelty_opinion: StanceOpinion
    falsifier_opinion: StanceOpinion
    validated_links: list[ClaimEvidenceLink]
    audit_report: EvidenceAuditReport
    conflict_report: ConflictReport
    arbitration_opinion: ArbitrationOpinion
    final_decision: GovernanceCandidateDecision
    coordination_errors: list[str]
    events: Annotated[list[str], operator.add]
    api_called: bool


def _failed_opinion(
    bundle: GovernanceBundle, role: AgentRole, error: Exception
) -> StanceOpinion:
    return StanceOpinion(
        opinion_id=f"FAILED_{role.value}_{bundle.subject_id}",
        subject_id=bundle.subject_id,
        agent_role=role,
        branch_status=BranchStatus.FAILED,
        decision=GovernanceDecision.DEFER,
        claims=[],
        rationale=f"Agent branch failed: {type(error).__name__}",
        limitations=["AGENT_BRANCH_FAILED"],
    )


def build_fixed_governance_graph(
    novelty_runner: StanceRunner,
    falsifier_runner: StanceRunner,
    auditor_runner: AuditRunner,
    arbitrator_runner: ArbitratorRunner | None = None,
):
    def deterministic_precheck(state: FixedGovernanceState) -> FixedGovernanceState:
        errors: list[str] = []
        bundle = state["bundle"]
        scope = state["scope"]
        if bundle.subject_id != scope.subject_id:
            errors.append("SUBJECT_SCOPE_MISMATCH")
        if bundle.task_type is not TaskType.NEW_JOB:
            errors.append("C1_NEW_JOB_WORKFLOW_ONLY")
        if bundle.source_support.effective_support_level is SupportLevel.LOW:
            errors.append("LOW_SUPPORT_NOT_ELIGIBLE_FOR_C1")
        return {
            "coordination_errors": errors,
            "events": ["deterministic_precheck_completed"],
        }

    def route_precheck(state: FixedGovernanceState) -> str:
        return "precheck_failure_guard" if state.get("coordination_errors") else "stance_launch"

    def stance_launch(state: FixedGovernanceState) -> FixedGovernanceState:
        return {"events": ["stance_branches_launched"]}

    def precheck_failure_guard(state: FixedGovernanceState) -> FixedGovernanceState:
        bundle = state["bundle"]
        novelty = StanceOpinion(
            opinion_id=f"PRECHECK_NOVELTY_{bundle.subject_id}",
            subject_id=bundle.subject_id,
            agent_role=AgentRole.NOVELTY_ADVOCATE,
            branch_status=BranchStatus.COMPLETED,
            decision=GovernanceDecision.DEFER,
            claims=[],
            rationale="Deterministic precheck rejected C1 execution",
            limitations=list(state.get("coordination_errors") or []),
        )
        falsifier = StanceOpinion(
            opinion_id=f"PRECHECK_FALSIFIER_{bundle.subject_id}",
            subject_id=bundle.subject_id,
            agent_role=AgentRole.EXISTING_POSITION_FALSIFIER,
            branch_status=BranchStatus.COMPLETED,
            decision=GovernanceDecision.DEFER,
            claims=[],
            rationale="Deterministic precheck rejected C1 execution",
            limitations=list(state.get("coordination_errors") or []),
        )
        return {
            "novelty_opinion": novelty,
            "falsifier_opinion": falsifier,
            "audit_report": EvidenceAuditReport(
                subject_id=bundle.subject_id,
                branch_status=BranchStatus.FAILED,
                links=[],
                limitations=["AUDIT_SKIPPED_AFTER_PRECHECK_REJECTION"],
            ),
            "events": ["precheck_rejected_before_agent_execution"],
        }

    def novelty_node(state: FixedGovernanceState) -> FixedGovernanceState:
        try:
            opinion = novelty_runner(state["bundle"], state["scope"])
            if opinion.agent_role is not AgentRole.NOVELTY_ADVOCATE:
                raise ValueError("NOVELTY_RUNNER_ROLE_MISMATCH")
        except Exception as exc:
            opinion = _failed_opinion(state["bundle"], AgentRole.NOVELTY_ADVOCATE, exc)
        return {"novelty_opinion": opinion, "events": ["novelty_completed"]}

    def falsifier_node(state: FixedGovernanceState) -> FixedGovernanceState:
        try:
            opinion = falsifier_runner(state["bundle"], state["scope"])
            if opinion.agent_role is not AgentRole.EXISTING_POSITION_FALSIFIER:
                raise ValueError("FALSIFIER_RUNNER_ROLE_MISMATCH")
        except Exception as exc:
            opinion = _failed_opinion(
                state["bundle"], AgentRole.EXISTING_POSITION_FALSIFIER, exc
            )
        return {"falsifier_opinion": opinion, "events": ["falsifier_completed"]}

    def fan_in_node(state: FixedGovernanceState) -> FixedGovernanceState:
        novelty = state.get("novelty_opinion")
        falsifier = state.get("falsifier_opinion")
        if novelty is None or falsifier is None:
            raise RuntimeError("FAN_IN_REQUIRES_BOTH_STANCE_BRANCHES")
        errors: list[str] = []
        claim_ids = [claim.claim_id for claim in [*novelty.claims, *falsifier.claims]]
        if len(set(claim_ids)) != len(claim_ids):
            errors.append("DUPLICATE_CLAIM_ID_ACROSS_BRANCHES")
        return {"coordination_errors": errors, "events": ["fan_in_completed"]}

    def route_after_fan_in(state: FixedGovernanceState) -> str:
        if (
            state["novelty_opinion"].branch_status is BranchStatus.FAILED
            or state["falsifier_opinion"].branch_status is BranchStatus.FAILED
            or state.get("coordination_errors")
        ):
            return "branch_failure_guard"
        return "claim_extraction"

    def branch_failure_guard(state: FixedGovernanceState) -> FixedGovernanceState:
        return {
            "audit_report": EvidenceAuditReport(
                subject_id=state["bundle"].subject_id,
                branch_status=BranchStatus.FAILED,
                links=[],
                limitations=["AUDIT_SKIPPED_AFTER_BRANCH_FAILURE"],
            ),
            "events": ["audit_skipped_after_branch_failure"],
        }

    def claim_extraction_node(state: FixedGovernanceState) -> FixedGovernanceState:
        claims = [
            *state["novelty_opinion"].claims,
            *state["falsifier_opinion"].claims,
        ]
        links = [validate_claim(claim, state["bundle"]) for claim in claims]
        return {"validated_links": links, "events": ["claims_validated"]}

    def evidence_auditor_node(state: FixedGovernanceState) -> FixedGovernanceState:
        try:
            semantic = auditor_runner(
                state["bundle"], state["scope"], state["validated_links"]
            )
            report = apply_semantic_audit(
                state["bundle"].subject_id, state["validated_links"], semantic
            )
        except Exception as exc:
            report = EvidenceAuditReport(
                subject_id=state["bundle"].subject_id,
                branch_status=BranchStatus.FAILED,
                links=list(state["validated_links"]),
                limitations=[f"EVIDENCE_AUDITOR_FAILED:{type(exc).__name__}"],
            )
        return {"audit_report": report, "events": ["evidence_auditor_completed"]}

    def conflict_detector_node(state: FixedGovernanceState) -> FixedGovernanceState:
        report = detect_conflicts(
            state["novelty_opinion"],
            state["falsifier_opinion"],
            state["audit_report"],
            state.get("coordination_errors") or [],
        )
        return {"conflict_report": report, "events": ["conflict_detected"]}

    def route_after_conflict(state: FixedGovernanceState) -> str:
        return (
            "conditional_arbitrator"
            if state["conflict_report"].requires_arbitrator
            else "deterministic_merge"
        )

    def conditional_arbitrator_node(state: FixedGovernanceState) -> FixedGovernanceState:
        bundle = state["bundle"]
        if arbitrator_runner is None:
            opinion = ArbitrationOpinion(
                opinion_id=f"ARBITRATOR_UNAVAILABLE_{bundle.subject_id}",
                subject_id=bundle.subject_id,
                branch_status=BranchStatus.FAILED,
                decision=GovernanceDecision.DEFER,
                relied_claim_ids=[],
                rationale="Conditional arbitrator runner is unavailable",
                limitations=["ARBITRATOR_RUNNER_UNAVAILABLE"],
            )
        else:
            try:
                opinion = arbitrator_runner(
                    bundle,
                    state["scope"],
                    state["novelty_opinion"],
                    state["falsifier_opinion"],
                    state["audit_report"],
                    state["conflict_report"],
                )
                if opinion.subject_id != bundle.subject_id:
                    raise ValueError("ARBITRATOR_SUBJECT_MISMATCH")
            except Exception as exc:
                opinion = ArbitrationOpinion(
                    opinion_id=f"FAILED_ARBITRATOR_{bundle.subject_id}",
                    subject_id=bundle.subject_id,
                    branch_status=BranchStatus.FAILED,
                    decision=GovernanceDecision.DEFER,
                    relied_claim_ids=[],
                    rationale=f"Arbitrator branch failed: {type(exc).__name__}",
                    limitations=["ARBITRATOR_BRANCH_FAILED"],
                )
        return {
            "arbitration_opinion": opinion,
            "events": ["conditional_arbitrator_completed"],
        }

    def deterministic_merge_node(state: FixedGovernanceState) -> FixedGovernanceState:
        decision = merge_stance_opinions(
            state["novelty_opinion"],
            state["falsifier_opinion"],
            state["conflict_report"],
            state["audit_report"],
            state.get("arbitration_opinion"),
        )
        return {"final_decision": decision, "events": ["deterministic_merge_completed"]}

    builder = StateGraph(FixedGovernanceState)
    builder.add_node("deterministic_precheck", deterministic_precheck)
    builder.add_node("stance_launch", stance_launch)
    builder.add_node("precheck_failure_guard", precheck_failure_guard)
    builder.add_node("novelty_advocate", novelty_node)
    builder.add_node("existing_position_falsifier", falsifier_node)
    builder.add_node("fan_in", fan_in_node)
    builder.add_node("branch_failure_guard", branch_failure_guard)
    builder.add_node("claim_extraction", claim_extraction_node)
    builder.add_node("evidence_auditor", evidence_auditor_node)
    builder.add_node("conflict_detector", conflict_detector_node)
    builder.add_node("conditional_arbitrator", conditional_arbitrator_node)
    builder.add_node("deterministic_merge", deterministic_merge_node)
    builder.add_edge(START, "deterministic_precheck")
    builder.add_conditional_edges(
        "deterministic_precheck",
        route_precheck,
        {
            "precheck_failure_guard": "precheck_failure_guard",
            "stance_launch": "stance_launch",
        },
    )
    builder.add_edge("precheck_failure_guard", "conflict_detector")
    builder.add_edge("stance_launch", "novelty_advocate")
    builder.add_edge("stance_launch", "existing_position_falsifier")
    builder.add_edge(["novelty_advocate", "existing_position_falsifier"], "fan_in")
    builder.add_conditional_edges(
        "fan_in",
        route_after_fan_in,
        {
            "branch_failure_guard": "branch_failure_guard",
            "claim_extraction": "claim_extraction",
        },
    )
    builder.add_edge("branch_failure_guard", "conflict_detector")
    builder.add_edge("claim_extraction", "evidence_auditor")
    builder.add_edge("evidence_auditor", "conflict_detector")
    builder.add_conditional_edges(
        "conflict_detector",
        route_after_conflict,
        {
            "conditional_arbitrator": "conditional_arbitrator",
            "deterministic_merge": "deterministic_merge",
        },
    )
    builder.add_edge("conditional_arbitrator", "deterministic_merge")
    builder.add_edge("deterministic_merge", END)
    return builder.compile()


def run_fixed_governance_workflow(
    bundle: GovernanceBundle,
    scope: EvidenceScope,
    novelty_runner: StanceRunner,
    falsifier_runner: StanceRunner,
    auditor_runner: AuditRunner,
    arbitrator_runner: ArbitratorRunner | None = None,
) -> FixedGovernanceState:
    if bundle.subject_id != scope.subject_id:
        raise ValueError("GovernanceBundle and EvidenceScope subjects differ")
    graph = build_fixed_governance_graph(
        novelty_runner, falsifier_runner, auditor_runner, arbitrator_runner
    )
    return graph.invoke({
        "bundle": bundle,
        "scope": scope,
        "coordination_errors": [],
        "events": [],
        "api_called": False,
    })
