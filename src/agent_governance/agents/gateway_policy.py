"""Mode-gated C2 next-action policies over the existing model gateway."""

from __future__ import annotations

import json
from typing import Any, Callable, Mapping

from pydantic import Field, model_validator

from ..evidence.scope_builder import evidence_scope_hash
from ..model_gateway import GovernanceModelGateway, ModelTask
from ..schemas import (
    AgentAction,
    AgentActionType,
    AgentRole,
    AuditAgentStep,
    ClaimSemanticAudit,
    StanceAgentStep,
    StanceOpinion,
    StrictModel,
)
from ..tools.runtime import ROLE_TOOLS
from .executor import ACTIVE_ACTIONS, AgentPolicyContext


C2_POLICY_PROMPT_VERSION = "c2.next_action.v1"
C2_POLICY_SYSTEM_PROMPT = (
    "你是受限治理Agent的下一步策略。根据当前授权视图、历史动作和工具观察，"
    "每次只选择一个动作。只能使用allowed_tools中的只读工具；证据不足必须DEFER；"
    "不得写registry、正式字典或正式图谱。仅输出约定的紧凑JSON。"
)

TOOL_ARGUMENT_SCHEMAS = {
    "get_candidate_profile": {"subject_id": "string"},
    "get_skill_structure": {"subject_id": "string"},
    "get_cross_company_support": {"subject_id": "string"},
    "get_time_distribution": {"subject_id": "string"},
    "search_candidate_evidence": {
        "subject_id": "string",
        "evidence_type": "SKILL|RESPONSIBILITY|SCENARIO|RAW_JD_TEXT",
        "limit": "integer 1..20",
    },
    "get_evidence": {"evidence_id": "string"},
    "search_existing_positions": {
        "subject_id": "string",
        "title_terms": "string[]",
        "skill_terms": "string[]",
        "responsibility_terms": "string[]",
        "top_k": "integer 1..5",
    },
    "get_position_definition": {"position_id": "string"},
    "get_position_aliases": {"position_id": "string"},
    "get_position_boundary": {"position_id": "string"},
    "get_position_skill_profile": {"position_id": "string"},
    "compare_candidate_position": {"subject_id": "string", "position_id": "string"},
    "search_similar_reviewed_cases": {"subject_id": "string", "top_k": "integer 1..3"},
    "get_source_metadata": {"evidence_id": "string"},
    "get_duplicate_cluster": {"duplicate_cluster_id": "string"},
    "get_independent_support": {"subject_id": "string"},
}


class CompactStancePolicyOutput(StrictModel):
    action_type: AgentActionType
    rationale: str = Field(min_length=1)
    tool_name: str | None = None
    arguments: dict[str, Any] = Field(default_factory=dict)
    final_opinion: StanceOpinion | None = None

    @model_validator(mode="after")
    def valid_shape(self) -> "CompactStancePolicyOutput":
        active = self.action_type in ACTIVE_ACTIONS
        if active and (not self.tool_name or self.final_opinion is not None):
            raise ValueError("活动动作必须提供工具且不得提供最终意见")
        if not active and (self.tool_name or self.arguments or self.final_opinion is None):
            raise ValueError("终止动作必须只提供最终意见")
        return self


class CompactAuditPolicyOutput(StrictModel):
    action_type: AgentActionType
    rationale: str = Field(min_length=1)
    tool_name: str | None = None
    arguments: dict[str, Any] = Field(default_factory=dict)
    semantic_audits: list[ClaimSemanticAudit] | None = None

    @model_validator(mode="after")
    def valid_shape(self) -> "CompactAuditPolicyOutput":
        active = self.action_type in ACTIVE_ACTIONS
        if active and (not self.tool_name or self.semantic_audits is not None):
            raise ValueError("活动审计动作必须提供工具且不得提供最终审计")
        if not active and (self.tool_name or self.arguments or self.semantic_audits is None):
            raise ValueError("终止审计动作必须只提供语义审计")
        return self


