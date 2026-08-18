"""Strict Stage-B contracts for evidence-governed candidate processing."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class TaskType(str, Enum):
    NEW_JOB = "new_job"
    ABILITY_CHANGE = "ability_change"


class EvidenceType(str, Enum):
    SKILL = "SKILL"
    RESPONSIBILITY = "RESPONSIBILITY"
    SCENARIO = "SCENARIO"
    RAW_JD_TITLE = "RAW_JD_TITLE"
    RAW_JD_TEXT = "RAW_JD_TEXT"


class SupportLevel(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class CopyRisk(str, Enum):
    LOW = "LOW"
    MEDIUM = "MEDIUM"
    HIGH = "HIGH"


class DeterministicStatus(str, Enum):
    VALID = "VALID"
    INVALID = "INVALID"


class EntailmentStatus(str, Enum):
    NOT_AUDITED = "NOT_AUDITED"
    SUPPORTED = "SUPPORTED"
    PARTIAL = "PARTIAL"
    UNSUPPORTED = "UNSUPPORTED"


class DatasetRole(str, Enum):
    DEVELOPMENT = "development"
    PRODUCTION = "production"
    SYNTHETIC = "synthetic"


class AgentRole(str, Enum):
    NOVELTY_ADVOCATE = "novelty_advocate"
    EXISTING_POSITION_FALSIFIER = "existing_position_falsifier"
    EVIDENCE_AUDITOR = "evidence_auditor"
    ARBITRATOR = "arbitrator"
    ABILITY_INTERPRETER = "ability_interpreter"
    TEMPORAL_AUDITOR = "temporal_auditor"


class AgentActionType(str, Enum):
    READ = "READ"
    SEARCH = "SEARCH"
    COMPARE = "COMPARE"
    CHECK = "CHECK"
    FINISH = "FINISH"
    DEFER = "DEFER"


class StopReason(str, Enum):
    FINISHED_SUFFICIENT = "FINISHED_SUFFICIENT"
    DEFER_INSUFFICIENT_EVIDENCE = "DEFER_INSUFFICIENT_EVIDENCE"
    DEFER_TOOL_UNAVAILABLE = "DEFER_TOOL_UNAVAILABLE"
    DEFER_BUDGET_EXHAUSTED = "DEFER_BUDGET_EXHAUSTED"
    DEFER_ITERATION_LIMIT = "DEFER_ITERATION_LIMIT"
    AGENT_BRANCH_FAILED = "AGENT_BRANCH_FAILED"


class ToolStatus(str, Enum):
    OK = "OK"
    NOT_FOUND = "NOT_FOUND"
    UNAVAILABLE = "UNAVAILABLE"
    DENIED = "DENIED"
    ERROR = "ERROR"


class BranchStatus(str, Enum):
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"


class GovernanceDecision(str, Enum):
    NEW_POSITION_CANDIDATE = "NEW_POSITION_CANDIDATE"
    EXISTING_POSITION = "EXISTING_POSITION"
    DIRECTION_OR_VARIANT = "DIRECTION_OR_VARIANT"
    TITLE_INFLATION = "TITLE_INFLATION"
    DEFER = "DEFER"


class ConflictType(str, Enum):
    BRANCH_FAILURE = "BRANCH_FAILURE"
    EVIDENCE_VIOLATION = "EVIDENCE_VIOLATION"
    AUDIT_INCOMPLETE = "AUDIT_INCOMPLETE"
    STANCE_DISAGREEMENT = "STANCE_DISAGREEMENT"
    TARGET_MISSING = "TARGET_MISSING"


class ReviewStatus(str, Enum):
    PENDING = "PENDING"
    NEEDS_EVIDENCE = "NEEDS_EVIDENCE"
    APPROVED = "APPROVED"
    REJECTED = "REJECTED"
    EDITED = "EDITED"


class ReviewAction(str, Enum):
    APPROVE = "APPROVE"
    REJECT = "REJECT"
    EDIT = "EDIT"
    REQUEST_MORE_EVIDENCE = "REQUEST_MORE_EVIDENCE"


class ReviewErrorType(str, Enum):
    NO_ERROR = "NO_ERROR"
    OVER_CREATE_NEW = "OVER_CREATE_NEW"
    MISS_NEW = "MISS_NEW"
    UPDATE_AS_NEW = "UPDATE_AS_NEW"
    DIRECTION_AS_NEW = "DIRECTION_AS_NEW"
    EVIDENCE_INSUFFICIENT = "EVIDENCE_INSUFFICIENT"
    SOURCE_CONCENTRATED = "SOURCE_CONCENTRATED"
    BOUNDARY_CHECK_MISSING = "BOUNDARY_CHECK_MISSING"
    TOOL_RETRIEVAL_INSUFFICIENT = "TOOL_RETRIEVAL_INSUFFICIENT"
    MULTI_CAUSE = "MULTI_CAUSE"
    UNKNOWN = "UNKNOWN"
    OVER_CREATED_POSITION = "OVER_CREATED_POSITION"
    MISSED_EXISTING_POSITION = "MISSED_EXISTING_POSITION"
    TECH_SPECIALIZATION_AS_POSITION = "TECH_SPECIALIZATION_AS_POSITION"
    DOMAIN_VARIANT_AS_POSITION = "DOMAIN_VARIANT_AS_POSITION"
    TITLE_INFLATION = "TITLE_INFLATION"
    UNSUPPORTED_DEFINITION = "UNSUPPORTED_DEFINITION"
    SOURCE_BIAS = "SOURCE_BIAS"
    TIME_WINDOW_OVERCLAIM = "TIME_WINDOW_OVERCLAIM"
    EVIDENCE_VIOLATION = "EVIDENCE_VIOLATION"


class EvidenceRecord(StrictModel):
    evidence_id: str = Field(min_length=1)
    candidate_id: str | None = None
    change_id: str | None = None
    jd_id: str = Field(min_length=1)
    source_names: list[str] = Field(default_factory=list)
    source_locators: list[str] = Field(default_factory=list)
    company_id: str | None = None
    published_at: str | None = None
    year: int | None = None
    evidence_type: EvidenceType
    evidence_text: str = Field(min_length=1)
    standard_item: str | None = None
    extraction_confidence: float | None = Field(default=None, ge=0, le=1)
    duplicate_cluster_id: str = Field(min_length=1)
    content_hash: str | None = None
    source_quality_flags: list[str] = Field(default_factory=list)
    raw_job_title: str | None = None

    @model_validator(mode="after")
    def exactly_one_subject(self) -> "EvidenceRecord":
        if bool(self.candidate_id) == bool(self.change_id):
            raise ValueError("EvidenceRecord必须且只能设置candidate_id或change_id")
        return self

    @property
    def subject_id(self) -> str:
        return str(self.candidate_id or self.change_id)


class SourceSupportVector(StrictModel):
    raw_jd_count: int = Field(ge=0)
    deduplicated_cluster_count: int = Field(ge=0)
    independent_company_count: int = Field(ge=0)
    independent_source_count: int = Field(ge=0)
    earliest_year: int | None = None
    latest_year: int | None = None
    time_span_years: int = Field(ge=0)
    source_concentration: float = Field(ge=0, le=1)
    copy_risk: CopyRisk
    effective_support_level: SupportLevel
    limitations: list[str] = Field(default_factory=list)


class TimeWindow(StrictModel):
    start_year: int | None = None
    end_year: int | None = None
    partial_year: bool = False
    baseline_years: list[int] = Field(default_factory=list)

    @model_validator(mode="after")
    def valid_order(self) -> "TimeWindow":
        if self.start_year is not None and self.end_year is not None and self.start_year > self.end_year:
            raise ValueError("时间窗口起始年份不能晚于结束年份")
        return self


class EvidenceScope(StrictModel):
    scope_id: str = Field(min_length=1)
    subject_id: str = Field(min_length=1)
    task_type: TaskType
    authorized_jd_ids: list[str]
    allowed_evidence_types: list[EvidenceType]
    time_window: TimeWindow
    dataset_role: DatasetRole
    upstream_manifest_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    evidence_catalog_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    max_records_per_call: int = Field(default=5, ge=1, le=20)
    max_total_records: int = Field(default=20, ge=1, le=100)
    allow_raw_jd_title: bool = True
    allow_raw_jd_text: bool = True

    @model_validator(mode="after")
    def validate_scope(self) -> "EvidenceScope":
        if len(set(self.authorized_jd_ids)) != len(self.authorized_jd_ids):
            raise ValueError("authorized_jd_ids不得重复")
        if self.max_records_per_call > self.max_total_records:
            raise ValueError("单次返回上限不能超过累计返回上限")
        if not self.allowed_evidence_types:
            raise ValueError("EvidenceScope必须允许至少一种证据类型")
        return self


class GovernanceBundle(StrictModel):
    bundle_id: str = Field(min_length=1)
    schema_version: str = Field(min_length=1)
    workflow_version: str = Field(min_length=1)
    task_type: TaskType
    subject_id: str = Field(min_length=1)
    source_candidate: dict[str, Any]
    current_rule_classification: str
    source_support: SourceSupportVector
    baseline_candidates: list[dict[str, Any]] = Field(default_factory=list)
    allowed_evidence: list[EvidenceRecord]
    time_window: TimeWindow
    locked_fields: list[str] = Field(default_factory=list)
    risk_flags: list[str] = Field(default_factory=list)
    input_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    config_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    bundle_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    formal_publication_allowed: Literal[False] = False

    @model_validator(mode="after")
    def evidence_belongs_to_subject(self) -> "GovernanceBundle":
        foreign = [row.evidence_id for row in self.allowed_evidence if row.subject_id != self.subject_id]
        if foreign:
            raise ValueError(f"证据不属于当前subject：{foreign}")
        return self


class ClaimInput(StrictModel):
    claim_id: str = Field(min_length=1)
    subject_id: str = Field(min_length=1)
    field: str = Field(min_length=1)
    claim_text: str = Field(min_length=1)
    evidence_ids: list[str]


class StanceOpinion(StrictModel):
    opinion_id: str = Field(min_length=1)
    subject_id: str = Field(min_length=1)
    agent_role: AgentRole
    branch_status: BranchStatus
    decision: GovernanceDecision
    target_position_id: str | None = None
    target_position_name: str | None = None
    claims: list[ClaimInput] = Field(default_factory=list, max_length=20)
    rationale: str = Field(min_length=1)
    limitations: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_stance_contract(self) -> "StanceOpinion":
        allowed = {
            AgentRole.NOVELTY_ADVOCATE: {
                GovernanceDecision.NEW_POSITION_CANDIDATE,
                GovernanceDecision.DEFER,
            },
            AgentRole.EXISTING_POSITION_FALSIFIER: {
                GovernanceDecision.EXISTING_POSITION,
                GovernanceDecision.DIRECTION_OR_VARIANT,
                GovernanceDecision.TITLE_INFLATION,
                GovernanceDecision.DEFER,
            },
        }
        if self.agent_role not in allowed:
            raise ValueError("C1立场意见只允许Novelty或Falsifier角色")
        if self.decision not in allowed[self.agent_role]:
            raise ValueError("角色输出了不允许的治理决策")
        if self.branch_status is BranchStatus.FAILED:
            if self.decision is not GovernanceDecision.DEFER or self.claims:
                raise ValueError("失败分支必须DEFER且不得产生主张")
        needs_target = self.decision in {
            GovernanceDecision.EXISTING_POSITION,
            GovernanceDecision.DIRECTION_OR_VARIANT,
        }
        if needs_target and not (self.target_position_id or self.target_position_name):
            raise ValueError("已有岗位或方向变体判断必须提供目标岗位")
        if not needs_target and (self.target_position_id or self.target_position_name):
            raise ValueError("该治理决策不得携带目标岗位")
        claim_ids = [claim.claim_id for claim in self.claims]
        if len(set(claim_ids)) != len(claim_ids):
            raise ValueError("同一意见中的claim_id不得重复")
        if any(claim.subject_id != self.subject_id for claim in self.claims):
            raise ValueError("意见主张必须属于同一subject")
        return self


class ClaimSemanticAudit(StrictModel):
    claim_id: str = Field(min_length=1)
    entailment_status: EntailmentStatus
    limitations: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def final_audit_cannot_be_pending(self) -> "ClaimSemanticAudit":
        if self.entailment_status is EntailmentStatus.NOT_AUDITED:
            raise ValueError("Evidence Auditor输出不得把已处理主张标为NOT_AUDITED")
        return self


class ClaimEvidenceLink(StrictModel):
    claim_id: str
    subject_id: str
    field: str
    claim_text: str
    evidence_ids: list[str]
    deterministic_status: DeterministicStatus
    entailment_status: EntailmentStatus = EntailmentStatus.NOT_AUDITED
    supporting_company_count: int = Field(ge=0)
    supporting_source_count: int = Field(ge=0)
    limitations: list[str] = Field(default_factory=list)
    validation_errors: list[str] = Field(default_factory=list)


class EvidenceAuditReport(StrictModel):
    subject_id: str = Field(min_length=1)
    branch_status: BranchStatus
    links: list[ClaimEvidenceLink] = Field(default_factory=list, max_length=40)
    limitations: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_audit_links(self) -> "EvidenceAuditReport":
        if any(link.subject_id != self.subject_id for link in self.links):
            raise ValueError("审计链接必须属于同一subject")
        ids = [link.claim_id for link in self.links]
        if len(set(ids)) != len(ids):
            raise ValueError("审计报告中的claim_id不得重复")
        return self


class ConflictReport(StrictModel):
    subject_id: str = Field(min_length=1)
    conflict_types: list[ConflictType] = Field(default_factory=list)
    requires_arbitrator: bool
    requires_human_review: Literal[True] = True
    reasons: list[str] = Field(default_factory=list)


class ArbitrationOpinion(StrictModel):
    opinion_id: str = Field(min_length=1)
    subject_id: str = Field(min_length=1)
    branch_status: BranchStatus
    decision: GovernanceDecision
    target_position_id: str | None = None
    target_position_name: str | None = None
    relied_claim_ids: list[str] = Field(default_factory=list, max_length=20)
    rationale: str = Field(min_length=1)
    limitations: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_arbitration_contract(self) -> "ArbitrationOpinion":
        if self.branch_status is BranchStatus.FAILED:
            if self.decision is not GovernanceDecision.DEFER or self.relied_claim_ids:
                raise ValueError("失败仲裁必须DEFER且不得依赖主张")
        needs_target = self.decision in {
            GovernanceDecision.EXISTING_POSITION,
            GovernanceDecision.DIRECTION_OR_VARIANT,
        }
        if needs_target and not (self.target_position_id or self.target_position_name):
            raise ValueError("仲裁为已有岗位或方向变体时必须提供目标岗位")
        if not needs_target and (self.target_position_id or self.target_position_name):
            raise ValueError("该仲裁决策不得携带目标岗位")
        if len(set(self.relied_claim_ids)) != len(self.relied_claim_ids):
            raise ValueError("仲裁依赖的claim_id不得重复")
        return self


class GovernanceCandidateDecision(StrictModel):
    subject_id: str = Field(min_length=1)
    decision: GovernanceDecision
    target_position_id: str | None = None
    target_position_name: str | None = None
    requires_arbitrator: bool
    requires_human_review: Literal[True] = True
    reasons: list[str] = Field(default_factory=list)
    formal_publication_allowed: Literal[False] = False

    @model_validator(mode="after")
    def validate_final_target(self) -> "GovernanceCandidateDecision":
        needs_target = self.decision in {
            GovernanceDecision.EXISTING_POSITION,
            GovernanceDecision.DIRECTION_OR_VARIANT,
        }
        if needs_target and not (self.target_position_id or self.target_position_name):
            raise ValueError("最终已有岗位或方向变体判断必须提供目标岗位")
        if not needs_target and (self.target_position_id or self.target_position_name):
            raise ValueError("该最终决策不得携带目标岗位")
        return self


class HumanReviewItem(StrictModel):
    review_id: str = Field(min_length=1)
    thread_id: str = Field(min_length=1)
    subject_id: str = Field(min_length=1)
    dataset_role: DatasetRole
    bundle_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    evidence_scope_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    workflow_version: str = Field(min_length=1)
    candidate_snapshot: dict[str, Any]
    decision: GovernanceCandidateDecision
    conflict: ConflictReport
    audit_report: EvidenceAuditReport
    agent_trajectories: list[AgentTrajectory] = Field(default_factory=list)
    status: Literal[ReviewStatus.PENDING] = ReviewStatus.PENDING
    created_at: datetime
    formal_publication_allowed: Literal[False] = False

    @model_validator(mode="after")
    def review_subjects_match(self) -> "HumanReviewItem":
        if self.decision.subject_id != self.subject_id:
            raise ValueError("审核项decision subject不一致")
        if self.conflict.subject_id != self.subject_id:
            raise ValueError("审核项conflict subject不一致")
        if self.audit_report.subject_id != self.subject_id:
            raise ValueError("审核项audit subject不一致")
        if any(row.subject_id != self.subject_id for row in self.agent_trajectories):
            raise ValueError("审核项trajectory subject不一致")
        if self.created_at.tzinfo is None:
            raise ValueError("created_at必须包含时区")
        return self


class HumanCorrection(StrictModel):
    correction_id: str = Field(min_length=1)
    review_id: str = Field(min_length=1)
    action: ReviewAction
    corrected_decision: GovernanceDecision | None = None
    target_position_id: str | None = None
    target_position_name: str | None = None
    field_edits: dict[str, Any] = Field(default_factory=dict)
    rationale: str = Field(min_length=1)
    reviewer_id: str = Field(min_length=1)
    reviewed_at: datetime
    error_type: ReviewErrorType | None = None
    major_error: bool = False
    approved_for_memory: bool = False

    @model_validator(mode="after")
    def validate_correction(self) -> "HumanCorrection":
        if self.reviewed_at.tzinfo is None:
            raise ValueError("reviewed_at必须包含时区")
        if self.action is ReviewAction.EDIT and self.corrected_decision is None:
            raise ValueError("EDIT必须提供corrected_decision")
        if self.action is ReviewAction.APPROVE and (
            self.corrected_decision is not None
            or self.target_position_id
            or self.target_position_name
            or self.field_edits
        ):
            raise ValueError("APPROVE不得夹带修正内容；需要修改时必须使用EDIT")
        if self.action in {ReviewAction.REJECT, ReviewAction.REQUEST_MORE_EVIDENCE}:
            if (
                self.corrected_decision is not None
                or self.target_position_id
                or self.target_position_name
                or self.field_edits
            ):
                raise ValueError("REJECT/REQUEST_MORE_EVIDENCE不得携带修正内容")
        if self.approved_for_memory and self.action not in {ReviewAction.APPROVE, ReviewAction.EDIT}:
            raise ValueError("只有APPROVE/EDIT才能申请进入ReviewedCase记忆")
        if self.approved_for_memory and self.error_type is None:
            raise ValueError("进入ReviewedCase记忆必须由人工提供error_type")
        if self.major_error and self.error_type in {None, ReviewErrorType.NO_ERROR}:
            raise ValueError("major_error必须关联实际错误类型")
        decision = self.corrected_decision
        needs_target = decision in {
            GovernanceDecision.EXISTING_POSITION,
            GovernanceDecision.DIRECTION_OR_VARIANT,
        }
        if needs_target and not (self.target_position_id or self.target_position_name):
            raise ValueError("修正为已有岗位或方向变体时必须提供目标岗位")
        if decision is not None and not needs_target and (
            self.target_position_id or self.target_position_name
        ):
            raise ValueError("该修正决策不得携带目标岗位")
        return self


class CandidateVersion(StrictModel):
    version_id: str = Field(min_length=1)
    review_id: str = Field(min_length=1)
    parent_version_id: str | None = None
    subject_id: str = Field(min_length=1)
    decision: GovernanceDecision
    target_position_id: str | None = None
    target_position_name: str | None = None
    candidate_fields: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime
    created_by: str = Field(min_length=1)
    formal_publication_allowed: Literal[False] = False
    registry_write_allowed: Literal[False] = False

    @model_validator(mode="after")
    def validate_candidate_version(self) -> "CandidateVersion":
        if self.created_at.tzinfo is None:
            raise ValueError("created_at必须包含时区")
        needs_target = self.decision in {
            GovernanceDecision.EXISTING_POSITION,
            GovernanceDecision.DIRECTION_OR_VARIANT,
        }
        if needs_target and not (self.target_position_id or self.target_position_name):
            raise ValueError("候选版本的已有岗位类决策必须包含目标岗位")
        if not needs_target and (self.target_position_id or self.target_position_name):
            raise ValueError("该候选版本决策不得携带目标岗位")
        return self


class ToolCall(StrictModel):
    call_id: str = Field(min_length=1)
    subject_id: str = Field(min_length=1)
    agent_role: AgentRole
    iteration: int = Field(ge=1)
    tool_name: str = Field(min_length=1)
    tool_version: str = Field(min_length=1)
    arguments: dict[str, Any]
    bundle_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    evidence_scope_hash: str = Field(pattern=r"^[0-9a-f]{64}$")
    workflow_version: str = Field(min_length=1)
    schema_version: str = Field(min_length=1)


class ToolObservation(StrictModel):
    call_id: str
    tool_name: str
    status: ToolStatus
    result: Any = None
    result_count: int = Field(default=0, ge=0)
    cache_hit: bool = False
    error_code: str | None = None


class AgentAction(StrictModel):
    action_type: AgentActionType
    rationale: str = Field(min_length=1)
    tool_call: ToolCall | None = None

    @model_validator(mode="after")
    def tool_required_for_active_action(self) -> "AgentAction":
        needs_tool = self.action_type in {
            AgentActionType.READ,
            AgentActionType.SEARCH,
            AgentActionType.COMPARE,
            AgentActionType.CHECK,
        }
        if needs_tool != bool(self.tool_call):
            raise ValueError("READ/SEARCH/COMPARE/CHECK必须且只能携带tool_call")
        return self


class StanceAgentStep(StrictModel):
    action: AgentAction
    final_opinion: StanceOpinion | None = None

    @model_validator(mode="after")
    def validate_step_output(self) -> "StanceAgentStep":
        terminal = self.action.action_type in {
            AgentActionType.FINISH,
            AgentActionType.DEFER,
        }
        if terminal != bool(self.final_opinion):
            raise ValueError("FINISH/DEFER必须且只能携带final_opinion")
        if (
            self.action.action_type is AgentActionType.DEFER
            and self.final_opinion is not None
            and self.final_opinion.decision is not GovernanceDecision.DEFER
        ):
            raise ValueError("DEFER动作的最终意见必须为DEFER")
        return self


class AuditAgentStep(StrictModel):
    action: AgentAction
    semantic_audits: list[ClaimSemanticAudit] | None = None

    @model_validator(mode="after")
    def validate_step_output(self) -> "AuditAgentStep":
        terminal = self.action.action_type in {
            AgentActionType.FINISH,
            AgentActionType.DEFER,
        }
        if terminal != (self.semantic_audits is not None):
            raise ValueError("FINISH/DEFER必须且只能携带semantic_audits")
        if self.action.action_type is AgentActionType.DEFER and self.semantic_audits:
            raise ValueError("DEFER审计不得产生语义审计结论")
        return self


class AgentTrajectory(StrictModel):
    trajectory_id: str = Field(min_length=1)
    subject_id: str = Field(min_length=1)
    agent_role: AgentRole
    actions: list[AgentAction] = Field(default_factory=list)
    observations: list[ToolObservation] = Field(default_factory=list)
    stop_reason: StopReason
    iteration_count: int = Field(ge=0)
    tool_call_count: int = Field(ge=0)

    @model_validator(mode="after")
    def counts_match(self) -> "AgentTrajectory":
        actual_calls = sum(action.tool_call is not None for action in self.actions)
        if actual_calls != self.tool_call_count:
            raise ValueError("tool_call_count与actions不一致")
        if self.iteration_count < len(self.actions):
            raise ValueError("iteration_count不能小于动作数")
        return self


HumanReviewItem.model_rebuild()


class RunManifest(StrictModel):
    workflow_version: str
    schema_version: str
    mode: Literal["plan"]
    task_type: TaskType
    dataset_role: Literal["development", "production", "synthetic"]
    api_called: Literal[False] = False
    source_manifest: list[dict[str, Any]]
    bundle_count: int = Field(ge=0)
    evidence_scope_count: int = Field(ge=0)
    claim_link_count: int = Field(ge=0)
    output_dir: str
    formal_publication_allowed: Literal[False] = False
