"""Versioned C1 role adapters over the mode-gated model gateway."""

from __future__ import annotations

import json
from typing import Any, Mapping, Sequence

from ..evidence.scope_builder import evidence_scope_hash
from ..model_gateway import GovernanceModelGateway, ModelTask
from ..schemas import (
    AgentRole,
    ArbitrationOpinion,
    ClaimEvidenceLink,
    ClaimSemanticAudit,
    ConflictReport,
    EvidenceAuditReport,
    EvidenceScope,
    GovernanceBundle,
    StanceOpinion,
)


NOVELTY_PROMPT_VERSION = "c1.novelty.v1"
FALSIFIER_PROMPT_VERSION = "c1.falsifier.v1"
AUDITOR_PROMPT_VERSION = "c1.auditor.v1"
ARBITRATOR_PROMPT_VERSION = "c1.arbitrator.v1"

NOVELTY_SYSTEM_PROMPT = (
    "你是新颖性主张角色。只能依据当前候选及其授权证据判断是否可能形成独立岗位；"
    "不得搜索、猜测或引用已有岗位字典。输出JSON对象，格式示例："
    '{"opinion_id":"N1","subject_id":"原subject_id","agent_role":"novelty_advocate",'
    '"branch_status":"COMPLETED","decision":"NEW_POSITION_CANDIDATE或DEFER",'
    '"target_position_id":null,"target_position_name":null,"claims":['
    '{"claim_id":"唯一ID","subject_id":"原subject_id","field":"required_skill或core_responsibility",'
    '"claim_text":"主张","evidence_ids":["授权evidence_id"]}],'
    '"rationale":"理由","limitations":[]}。claims只允许写入evidence_ids非空的证据主张；'
    "evidence_type=SKILL只能支持required_skill，不能支持core_responsibility；"
    "没有RESPONSIBILITY证据时不得生成职责主张。不得输出JSON以外内容。"
)
FALSIFIER_SYSTEM_PROMPT = (
    "你是已有岗位反证角色。主动检验候选是否属于已有岗位、技术方向、行业变体或标题膨胀；"
    "不得支持新岗位结论。输出JSON对象，decision只能为EXISTING_POSITION、"
    "DIRECTION_OR_VARIANT、TITLE_INFLATION或DEFER；前两种必须提供target_position_id或"
    "target_position_name，其余必须为null；claims逐条引用授权evidence_id，field只能使用"
    "required_skill、core_responsibility、job_name或scenario；agent_role固定为"
    "existing_position_falsifier，branch_status固定为COMPLETED。完整JSON格式示例："
    '{"opinion_id":"F1","subject_id":"原subject_id","agent_role":"existing_position_falsifier",'
    '"branch_status":"COMPLETED","decision":"DIRECTION_OR_VARIANT",'
    '"target_position_id":"baseline中的job_id或null","target_position_name":"岗位名或null",'
    '"claims":[{"claim_id":"唯一ID","subject_id":"原subject_id",'
    '"field":"required_skill","claim_text":"主张","evidence_ids":["授权evidence_id"]}],'
    '"rationale":"理由","limitations":[]}。键名必须完全一致，不得使用evidence_id或reason替代；'
    "claims只允许写入evidence_ids非空的证据主张；evidence_type=SKILL只能支持required_skill；"
    "已有岗位名称和边界比较来自baseline_candidates，应写入rationale，不得为它创建空evidence_ids的job_name主张。"
    "不得输出task_id，不得输出JSON以外内容。"
)
AUDITOR_SYSTEM_PROMPT = (
    "你是证据审计角色。只判断逐条主张与已验证证据是否蕴含，不参与新岗位立场判断；"
    "输出JSON对象，格式为{\"audits\":[{\"claim_id\":\"原claim_id\","
    "\"entailment_status\":\"SUPPORTED或PARTIAL或UNSUPPORTED\",\"limitations\":[]}]}；"
    "不得遗漏任何claim_id，不得新增claim_id，不得输出JSON以外内容。"
)
ARBITRATOR_SYSTEM_PROMPT = (
    "你是条件仲裁角色。仅在新颖性与已有岗位反证立场冲突、且证据审计已通过时运行；"
    "只能依赖审计报告中SUPPORTED的claim_id，不得补造新证据。输出JSON对象，包含"
    "opinion_id、subject_id、branch_status=COMPLETED、decision、target_position_id、"
    "target_position_name、relied_claim_ids、rationale、limitations；relied_claim_ids必须非空，"
    "且只能引用SUPPORTED的claim_id。不得输出JSON以外内容。"
)