class GatewayNextActionPolicy:
    """Translate compact model choices into boundary-complete executor steps."""

    def __init__(
        self,
        gateway: GovernanceModelGateway,
        mock_outputs: Mapping[str, Mapping[str, Any]] | None = None,
    ) -> None:
        self.gateway = gateway
        self.mock_outputs = mock_outputs or {}
        self.reports = []

    def _run(self, context: AgentPolicyContext) -> Mapping[str, Any]:
        bundle = context.runtime.bundle
        scope = context.runtime.scope
        task = ModelTask(
            task_id=(
                f"C2_{context.agent_role.value.upper()}_"
                f"{bundle.subject_id}_I{context.iteration}"
            ),
            subject_id=bundle.subject_id,
            agent_role=context.agent_role,
            bundle_hash=bundle.bundle_hash,
            evidence_scope_hash=evidence_scope_hash(scope),
            workflow_version=bundle.workflow_version,
            schema_version=bundle.schema_version,
            prompt_version=C2_POLICY_PROMPT_VERSION,
            payload={
                "subject_id": bundle.subject_id,
                "role": context.agent_role.value,
                "iteration": context.iteration,
                "max_iterations": context.max_iterations,
                "remaining_tool_calls": context.max_tool_calls - len(context.observations),
                "source_candidate": bundle.source_candidate,
                "source_support": bundle.source_support.model_dump(mode="json"),
                "baseline_candidates": (
                    bundle.baseline_candidates
                    if context.agent_role is AgentRole.EXISTING_POSITION_FALSIFIER
                    else []
                ),
                "allowed_tools": sorted(ROLE_TOOLS[context.agent_role]),
                "tool_argument_schemas": {
                    name: TOOL_ARGUMENT_SCHEMAS.get(name, {})
                    for name in sorted(ROLE_TOOLS[context.agent_role])
                },
                "prior_actions": [row.model_dump(mode="json") for row in context.actions],
                "observations": [row.model_dump(mode="json") for row in context.observations],
                "task_payload": [
                    row.model_dump(mode="json") if hasattr(row, "model_dump") else row
                    for row in (context.task_payload or [])
                ],
                "formal_publication_allowed": False,
            },
        )
        if context.agent_role is AgentRole.EVIDENCE_AUDITOR:
            contract = (
                "若继续取证，输出action_type/rationale/tool_name/arguments且不输出semantic_audits；"
                "action_type只能是READ、SEARCH、COMPARE或CHECK，不能填写工具名；"
                "若结束，action_type只能FINISH或DEFER，tool_name为null、arguments为空对象，"
                "semantic_audits必须逐个覆盖task_payload中的claim_id，并输出"
                "claim_id/entailment_status/limitations。"
            )
        else:
            allowed_decisions = (
                "NEW_POSITION_CANDIDATE或DEFER"
                if context.agent_role is AgentRole.NOVELTY_ADVOCATE
                else "EXISTING_POSITION、DIRECTION_OR_VARIANT、TITLE_INFLATION或DEFER"
            )
            contract = (
                "若继续调用工具，输出action_type/rationale/tool_name/arguments且不输出final_opinion；"
                "action_type只能是READ、SEARCH、COMPARE或CHECK，不能填写工具名；严格按tool_argument_schemas传参；"
                "若结束，action_type只能FINISH或DEFER，tool_name为null、arguments为空对象，"
                "final_opinion必须包含opinion_id/subject_id/agent_role/branch_status/decision/"
                "target_position_id/target_position_name/claims/rationale/limitations。"
                f"本角色decision只允许{allowed_decisions}；每条claim必须包含claim_id、subject_id、"
                "field、claim_text、evidence_ids，且只能引用已观察或初始授权证据。"
                "final_opinion.branch_status只能是COMPLETED；agent_role必须原样复制payload中的role。"
            )
        report = self.gateway.run(
            C2_POLICY_SYSTEM_PROMPT + contract, [task], mock_outputs=self.mock_outputs
        )
        self.reports.append(report)
        if report.api_called and self.gateway.mode.value != "shadow":
            raise RuntimeError("API_CALLED_OUTSIDE_SHADOW")
        if report.missing_task_ids or len(report.results) != 1:
            raise RuntimeError("C2_POLICY_OUTPUT_MISSING")
        result = report.results[0].get("result")
        if not isinstance(result, Mapping):
            raise RuntimeError("C2_POLICY_OUTPUT_NOT_OBJECT")
        return result

    @staticmethod
    def _action(
        context: AgentPolicyContext,
        action_type: AgentActionType,
        rationale: str,
        tool_name: str | None,
        arguments: dict[str, Any],
    ) -> AgentAction:
        call = context.make_tool_call(tool_name, arguments) if tool_name else None
        return AgentAction(
            action_type=action_type,
            rationale=rationale,
            tool_call=call,
        )

    def stance_policy(self, context: AgentPolicyContext) -> StanceAgentStep:
        if context.agent_role not in {
            AgentRole.NOVELTY_ADVOCATE,
            AgentRole.EXISTING_POSITION_FALSIFIER,
        }:
            raise ValueError("STANCE_POLICY_ROLE_MISMATCH")
        raw = dict(self._run(context))
        tool_name = raw.get("tool_name")
        if raw.get("action_type") == tool_name and tool_name:
            raw["action_type"] = (
                "COMPARE" if str(tool_name).startswith("compare_")
                else "SEARCH" if str(tool_name).startswith("search_")
                else "READ"
            )
        arguments = raw.get("arguments")
        if tool_name == "get_evidence" and isinstance(arguments, dict):
            evidence_ids = arguments.pop("evidence_ids", None)
            if evidence_ids and not arguments.get("evidence_id"):
                arguments["evidence_id"] = evidence_ids[0]
        final = raw.get("final_opinion")
        if isinstance(final, dict) and str(final.get("branch_status")).lower() in {"deferred", "complete", "completed"}:
            final["branch_status"] = "COMPLETED"
        if isinstance(final, dict) and final.get("decision") not in {
            "EXISTING_POSITION",
            "DIRECTION_OR_VARIANT",
        }:
            final["target_position_id"] = None
            final["target_position_name"] = None
        output = CompactStancePolicyOutput.model_validate_json(
            json.dumps(raw, ensure_ascii=False)
        )
        if output.tool_name and output.tool_name not in ROLE_TOOLS[context.agent_role]:
            raise ValueError("POLICY_SELECTED_FORBIDDEN_TOOL")
        return StanceAgentStep(
            action=self._action(
                context,
                output.action_type,
                output.rationale,
                output.tool_name,
                output.arguments,
            ),
            final_opinion=output.final_opinion,
        )

    def audit_policy(self, context: AgentPolicyContext) -> AuditAgentStep:
        if context.agent_role is not AgentRole.EVIDENCE_AUDITOR:
            raise ValueError("AUDIT_POLICY_ROLE_MISMATCH")
        raw = dict(self._run(context))
        tool_name = raw.get("tool_name")
        if raw.get("action_type") == tool_name and tool_name:
            raw["action_type"] = "CHECK"
        arguments = raw.get("arguments")
        if tool_name == "get_evidence" and isinstance(arguments, dict):
            evidence_ids = arguments.pop("evidence_ids", None)
            if evidence_ids and not arguments.get("evidence_id"):
                arguments["evidence_id"] = evidence_ids[0]
        audits = raw.get("semantic_audits")
        if isinstance(audits, list):
            for audit in audits:
                if not isinstance(audit, dict):
                    continue
                if audit.get("entailment_status") == "NOT_AUDITED":
                    audit["entailment_status"] = "UNSUPPORTED"
                if isinstance(audit.get("limitations"), str):
                    audit["limitations"] = [audit["limitations"]]
        output = CompactAuditPolicyOutput.model_validate_json(
            json.dumps(raw, ensure_ascii=False)
        )
        if output.tool_name and output.tool_name not in ROLE_TOOLS[context.agent_role]:
            raise ValueError("POLICY_SELECTED_FORBIDDEN_TOOL")
        return AuditAgentStep(
            action=self._action(
                context,
                output.action_type,
                output.rationale,
                output.tool_name,
                output.arguments,
            ),
            semantic_audits=output.semantic_audits,
        )


