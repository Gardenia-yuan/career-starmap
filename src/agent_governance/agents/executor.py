"""Deterministic safety loop around policy-selected governance Agent actions."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Sequence

from ..evidence.scope_builder import evidence_scope_hash
from ..schemas import (
    AgentAction,
    AgentActionType,
    AgentRole,
    AgentTrajectory,
    AuditAgentStep,
    BranchStatus,
    ClaimEvidenceLink,
    ClaimSemanticAudit,
    GovernanceDecision,
    StanceAgentStep,
    StanceOpinion,
    StopReason,
    ToolCall,
    ToolObservation,
    ToolStatus,
)
from ..tools.runtime import TOOL_VERSION, ToolRuntime


ACTIVE_ACTIONS = {
    AgentActionType.READ,
    AgentActionType.SEARCH,
    AgentActionType.COMPARE,
    AgentActionType.CHECK,
}


@dataclass(frozen=True)
class AgentPolicyContext:
    runtime: ToolRuntime
    agent_role: AgentRole
    iteration: int
    max_iterations: int
    max_tool_calls: int
    actions: tuple[AgentAction, ...]
    observations: tuple[ToolObservation, ...]
    task_payload: Any = None

    def make_tool_call(self, tool_name: str, arguments: dict[str, Any]) -> ToolCall:
        bundle = self.runtime.bundle
        return ToolCall(
            call_id=(
                f"{self.agent_role.value}:{bundle.subject_id}:"
                f"{self.iteration}:{len(self.observations) + 1}:{tool_name}"
            ),
            subject_id=bundle.subject_id,
            agent_role=self.agent_role,
            iteration=self.iteration,
            tool_name=tool_name,
            tool_version=TOOL_VERSION,
            arguments=arguments,
            bundle_hash=bundle.bundle_hash,
            evidence_scope_hash=evidence_scope_hash(self.runtime.scope),
            workflow_version=bundle.workflow_version,
            schema_version=bundle.schema_version,
        )


@dataclass(frozen=True)
class StanceExecutionResult:
    opinion: StanceOpinion
    trajectory: AgentTrajectory


@dataclass(frozen=True)
class AuditExecutionResult:
    semantic_audits: tuple[ClaimSemanticAudit, ...]
    trajectory: AgentTrajectory


StancePolicy = Callable[[AgentPolicyContext], StanceAgentStep]
AuditPolicy = Callable[[AgentPolicyContext], AuditAgentStep]


def _trajectory(
    role: AgentRole,
    subject_id: str,
    actions: Sequence[AgentAction],
    observations: Sequence[ToolObservation],
    stop_reason: StopReason,
) -> AgentTrajectory:
    return AgentTrajectory(
        trajectory_id=f"TRAJ_{role.value}_{subject_id}",
        subject_id=subject_id,
        agent_role=role,
        actions=list(actions),
        observations=list(observations),
        stop_reason=stop_reason,
        iteration_count=len(actions),
        tool_call_count=sum(action.tool_call is not None for action in actions),
    )


def _defer_opinion(role: AgentRole, subject_id: str, reason: str, failed: bool) -> StanceOpinion:
    return StanceOpinion(
        opinion_id=f"AUTO_DEFER_{role.value}_{subject_id}",
        subject_id=subject_id,
        agent_role=role,
        branch_status=BranchStatus.FAILED if failed else BranchStatus.COMPLETED,
        decision=GovernanceDecision.DEFER,
        claims=[],
        rationale=reason,
        limitations=[reason],
    )


def _defer_reason(observations: Sequence[ToolObservation]) -> StopReason:
    if observations and observations[-1].status is ToolStatus.UNAVAILABLE:
        return StopReason.DEFER_TOOL_UNAVAILABLE
    return StopReason.DEFER_INSUFFICIENT_EVIDENCE


class BoundedStanceAgent:
    def __init__(
        self,
        role: AgentRole,
        runtime: ToolRuntime,
        policy: StancePolicy,
        max_iterations: int,
        max_tool_calls: int,
    ) -> None:
        if role not in {
            AgentRole.NOVELTY_ADVOCATE,
            AgentRole.EXISTING_POSITION_FALSIFIER,
        }:
            raise ValueError("BoundedStanceAgent only supports stance roles")
        if max_iterations < 1 or max_tool_calls < 0:
            raise ValueError("Agent limits must be non-negative and include at least one iteration")
        self.role = role
        self.runtime = runtime
        self.policy = policy
        self.max_iterations = max_iterations
        self.max_tool_calls = max_tool_calls

    def run(self) -> StanceExecutionResult:
        actions: list[AgentAction] = []
        observations: list[ToolObservation] = []
        subject_id = self.runtime.bundle.subject_id
        try:
            for iteration in range(1, self.max_iterations + 1):
                context = AgentPolicyContext(
                    runtime=self.runtime,
                    agent_role=self.role,
                    iteration=iteration,
                    max_iterations=self.max_iterations,
                    max_tool_calls=self.max_tool_calls,
                    actions=tuple(actions),
                    observations=tuple(observations),
                )
                step = self.policy(context)
                action = step.action
                if action.action_type in ACTIVE_ACTIONS:
                    if len(observations) >= self.max_tool_calls:
                        opinion = _defer_opinion(
                            self.role, subject_id, "DEFER_BUDGET_EXHAUSTED", failed=False
                        )
                        return StanceExecutionResult(
                            opinion,
                            _trajectory(
                                self.role,
                                subject_id,
                                actions,
                                observations,
                                StopReason.DEFER_BUDGET_EXHAUSTED,
                            ),
                        )
                    call = action.tool_call
                    if call is None or call.agent_role is not self.role or call.iteration != iteration:
                        raise ValueError("POLICY_TOOL_CALL_CONTEXT_MISMATCH")
                    actions.append(action)
                    observation = self.runtime.execute(call)
                    observations.append(observation)
                    if observation.status in {ToolStatus.DENIED, ToolStatus.ERROR}:
                        opinion = _defer_opinion(
                            self.role, subject_id, "AGENT_BRANCH_FAILED", failed=True
                        )
                        return StanceExecutionResult(
                            opinion,
                            _trajectory(
                                self.role,
                                subject_id,
                                actions,
                                observations,
                                StopReason.AGENT_BRANCH_FAILED,
                            ),
                        )
                    continue
                actions.append(action)
                opinion = step.final_opinion
                if opinion is None:
                    raise ValueError("TERMINAL_STANCE_OUTPUT_MISSING")
                if opinion.subject_id != subject_id or opinion.agent_role is not self.role:
                    raise ValueError("TERMINAL_STANCE_OUTPUT_CONTEXT_MISMATCH")
                reason = (
                    StopReason.FINISHED_SUFFICIENT
                    if action.action_type is AgentActionType.FINISH
                    else _defer_reason(observations)
                )
                return StanceExecutionResult(
                    opinion,
                    _trajectory(self.role, subject_id, actions, observations, reason),
                )
        except Exception as exc:
            opinion = _defer_opinion(
                self.role, subject_id, f"AGENT_BRANCH_FAILED:{type(exc).__name__}", failed=True
            )
            return StanceExecutionResult(
                opinion,
                _trajectory(
                    self.role,
                    subject_id,
                    actions,
                    observations,
                    StopReason.AGENT_BRANCH_FAILED,
                ),
            )
        opinion = _defer_opinion(
            self.role, subject_id, "DEFER_ITERATION_LIMIT", failed=False
        )
        return StanceExecutionResult(
            opinion,
            _trajectory(
                self.role,
                subject_id,
                actions,
                observations,
                StopReason.DEFER_ITERATION_LIMIT,
            ),
        )


class BoundedAuditAgent:
    def __init__(
        self,
        runtime: ToolRuntime,
        policy: AuditPolicy,
        validated_links: Sequence[ClaimEvidenceLink],
        max_iterations: int = 4,
        max_tool_calls: int = 4,
    ) -> None:
        if max_iterations < 1 or max_tool_calls < 0:
            raise ValueError("Agent limits must be non-negative and include at least one iteration")
        self.runtime = runtime
        self.policy = policy
        self.validated_links = tuple(validated_links)
        self.max_iterations = max_iterations
        self.max_tool_calls = max_tool_calls

    def run(self) -> AuditExecutionResult:
        role = AgentRole.EVIDENCE_AUDITOR
        actions: list[AgentAction] = []
        observations: list[ToolObservation] = []
        subject_id = self.runtime.bundle.subject_id
        stop_reason = StopReason.DEFER_ITERATION_LIMIT
        audits: tuple[ClaimSemanticAudit, ...] = ()
        try:
            for iteration in range(1, self.max_iterations + 1):
                context = AgentPolicyContext(
                    runtime=self.runtime,
                    agent_role=role,
                    iteration=iteration,
                    max_iterations=self.max_iterations,
                    max_tool_calls=self.max_tool_calls,
                    actions=tuple(actions),
                    observations=tuple(observations),
                    task_payload=self.validated_links,
                )
                step = self.policy(context)
                action = step.action
                if action.action_type in ACTIVE_ACTIONS:
                    if len(observations) >= self.max_tool_calls:
                        stop_reason = StopReason.DEFER_BUDGET_EXHAUSTED
                        break
                    call = action.tool_call
                    if call is None or call.agent_role is not role or call.iteration != iteration:
                        raise ValueError("POLICY_TOOL_CALL_CONTEXT_MISMATCH")
                    actions.append(action)
                    observation = self.runtime.execute(call)
                    observations.append(observation)
                    if observation.status in {ToolStatus.DENIED, ToolStatus.ERROR}:
                        stop_reason = StopReason.AGENT_BRANCH_FAILED
                        break
                    continue
                actions.append(action)
                if step.semantic_audits is None:
                    raise ValueError("TERMINAL_AUDIT_OUTPUT_MISSING")
                audits = tuple(step.semantic_audits)
                stop_reason = (
                    StopReason.FINISHED_SUFFICIENT
                    if action.action_type is AgentActionType.FINISH
                    else _defer_reason(observations)
                )
                break
        except Exception:
            stop_reason = StopReason.AGENT_BRANCH_FAILED
            audits = ()
        return AuditExecutionResult(
            semantic_audits=audits,
            trajectory=_trajectory(role, subject_id, actions, observations, stop_reason),
        )