def _strict_json_model(model, value: Mapping[str, Any]):
    return model.model_validate_json(json.dumps(value, ensure_ascii=False))


class FixedRoleGatewayAdapters:
    """Use separate gateways/caches for parallel roles and enforce role-specific views."""

    def __init__(
        self,
        novelty_gateway: GovernanceModelGateway,
        falsifier_gateway: GovernanceModelGateway,
        auditor_gateway: GovernanceModelGateway,
        mock_outputs: Mapping[str, Mapping[str, Any]] | None = None,
    ) -> None:
        self.novelty_gateway = novelty_gateway
        self.falsifier_gateway = falsifier_gateway
        self.auditor_gateway = auditor_gateway
        self.mock_outputs = mock_outputs or {}
        self.reports = []

    @staticmethod
    def _task(
        bundle: GovernanceBundle,
        scope: EvidenceScope,
        role: AgentRole,
        task_id: str,
        prompt_version: str,
        payload: dict[str, Any],
    ) -> ModelTask:
        return ModelTask(
            task_id=task_id,
            subject_id=bundle.subject_id,
            agent_role=role,
            bundle_hash=bundle.bundle_hash,
            evidence_scope_hash=evidence_scope_hash(scope),
            workflow_version=bundle.workflow_version,
            schema_version=bundle.schema_version,
            prompt_version=prompt_version,
            payload=payload,
        )

    def _run_one(
        self,
        gateway: GovernanceModelGateway,
        prompt: str,
        task: ModelTask,
    ) -> Mapping[str, Any]:
        report = gateway.run(
            prompt,
            [task],
            mock_outputs=self.mock_outputs,
        )
        self.reports.append(report)
        if report.api_called and gateway.mode.value != "shadow":
            raise RuntimeError("API_CALLED_OUTSIDE_SHADOW")
        if report.missing_task_ids or len(report.results) != 1:
            raise RuntimeError("ROLE_OUTPUT_MISSING")
        result = report.results[0].get("result")
        if not isinstance(result, Mapping):
            raise RuntimeError("ROLE_OUTPUT_NOT_OBJECT")
        return result

    def novelty_runner(
        self, bundle: GovernanceBundle, scope: EvidenceScope
    ) -> StanceOpinion:
        task = self._task(
            bundle,
            scope,
            AgentRole.NOVELTY_ADVOCATE,
            f"C1_NOVELTY_{bundle.subject_id}",
            NOVELTY_PROMPT_VERSION,
            {
                "subject_id": bundle.subject_id,
                "source_candidate": bundle.source_candidate,
                "source_support": bundle.source_support.model_dump(mode="json"),
                "allowed_evidence": [
                    row.model_dump(mode="json") for row in bundle.allowed_evidence
                ],
                "time_window": bundle.time_window.model_dump(mode="json"),
                "risk_flags": bundle.risk_flags,
                "formal_publication_allowed": False,
            },
        )
        result = self._run_one(self.novelty_gateway, NOVELTY_SYSTEM_PROMPT, task)
        opinion = _strict_json_model(StanceOpinion, result)
        if opinion.agent_role is not AgentRole.NOVELTY_ADVOCATE:
            raise ValueError("NOVELTY_OUTPUT_ROLE_MISMATCH")
        return opinion

    def falsifier_runner(
        self, bundle: GovernanceBundle, scope: EvidenceScope
    ) -> StanceOpinion:
        task = self._task(
            bundle,
            scope,
            AgentRole.EXISTING_POSITION_FALSIFIER,
            f"C1_FALSIFIER_{bundle.subject_id}",
            FALSIFIER_PROMPT_VERSION,
            {
                "subject_id": bundle.subject_id,
                "source_candidate": bundle.source_candidate,
                "source_support": bundle.source_support.model_dump(mode="json"),
                "baseline_candidates": bundle.baseline_candidates,
                "allowed_evidence": [
                    row.model_dump(mode="json") for row in bundle.allowed_evidence
                ],
                "time_window": bundle.time_window.model_dump(mode="json"),
                "risk_flags": bundle.risk_flags,
                "formal_publication_allowed": False,
            },
        )
        result = self._run_one(self.falsifier_gateway, FALSIFIER_SYSTEM_PROMPT, task)
        opinion = _strict_json_model(StanceOpinion, result)
        if opinion.agent_role is not AgentRole.EXISTING_POSITION_FALSIFIER:
            raise ValueError("FALSIFIER_OUTPUT_ROLE_MISMATCH")
        return opinion

    def auditor_runner(
        self,
        bundle: GovernanceBundle,
        scope: EvidenceScope,
        links: Sequence[ClaimEvidenceLink],
    ) -> Sequence[ClaimSemanticAudit]:
        task = self._task(
            bundle,
            scope,
            AgentRole.EVIDENCE_AUDITOR,
            f"C1_AUDITOR_{bundle.subject_id}",
            AUDITOR_PROMPT_VERSION,
            {
                "subject_id": bundle.subject_id,
                "claim_links": [link.model_dump(mode="json") for link in links],
                "allowed_evidence": [
                    row.model_dump(mode="json") for row in bundle.allowed_evidence
                ],
                "source_support": bundle.source_support.model_dump(mode="json"),
                "formal_publication_allowed": False,
            },
        )
        result = self._run_one(self.auditor_gateway, AUDITOR_SYSTEM_PROMPT, task)
        rows = result.get("audits")
        if not isinstance(rows, list):
            raise ValueError("AUDITOR_OUTPUT_REQUIRES_AUDITS_ARRAY")
        return [
            ClaimSemanticAudit.model_validate_json(json.dumps(row, ensure_ascii=False))
            for row in rows
        ]