class EvolvedFalsifierPolicy:
    """Apply whitelist-only Genome requirements before delegating to the model policy."""

    def __init__(
        self,
        base_policy: GatewayNextActionPolicy,
        *,
        search_top_k: int,
        reviewed_case_top_k: int,
        mandatory_boundary_check: bool,
    ) -> None:
        self.base_policy = base_policy
        self.search_top_k = search_top_k
        self.reviewed_case_top_k = reviewed_case_top_k
        self.mandatory_boundary_check = mandatory_boundary_check

    @property
    def reports(self):
        return self.base_policy.reports

    @staticmethod
    def _active(context: AgentPolicyContext, action_type: AgentActionType, tool: str, arguments: dict[str, Any], rationale: str) -> StanceAgentStep:
        return StanceAgentStep(action=AgentAction(
            action_type=action_type,
            rationale=rationale,
            tool_call=context.make_tool_call(tool, arguments),
        ))

    def stance_policy(self, context: AgentPolicyContext) -> StanceAgentStep:
        if context.agent_role is not AgentRole.EXISTING_POSITION_FALSIFIER:
            raise ValueError("EVOLVED_POLICY_REQUIRES_FALSIFIER")
        observed_tools = [row.tool_name for row in context.observations]
        subject_id = context.runtime.bundle.subject_id
        if self.reviewed_case_top_k > 0 and "search_similar_reviewed_cases" not in observed_tools:
            return self._active(
                context,
                AgentActionType.SEARCH,
                "search_similar_reviewed_cases",
                {"subject_id": subject_id, "top_k": self.reviewed_case_top_k},
                "Challenger策略要求先检索已审核相似错误案例",
            )
        if self.mandatory_boundary_check and "search_existing_positions" not in observed_tools:
            candidate = context.runtime.bundle.source_candidate
            return self._active(
                context,
                AgentActionType.SEARCH,
                "search_existing_positions",
                {
                    "subject_id": subject_id,
                    "title_terms": [str(candidate.get("tentative_name") or "")],
                    "skill_terms": [str(value) for value in candidate.get("required_skills") or []],
                    "responsibility_terms": [str(value) for value in candidate.get("core_responsibilities") or []],
                    "top_k": self.search_top_k,
                },
                "Challenger策略要求检索已有岗位基线",
            )
        if self.mandatory_boundary_check and "get_position_boundary" not in observed_tools:
            position_id = None
            for observation in reversed(context.observations):
                if observation.tool_name != "search_similar_reviewed_cases" or not isinstance(observation.result, dict):
                    continue
                cases = observation.result.get("cases")
                if isinstance(cases, list) and cases and cases[0].get("target_position_id"):
                    position_id = cases[0]["target_position_id"]
                    break
            for observation in reversed(context.observations):
                if position_id:
                    break
                if observation.tool_name == "search_existing_positions" and isinstance(observation.result, list) and observation.result:
                    position_id = observation.result[0].get("position_id")
                    break
            if position_id:
                return self._active(
                    context,
                    AgentActionType.READ,
                    "get_position_boundary",
                    {"position_id": str(position_id)},
                    "Challenger策略要求读取最高相似岗位边界",
                )
        return self.base_policy.stance_policy(context)
