"""Real-model development shadow for ability-evolution governance."""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Any, Mapping, Sequence

from pydantic import Field

from src.common.deepseek_client import DeepSeekConfig, DeepSeekJsonClient

from .ability_schemas import AbilityInterpretation, AbilityInterpretationType
from .evidence.bundle_builder import canonical_hash
from .evidence.scope_builder import build_evidence_scope, evidence_scope_hash
from .graph.ability_workflow import run_ability_governance_workflow
from .model_gateway import GovernanceModelGateway, ModelTask
from .preflight import BudgetPolicy, GovernanceRunMode, preflight_model_budget
from .schemas import (
    AgentRole,
    ClaimSemanticAudit,
    CopyRisk,
    DatasetRole,
    EvidenceRecord,
    EvidenceType,
    GovernanceBundle,
    SourceSupportVector,
    StrictModel,
    SupportLevel,
    TaskType,
    TimeWindow,
    BranchStatus,
    ClaimInput,
    ClaimSemanticAudit,
    EntailmentStatus,
)
from .shadow import _load_list, _sha256_file


class TemporalAuditOutput(StrictModel):
    audits: list[ClaimSemanticAudit] = Field(default_factory=list, max_length=20)


def build_ability_shadow_inputs(
    changes: Sequence[Mapping[str, Any]],
    evidence_rows: Sequence[Mapping[str, Any]],
    governance_config: Path,
    upstream_manifest: Path,
    max_candidates: int = 20,
) -> tuple[list[GovernanceBundle], list, list[dict[str, Any]]]:
    config = json.loads(governance_config.read_text(encoding="utf-8"))
    upstream = json.loads(upstream_manifest.read_text(encoding="utf-8"))
    if upstream.get("gold_used") is not False:
        raise ValueError("ABILITY_SHADOW_REQUIRES_GOLD_USED_FALSE")
    evidence_by_change: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for row in evidence_rows:
        evidence_by_change[str(row.get("change_id"))].append(row)
    eligible = [row for row in changes if len(evidence_by_change[str(row.get("change_id"))]) >= 3]
    selected: list[Mapping[str, Any]] = []
    by_type: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for row in eligible:
        by_type[str(row.get("change_type"))].append(row)
    while len(selected) < max_candidates and any(by_type.values()):
        for change_type in sorted(by_type):
            if by_type[change_type] and len(selected) < max_candidates:
                selected.append(by_type[change_type].pop(0))
    if not selected:
        raise ValueError("NO_ELIGIBLE_ABILITY_CHANGES")
    input_hash = _sha256_file(upstream_manifest)
    config_hash = _sha256_file(governance_config)
    bundles = []
    structured = []
    for change in selected:
        subject_id = str(change["change_id"])
        rows = evidence_by_change[subject_id][:8]
        records = []
        structured_for_change = []
        for index, row in enumerate(rows, start=1):
            text = str(row.get("evidence_text") or "")
            item_type = str(row.get("item_type") or "")
            evidence_type = EvidenceType.SKILL if item_type == "技能" else EvidenceType.RESPONSIBILITY
            content_hash = str(row.get("content_hash") or hashlib.sha256(text.encode("utf-8")).hexdigest())
            source_names = [str(value) for value in row.get("source_names") or [] if str(value)]
            record = EvidenceRecord(
                evidence_id=str(row.get("evidence_id") or f"{subject_id}_EV{index:02d}"),
                change_id=subject_id,
                jd_id=str(row.get("jd_id")),
                source_names=source_names,
                source_locators=[str(value) for value in row.get("source_urls") or []],
                year=int(row.get("year") or change.get("target_year") or 2026),
                evidence_type=evidence_type,
                evidence_text=text,
                standard_item=str(row.get("item_name") or "") or None,
                extraction_confidence=float(row.get("extraction_confidence") or 0.9),
                duplicate_cluster_id=f"JD_{row.get('jd_id')}",
                content_hash=content_hash,
                raw_job_title=str(row.get("raw_job_title") or "") or None,
            )
            records.append(record)
            structured_for_change.append({
                "jd_id": record.jd_id,
                "year": record.year,
                "company": "",
                "source_name": source_names[0] if source_names else "upstream",
                "content_hash": content_hash,
                "raw_job_title": record.raw_job_title or "",
                "jd_text": text,
                "normalized_skills": [],
                "normalized_responsibilities": [],
            })
        sources = {name for record in records for name in record.source_names}
        years = [record.year for record in records if record.year is not None]
        support = SourceSupportVector(
            raw_jd_count=max(len(records), int(change.get("current_item_jd_count") or 0)),
            deduplicated_cluster_count=len({record.jd_id for record in records}),
            independent_company_count=0,
            independent_source_count=len(sources),
            earliest_year=min(years),
            latest_year=max(years),
            time_span_years=max(years) - min(years),
            source_concentration=1.0 if len(sources) <= 1 else 1 / len(sources),
            copy_risk=CopyRisk.MEDIUM if len(sources) <= 1 else CopyRisk.LOW,
            effective_support_level=SupportLevel.MEDIUM,
            limitations=["UPSTREAM_ABILITY_EVIDENCE_WITHOUT_COMPANY_MAPPING"],
        )
        baseline_years = [int(value) for value in change.get("baseline_years") or []]
        target_year = int(change.get("target_year") or 2026)
        payload = {
            "bundle_id": f"GOV_ABILITY_SHADOW_{subject_id}",
            "schema_version": str(config["schema_version"]),
            "workflow_version": str(config["workflow_version"]),
            "task_type": TaskType.ABILITY_CHANGE,
            "subject_id": subject_id,
            "source_candidate": dict(change),
            "current_rule_classification": str(change.get("change_type") or ""),
            "source_support": support,
            "baseline_candidates": [],
            "allowed_evidence": records,
            "time_window": TimeWindow(
                start_year=min([*baseline_years, target_year]),
                end_year=target_year,
                partial_year=bool(change.get("partial_year")),
                baseline_years=baseline_years,
            ),
            "locked_fields": ["change_type", "baseline_frequency", "current_frequency", "frequency_difference", "partial_year"],
            "risk_flags": list(support.limitations),
            "input_hash": input_hash,
            "config_hash": config_hash,
            "bundle_hash": "",
            "formal_publication_allowed": False,
        }
        payload["bundle_hash"] = canonical_hash(payload)
        bundle = GovernanceBundle.model_validate(payload)
        bundles.append(bundle)
        structured.extend(structured_for_change)
    scopes = [
        build_evidence_scope(bundle, structured, dataset_role=DatasetRole.DEVELOPMENT)
        for bundle in bundles
    ]
    return bundles, scopes, structured