class ConditionalArbitratorGatewayAdapter:
    """Connect the optional arbitrator to the same plan/mock/shadow/replay gateway."""

    def __init__(
        self,
        gateway: GovernanceModelGateway,
        mock_outputs: Mapping[str, Mapping[str, Any]] | None = None,
    ) -> None:
        self.gateway = gateway
        self.mock_outputs = mock_outputs or {}
        self.reports = []

    def arbitrator_runner(
        self,
        bundle: GovernanceBundle,
        scope: EvidenceScope,
        novelty: StanceOpinion,
        falsifier: StanceOpinion,
        audit: EvidenceAuditReport,
        conflict: ConflictReport,
    ) -> ArbitrationOpinion:
        task = FixedRoleGatewayAdapters._task(
            bundle,
            scope,
            AgentRole.ARBITRATOR,
            f"C1_ARBITRATOR_{bundle.subject_id}",
            ARBITRATOR_PROMPT_VERSION,
            {
                "subject_id": bundle.subject_id,
                "novelty_opinion": novelty.model_dump(mode="json"),
                "falsifier_opinion": falsifier.model_dump(mode="json"),
                "audit_report": audit.model_dump(mode="json"),
                "conflict_report": conflict.model_dump(mode="json"),
                "formal_publication_allowed": False,
            },
        )
        report = self.gateway.run(
            ARBITRATOR_SYSTEM_PROMPT,
            [task],
            mock_outputs=self.mock_outputs,
        )
        self.reports.append(report)
        if report.api_called and self.gateway.mode.value != "shadow":
            raise RuntimeError("API_CALLED_OUTSIDE_SHADOW")
        if report.missing_task_ids or len(report.results) != 1:
            raise RuntimeError("ARBITRATOR_OUTPUT_MISSING")
        result = report.results[0].get("result")
        if not isinstance(result, Mapping):
            raise RuntimeError("ARBITRATOR_OUTPUT_NOT_OBJECT")
        return _strict_json_model(ArbitrationOpinion, result)
