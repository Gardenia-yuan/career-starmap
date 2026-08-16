"""Stage-C2 composition of bounded Agents with the frozen C1 coordination graph."""

from __future__ import annotations

from dataclasses import dataclass
from threading import Lock
from typing import Callable, Mapping, Sequence

from ..agents.executor import (
    AuditExecutionResult,
    BoundedAuditAgent,
    BoundedStanceAgent,
)
from ..schemas import (
    AgentRole,
    AgentTrajectory,
    ClaimEvidenceLink,
    EvidenceScope,
    GovernanceBundle,
    StopReason,
)
from .fixed_workflow import FixedGovernanceState, run_fixed_governance_workflow


AuditAgentFactory = Callable[[Sequence[ClaimEvidenceLink]], BoundedAuditAgent]
ArbitratorRunner = Callable[..., object]


@dataclass(frozen=True)
class BoundedWorkflowResult:
    state: FixedGovernanceState
    trajectories: Mapping[AgentRole, AgentTrajectory]


def run_bounded_governance_workflow(
    bundle: GovernanceBundle,
    scope: EvidenceScope,
    novelty_agent: BoundedStanceAgent,
    falsifier_agent: BoundedStanceAgent,
    auditor_factory: AuditAgentFactory,
    arbitrator_runner: ArbitratorRunner | None = None,
) -> BoundedWorkflowResult:
    if novelty_agent.role is not AgentRole.NOVELTY_ADVOCATE:
        raise ValueError("novelty_agent role mismatch")
    if falsifier_agent.role is not AgentRole.EXISTING_POSITION_FALSIFIER:
        raise ValueError("falsifier_agent role mismatch")
    for agent in (novelty_agent, falsifier_agent):
        if agent.runtime.bundle.bundle_hash != bundle.bundle_hash:
            raise ValueError("Agent runtime bundle mismatch")
        if agent.runtime.scope != scope:
            raise ValueError("Agent runtime EvidenceScope mismatch")
    trajectories: dict[AgentRole, AgentTrajectory] = {}
    lock = Lock()

    def novelty_runner(current_bundle, current_scope):
        result = novelty_agent.run()
        with lock:
            trajectories[AgentRole.NOVELTY_ADVOCATE] = result.trajectory
        return result.opinion

    def falsifier_runner(current_bundle, current_scope):
        result = falsifier_agent.run()
        with lock:
            trajectories[AgentRole.EXISTING_POSITION_FALSIFIER] = result.trajectory
        return result.opinion

    def auditor_runner(current_bundle, current_scope, links):
        agent = auditor_factory(links)
        if agent.runtime.bundle.bundle_hash != bundle.bundle_hash or agent.runtime.scope != scope:
            raise ValueError("Auditor runtime boundary mismatch")
        result: AuditExecutionResult = agent.run()
        with lock:
            trajectories[AgentRole.EVIDENCE_AUDITOR] = result.trajectory
        if result.trajectory.stop_reason is not StopReason.FINISHED_SUFFICIENT:
            raise RuntimeError(f"AUDITOR_STOPPED:{result.trajectory.stop_reason.value}")
        return result.semantic_audits

    state = run_fixed_governance_workflow(
        bundle,
        scope,
        novelty_runner,
        falsifier_runner,
        auditor_runner,
        arbitrator_runner,
    )
    return BoundedWorkflowResult(state=state, trajectories=dict(trajectories))