def run_real_ability_shadow(
    *,
    changes_file: Path,
    evidence_file: Path,
    upstream_manifest: Path,
    governance_config: Path,
    flash_config: Path,
    output_dir: Path,
    max_candidates: int = 20,
    hard_budget_cny: float = 3.0,
) -> dict[str, Any]:
    if output_dir.exists() and any(output_dir.iterdir()):
        raise FileExistsError("Ability shadow output directory must be empty")
    bundles, scopes, _ = build_ability_shadow_inputs(
        _load_list(changes_file),
        _load_list(evidence_file),
        governance_config,
        upstream_manifest,
        max_candidates,
    )
    policy = BudgetPolicy(
        max_candidates=max_candidates,
        max_model_calls_per_candidate=2,
        max_total_model_calls=max_candidates * 2,
        hard_budget_cny=hard_budget_cny,
    )
    preflight = preflight_model_budget(
        GovernanceRunMode.SHADOW, len(bundles), hard_budget_cny * 0.8, True, policy
    )
    if not preflight.api_execution_allowed:
        raise RuntimeError("ABILITY_SHADOW_PREFLIGHT_REJECTED:" + ",".join(preflight.reasons))
    output_dir.mkdir(parents=True, exist_ok=True)
    client = DeepSeekJsonClient(DeepSeekConfig.load(flash_config))
    results = []
    reports = []
    for bundle, scope in zip(bundles, scopes):
        interpreter_gateway = GovernanceModelGateway(
            GovernanceRunMode.SHADOW,
            output_dir / "cache" / "ability_interpreter_flash.jsonl",
            client=client,
            explicit_execute=True,
            budget_policy=policy,
            expected_output_tokens=1200,
        )
        auditor_gateway = GovernanceModelGateway(
            GovernanceRunMode.SHADOW,
            output_dir / "cache" / "temporal_auditor_flash.jsonl",
            client=client,
            explicit_execute=True,
            budget_policy=policy,
            expected_output_tokens=800,
        )
        case_reports = []

        def interpret(current_bundle, current_scope):
            task = ModelTask(
                task_id=f"ABILITY_INTERPRETER_{current_bundle.subject_id}",
                subject_id=current_bundle.subject_id,
                agent_role=AgentRole.ABILITY_INTERPRETER,
                bundle_hash=current_bundle.bundle_hash,
                evidence_scope_hash=evidence_scope_hash(current_scope),
                workflow_version=current_bundle.workflow_version,
                schema_version=current_bundle.schema_version,
                prompt_version="ability.interpreter.v1",
                payload={
                    "subject_id": current_bundle.subject_id,
                    "change": current_bundle.source_candidate,
                    "evidence": [row.model_dump(mode="json") for row in current_bundle.allowed_evidence],
                    "time_window": current_bundle.time_window.model_dump(mode="json"),
                },
            )
            prompt = (
                "解释岗位能力变化，仅输出JSON。interpretation只能EMERGING/STRENGTHENING/STABLE_CORE/"
                "DELETION_CANDIDATE/REPLACEMENT_CANDIDATE/DEFER。输出interpretation_id/subject_id/"
                "branch_status=COMPLETED/interpretation/claims/rationale/limitations；claims使用field=ability_change"
                "并只引用给定evidence_id。部分年度不得提出确定删除。"
            )
            report = interpreter_gateway.run(prompt, [task])
            case_reports.append(report)
            raw = dict(report.results[0]["result"])
            if isinstance(raw.get("limitations"), str):
                raw["limitations"] = [raw["limitations"]]
            normalized_claims = []
            for index, claim in enumerate(raw.get("claims") or [], start=1):
                if not isinstance(claim, dict):
                    continue
                claim.setdefault("claim_id", f"ABILITY_{current_bundle.subject_id}_C{index}")
                claim.setdefault("subject_id", current_bundle.subject_id)
                claim.setdefault("field", "ability_change")
                claim.setdefault(
                    "claim_text",
                    (
                        f"{current_bundle.source_candidate.get('standard_job_name', '')}的"
                        f"{current_bundle.source_candidate.get('item_name', '')}被解释为"
                        f"{raw.get('interpretation', 'DEFER')}"
                    ),
                )
                if "evidence_ids" not in claim:
                    value = claim.pop("evidence_id", [])
                    claim["evidence_ids"] = value if isinstance(value, list) else [value]
                normalized_claims.append({
                    key: claim[key]
                    for key in ("claim_id", "subject_id", "field", "claim_text", "evidence_ids")
                })
            raw["claims"] = normalized_claims
            return AbilityInterpretation.model_validate_json(json.dumps(raw, ensure_ascii=False))

        def audit(current_bundle, current_scope, links):
            used_ids = {evidence_id for link in links for evidence_id in link.evidence_ids}
            task = ModelTask(
                task_id=f"TEMPORAL_AUDITOR_{current_bundle.subject_id}",
                subject_id=current_bundle.subject_id,
                agent_role=AgentRole.TEMPORAL_AUDITOR,
                bundle_hash=current_bundle.bundle_hash,
                evidence_scope_hash=evidence_scope_hash(current_scope),
                workflow_version=current_bundle.workflow_version,
                schema_version=current_bundle.schema_version,
                prompt_version="ability.temporal_auditor.v1",
                payload={
                    "subject_id": current_bundle.subject_id,
                    "partial_year": current_bundle.time_window.partial_year,
                    "claims": [{
                        "claim_id": row.claim_id,
                        "claim_text": row.claim_text,
                        "evidence_ids": row.evidence_ids,
                    } for row in links],
                    "evidence": [{
                        "evidence_id": row.evidence_id,
                        "year": row.year,
                        "evidence_type": row.evidence_type.value,
                        "evidence_text": row.evidence_text,
                    } for row in current_bundle.allowed_evidence if row.evidence_id in used_ids],
                },
            )
            prompt = (
                "Return one JSON object. audits is a list and must cover every claim_id. "
                "Each item has claim_id, entailment_status, and limitations. "
                "entailment_status is SUPPORTED, PARTIAL, or UNSUPPORTED. "
                "If partial_year is true, a deletion claim cannot be SUPPORTED."
            )
            report = auditor_gateway.run(prompt, [task])
            case_reports.append(report)
            raw = dict(report.results[0]["result"])
            for item in raw.get("audits") or []:
                if isinstance(item.get("limitations"), str):
                    item["limitations"] = [item["limitations"]]
            return TemporalAuditOutput.model_validate_json(json.dumps(raw, ensure_ascii=False)).audits

        state = run_ability_governance_workflow(bundle, scope, interpret, audit)
        reports.extend(case_reports)
        results.append({
            "subject_id": bundle.subject_id,
            "change_type": bundle.source_candidate.get("change_type"),
            "partial_year": bundle.time_window.partial_year,
            "final_decision": state["final_decision"].model_dump(mode="json"),
            "interpretation": state["interpretation"].model_dump(mode="json"),
            "temporal_audit": state["temporal_audit"].model_dump(mode="json"),
            "events": state["events"],
            "api_called": any(report.api_called for report in case_reports),
        })
    total_cost = round(sum(report.estimated_or_actual_spent_cny for report in reports), 6)
    if total_cost > hard_budget_cny:
        raise RuntimeError("ABILITY_SHADOW_ACTUAL_COST_EXCEEDED_HARD_BUDGET")
    manifest = {
        "workflow_version": bundles[0].workflow_version,
        "run_at": datetime.now(timezone.utc).isoformat(),
        "mode": "shadow",
        "task_type": "ability_change",
        "dataset_role": "development",
        "candidate_count": len(bundles),
        "model_calls": sum(report.api_attempted_count for report in reports),
        "actual_cost_cny": total_cost,
        "api_called": any(report.api_called for report in reports),
        "gold_used": False,
        "evaluation_input_used": False,
        "formal_publication_allowed": False,
        "results": results,
        "source_hashes": {
            "changes_file": _sha256_file(changes_file),
            "evidence_file": _sha256_file(evidence_file),
            "upstream_manifest": _sha256_file(upstream_manifest),
        },
    }
    (output_dir / "shadow_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return manifest


def run_ability_offline_replay(
    *,
    changes_file: Path,
    evidence_file: Path,
    upstream_manifest: Path,
    governance_config: Path,
    output_dir: Path,
    max_candidates: int = 20,
) -> dict[str, Any]:
    """Exercise the real development ability bundles without model calls."""
    if output_dir.exists() and any(output_dir.iterdir()):
        raise FileExistsError("Ability replay output directory must be empty")
    bundles, scopes, _ = build_ability_shadow_inputs(
        _load_list(changes_file),
        _load_list(evidence_file),
        governance_config,
        upstream_manifest,
        max_candidates,
    )
    mapping = {
        "新增候选": AbilityInterpretationType.EMERGING,
        "增强": AbilityInterpretationType.STRENGTHENING,
        "持续核心": AbilityInterpretationType.STABLE_CORE,
        "删除候选": AbilityInterpretationType.DELETION_CANDIDATE,
        "替代候选": AbilityInterpretationType.REPLACEMENT_CANDIDATE,
    }
    results = []
    for bundle, scope in zip(bundles, scopes):
        def interpret(current_bundle, current_scope):
            kind = mapping.get(
                str(current_bundle.source_candidate.get("change_type") or ""),
                AbilityInterpretationType.DEFER,
            )
            claims = [] if kind is AbilityInterpretationType.DEFER else [ClaimInput(
                claim_id=f"ABILITY_{current_bundle.subject_id}_C1",
                subject_id=current_bundle.subject_id,
                field="ability_change",
                claim_text=(
                    f"{current_bundle.source_candidate.get('standard_job_name', '')}的"
                    f"{current_bundle.source_candidate.get('item_name', '')}发生"
                    f"{current_bundle.source_candidate.get('change_type', '')}"
                ),
                evidence_ids=[current_bundle.allowed_evidence[0].evidence_id],
            )]
            return AbilityInterpretation(
                interpretation_id=f"OFFLINE_{current_bundle.subject_id}",
                subject_id=current_bundle.subject_id,
                branch_status=BranchStatus.COMPLETED,
                interpretation=kind,
                claims=claims,
                rationale="确定性离线回放映射，不作为模型效果证据",
                limitations=["OFFLINE_REPLAY_ONLY"],
            )

        def audit(current_bundle, current_scope, links):
            return [ClaimSemanticAudit(
                claim_id=link.claim_id,
                entailment_status=EntailmentStatus.SUPPORTED,
                limitations=["OFFLINE_REPLAY_ONLY"],
            ) for link in links]

        state = run_ability_governance_workflow(bundle, scope, interpret, audit)
        results.append({
            "subject_id": bundle.subject_id,
            "change_type": bundle.source_candidate.get("change_type"),
            "partial_year": bundle.time_window.partial_year,
            "final_decision": state["final_decision"].model_dump(mode="json"),
            "events": state["events"],
            "api_called": False,
        })
    manifest = {
        "workflow_version": bundles[0].workflow_version,
        "run_at": datetime.now(timezone.utc).isoformat(),
        "mode": "replay",
        "task_type": "ability_change",
        "dataset_role": "development",
        "candidate_count": len(bundles),
        "api_called": False,
        "gold_used": False,
        "evaluation_input_used": False,
        "formal_publication_allowed": False,
        "results": results,
        "limitations": ["OFFLINE_REPLAY_ONLY", "NO_MODEL_EFFECT_CLAIM"],
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "replay_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return manifest
