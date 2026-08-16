"""Actual A/B development-shadow variants for the v1.3 ablation matrix."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, Literal, Sequence

from pydantic import Field, model_validator

from src.common.deepseek_client import DeepSeekConfig, DeepSeekJsonClient

from .evidence.claim_evidence_validator import validate_claim
from .evidence.scope_builder import evidence_scope_hash
from .model_gateway import GovernanceModelGateway, ModelTask
from .preflight import BudgetPolicy, GovernanceRunMode, preflight_model_budget
from .schemas import (
    AgentRole,
    ClaimInput,
    GovernanceCandidateDecision,
    GovernanceDecision,
    StrictModel,
)
from .shadow import _load_list, _sha256_file, build_shadow_inputs


class SingleJudgeOutput(StrictModel):
    subject_id: str = Field(min_length=1)
    decision: GovernanceDecision
    target_position_id: str | None = None
    target_position_name: str | None = None
    claims: list[ClaimInput] = Field(default_factory=list, max_length=20)
    rationale: str = Field(min_length=1)
    limitations: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def target_contract(self) -> "SingleJudgeOutput":
        needs_target = self.decision in {
            GovernanceDecision.EXISTING_POSITION,
            GovernanceDecision.DIRECTION_OR_VARIANT,
        }
        if needs_target and not (self.target_position_id or self.target_position_name):
            raise ValueError("TARGET_REQUIRED")
        if not needs_target and (self.target_position_id or self.target_position_name):
            raise ValueError("TARGET_FORBIDDEN")
        return self


def _normalize(raw: dict[str, Any]) -> dict[str, Any]:
    decision = raw.get("decision")
    if decision not in {"EXISTING_POSITION", "DIRECTION_OR_VARIANT"}:
        raw["target_position_id"] = None
        raw["target_position_name"] = None
    if isinstance(raw.get("limitations"), str):
        raw["limitations"] = [raw["limitations"]]
    return raw


def run_actual_ab_variant(
    *,
    variant: Literal["A", "B"],
    task_file: Path,
    candidate_file: Path,
    upstream_manifest: Path,
    governance_config: Path,
    model_config: Path,
    output_dir: Path,
    subject_ids: Sequence[str],
    hard_budget_cny: float = 3.0,
) -> dict[str, Any]:
    if output_dir.exists() and any(output_dir.iterdir()):
        raise FileExistsError("A/B shadow output directory must be empty")
    bundles, scopes, _, _ = build_shadow_inputs(
        _load_list(task_file),
        _load_list(candidate_file),
        upstream_manifest,
        governance_config,
        max_candidates=len(subject_ids),
        subject_ids=subject_ids,
    )
    policy = BudgetPolicy(
        max_candidates=len(bundles),
        max_model_calls_per_candidate=1,
        max_total_model_calls=len(bundles),
        hard_budget_cny=hard_budget_cny,
    )
    preflight = preflight_model_budget(
        GovernanceRunMode.SHADOW,
        len(bundles),
        hard_budget_cny * 0.8,
        True,
        policy,
    )
    if not preflight.api_execution_allowed:
        raise RuntimeError("AB_SHADOW_PREFLIGHT_REJECTED:" + ",".join(preflight.reasons))
    output_dir.mkdir(parents=True, exist_ok=True)
    gateway = GovernanceModelGateway(
        GovernanceRunMode.SHADOW,
        output_dir / "cache" / f"variant_{variant.lower()}_pro.jsonl",
        client=DeepSeekJsonClient(DeepSeekConfig.load(model_config)),
        explicit_execute=True,
        budget_policy=policy,
        expected_output_tokens=1400,
    )
    prompt = (
        "你是岗位治理单次判定器。仅输出JSON对象。decision只能为NEW_POSITION_CANDIDATE、"
        "EXISTING_POSITION、DIRECTION_OR_VARIANT、TITLE_INFLATION或DEFER。已有岗位或方向变体必须"
        "给出target_position_id或target_position_name，其他决策目标字段必须为null。"
        "输出subject_id/decision/target_position_id/target_position_name/claims/rationale/limitations。"
    )
    if variant == "A":
        prompt += "这是A组：claims必须为空数组，只进行单次LLM判断。"
    else:
        prompt += (
            "这是B组：每个关键判断必须拆成原子claims；每条包含claim_id/subject_id/field/claim_text/"
            "evidence_ids，只能引用payload.allowed_evidence中的ID。"
        )
    results = []
    reports = []
    for bundle, scope in zip(bundles, scopes):
        payload = {
            "subject_id": bundle.subject_id,
            "source_candidate": bundle.source_candidate,
            "source_support": bundle.source_support.model_dump(mode="json"),
            "baseline_candidates": bundle.baseline_candidates,
            "allowed_evidence": (
                [row.model_dump(mode="json") for row in bundle.allowed_evidence]
                if variant == "B" else []
            ),
            "formal_publication_allowed": False,
        }
        task = ModelTask(
            task_id=f"AB_{variant}_{bundle.subject_id}",
            subject_id=bundle.subject_id,
            agent_role=AgentRole.ARBITRATOR,
            bundle_hash=bundle.bundle_hash,
            evidence_scope_hash=evidence_scope_hash(scope),
            workflow_version=bundle.workflow_version,
            schema_version=bundle.schema_version,
            prompt_version=f"ablation.{variant.lower()}.v1",
            payload=payload,
        )
        report = gateway.run(prompt, [task])
        reports.append(report)
        failure = None
        output = None
        links = []
        try:
            raw = report.results[0]["result"]
            output = SingleJudgeOutput.model_validate_json(json.dumps(_normalize(dict(raw)), ensure_ascii=False))
            if output.subject_id != bundle.subject_id:
                raise ValueError("SUBJECT_MISMATCH")
            if variant == "A" and output.claims:
                raise ValueError("A_CLAIMS_FORBIDDEN")
            if variant == "B":
                links = [validate_claim(claim, bundle) for claim in output.claims]
                if not output.claims or any(link.deterministic_status.value != "VALID" for link in links):
                    raise ValueError("B_EVIDENCE_CONSTRAINT_FAILED")
        except Exception as exc:
            failure = f"{type(exc).__name__}:{exc}"
        decision = (
            GovernanceCandidateDecision(
                subject_id=bundle.subject_id,
                decision=output.decision,
                target_position_id=output.target_position_id,
                target_position_name=output.target_position_name,
                requires_arbitrator=False,
                requires_human_review=True,
                reasons=[f"ACTUAL_ABLATION_VARIANT_{variant}"],
                formal_publication_allowed=False,
            )
            if output is not None and failure is None
            else GovernanceCandidateDecision(
                subject_id=bundle.subject_id,
                decision=GovernanceDecision.DEFER,
                requires_arbitrator=False,
                requires_human_review=True,
                reasons=[failure or "MODEL_OUTPUT_MISSING"],
                formal_publication_allowed=False,
            )
        )
        results.append({
            "subject_id": bundle.subject_id,
            "final_decision": decision.model_dump(mode="json"),
            "claim_evidence_links": [link.model_dump(mode="json") for link in links],
            "evidence_constraint_passed": failure is None if variant == "B" else None,
            "failure": failure,
            "api_called": report.api_called,
        })
    total_cost = round(sum(row.estimated_or_actual_spent_cny for row in reports), 6)
    if total_cost > hard_budget_cny:
        raise RuntimeError("AB_SHADOW_ACTUAL_COST_EXCEEDED_HARD_BUDGET")
    manifest = {
        "workflow_version": bundles[0].workflow_version,
        "run_at": datetime.now(timezone.utc).isoformat(),
        "mode": "shadow",
        "variant": variant,
        "dataset_role": "development",
        "candidate_count": len(bundles),
        "model_calls": sum(row.api_attempted_count for row in reports),
        "cache_hits": sum(row.cache_hit_count for row in reports),
        "actual_cost_cny": total_cost,
        "hard_budget_cny": hard_budget_cny,
        "api_called": any(row.api_called for row in reports),
        "gold_used": False,
        "evaluation_input_used": False,
        "formal_publication_allowed": False,
        "results": results,
        "source_hashes": {
            "task_file": _sha256_file(task_file),
            "candidate_file": _sha256_file(candidate_file),
            "upstream_manifest": _sha256_file(upstream_manifest),
        },
    }
    (output_dir / "shadow_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return manifest
