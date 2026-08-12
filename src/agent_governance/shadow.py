"""Budgeted real-model shadow runner for isolated development candidates."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping, Sequence

from src.common.deepseek_client import DeepSeekConfig, DeepSeekJsonClient

from .evidence.bundle_builder import canonical_hash
from .evidence.scope_builder import build_evidence_scope, evidence_scope_hash
from .graph.fixed_runners import (
    ConditionalArbitratorGatewayAdapter,
    FixedRoleGatewayAdapters,
)
from .graph.fixed_workflow import run_fixed_governance_workflow
from .model_gateway import GovernanceModelGateway
from .preflight import BudgetPolicy, GovernanceRunMode, preflight_model_budget
from .schemas import (
    CopyRisk,
    DatasetRole,
    EvidenceRecord,
    EvidenceType,
    GovernanceBundle,
    SourceSupportVector,
    SupportLevel,
    TaskType,
    TimeWindow,
)


def _sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _load_list(path: Path) -> list[dict[str, Any]]:
    value = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(value, list) or any(not isinstance(row, dict) for row in value):
        raise ValueError(f"Expected JSON object array: {path}")
    return value


def _evidence_type(value: str) -> EvidenceType:
    return {
        "技能": EvidenceType.SKILL,
        "职责": EvidenceType.RESPONSIBILITY,
        "责任": EvidenceType.RESPONSIBILITY,
        "场景": EvidenceType.SCENARIO,
    }.get(value, EvidenceType.RAW_JD_TEXT)


def build_shadow_inputs(
    task_rows: Sequence[Mapping[str, Any]],
    candidate_rows: Sequence[Mapping[str, Any]],
    upstream_manifest_path: Path,
    governance_config_path: Path,
    max_candidates: int = 3,
    subject_ids: Sequence[str] | None = None,
    max_evidence_records: int | None = None,
) -> tuple[list[GovernanceBundle], list, list[dict[str, Any]], list[dict[str, Any]]]:
    manifest = json.loads(upstream_manifest_path.read_text(encoding="utf-8"))
    if manifest.get("gold_used") is not False:
        raise ValueError("Shadow upstream manifest must declare gold_used=false")
    candidate_by_id = {str(row.get("candidate_id")): row for row in candidate_rows}
    eligible = [
        row for row in task_rows
        if str(row.get("candidate_id")) in candidate_by_id
        and len({str(item.get("jd_id")) for item in row.get("evidence") or []}) >= 3
        and int(((row.get("candidate") or {}).get("window_support") or {}).get(
            "support_company_count", 0
        )) >= 3
    ]
    if subject_ids is None:
        selected = eligible[:max_candidates]
    else:
        eligible_by_id = {str(row.get("candidate_id")): row for row in eligible}
        requested = [str(value) for value in subject_ids]
        missing = [value for value in requested if value not in eligible_by_id]
        if missing:
            raise ValueError("Requested development candidates are not eligible: " + ",".join(missing))
        selected = [eligible_by_id[value] for value in requested[:max_candidates]]
    if not selected:
        raise ValueError("No eligible development shadow candidates")
    input_hash = _sha256_file(upstream_manifest_path)
    config_hash = _sha256_file(governance_config_path)
    config = json.loads(governance_config_path.read_text(encoding="utf-8"))
    bundles: list[GovernanceBundle] = []
    structured: list[dict[str, Any]] = []
    clusters: list[dict[str, Any]] = []
    for task in selected:
        subject_id = str(task["candidate_id"])
        candidate = dict(candidate_by_id[subject_id])
        raw_evidence = list(task.get("evidence") or [])
        if max_evidence_records is not None:
            if max_evidence_records < 1:
                raise ValueError("max_evidence_records must be positive")
            raw_evidence = raw_evidence[:max_evidence_records]
        records: list[EvidenceRecord] = []
        structured_by_jd: dict[str, dict[str, Any]] = {}
        for index, row in enumerate(raw_evidence, start=1):
            jd_id = str(row["jd_id"])
            text = str(row.get("evidence_text") or "")
            sources = [str(value) for value in row.get("source_names") or [] if str(value)]
            content_hash = hashlib.sha256(text.encode("utf-8")).hexdigest()
            records.append(EvidenceRecord(
                evidence_id=str(row.get("evidence_id") or f"{subject_id}_EV{index:02d}"),
                candidate_id=subject_id,
                jd_id=jd_id,
                source_names=sources,
                source_locators=[str(value) for value in row.get("source_urls") or []],
                year=int(candidate.get("target_window") or 2026),
                evidence_type=_evidence_type(str(row.get("evidence_type") or "")),
                evidence_text=text,
                standard_item=str(row.get("standard_item") or "") or None,
                extraction_confidence=0.95,
                duplicate_cluster_id=f"JD_{jd_id}",
                content_hash=content_hash,
                raw_job_title=str(row.get("raw_job_title") or "") or None,
            ))
            structured_by_jd.setdefault(jd_id, {
                "jd_id": jd_id,
                "year": int(candidate.get("target_window") or 2026),
                "company": "",
                "source_name": sources[0] if sources else "upstream",
                "content_hash": content_hash,
                "raw_job_title": str(row.get("raw_job_title") or candidate.get("tentative_name") or ""),
                "jd_text": text,
                "normalized_skills": [],
                "normalized_responsibilities": [],
            })
        support = (task.get("candidate") or {}).get("window_support") or {}
        unique_jds = len(structured_by_jd)
        source_names = {name for record in records for name in record.source_names}
        support_vector = SourceSupportVector(
            raw_jd_count=int(support.get("support_jd_count") or unique_jds),
            deduplicated_cluster_count=unique_jds,
            independent_company_count=int(support.get("support_company_count") or 0),
            independent_source_count=len(source_names),
            earliest_year=int(candidate.get("target_window") or 2026),
            latest_year=int(candidate.get("target_window") or 2026),
            time_span_years=0,
            source_concentration=1.0 if len(source_names) <= 1 else 1 / len(source_names),
            copy_risk=CopyRisk.MEDIUM if len(source_names) <= 1 else CopyRisk.LOW,
            effective_support_level=SupportLevel.MEDIUM,
            limitations=["UPSTREAM_COMPANY_COUNT_WITHOUT_ROW_LEVEL_COMPANY_MAPPING"],
        )
        payload = {
            "bundle_id": f"GOV_SHADOW_{subject_id}",
            "schema_version": str(config["schema_version"]),
            "workflow_version": str(config["workflow_version"]),
            "task_type": TaskType.NEW_JOB,
            "subject_id": subject_id,
            "source_candidate": candidate,
            "current_rule_classification": str(candidate.get("classification") or "待判定"),
            "source_support": support_vector,
            "baseline_candidates": list(task.get("baseline_candidates") or []),
            "allowed_evidence": records,
            "time_window": TimeWindow(
                start_year=int(candidate.get("target_window") or 2026),
                end_year=int(candidate.get("target_window") or 2026),
            ),
            "locked_fields": [],
            "risk_flags": list(support_vector.limitations),
            "input_hash": input_hash,
            "config_hash": config_hash,
            "bundle_hash": "",
            "formal_publication_allowed": False,
        }
        payload["bundle_hash"] = canonical_hash(payload)
        bundle = GovernanceBundle.model_validate(payload)
        bundles.append(bundle)
        structured.extend(structured_by_jd.values())
        clusters.append({
            "cluster_id": str(candidate.get("source_cluster_id") or subject_id),
            "support_jd_ids": list(structured_by_jd),
        })
    scopes = [
        build_evidence_scope(
            bundle, structured, clusters, dataset_role=DatasetRole.DEVELOPMENT
        )
        for bundle in bundles
    ]
    return bundles, scopes, structured, clusters


def run_real_shadow(
    *,
    task_file: Path,
    candidate_file: Path,
    upstream_manifest: Path,
    governance_config: Path,
    flash_config: Path,
    pro_config: Path,
    output_dir: Path,
    hard_budget_cny: float = 1.0,
    max_candidates: int = 3,
    subject_ids: Sequence[str] | None = None,
    max_evidence_records: int | None = None,
) -> dict[str, Any]:
    if output_dir.exists() and any(output_dir.iterdir()):
        raise FileExistsError("Shadow output directory must be empty")
    bundles, scopes, structured, clusters = build_shadow_inputs(
        _load_list(task_file), _load_list(candidate_file), upstream_manifest,
        governance_config,
        max_candidates=max_candidates,
        subject_ids=subject_ids,
        max_evidence_records=max_evidence_records,
    )
    policy = BudgetPolicy(
        max_candidates=max_candidates,
        max_model_calls_per_candidate=6,
        max_total_model_calls=max_candidates * 6,
        hard_budget_cny=hard_budget_cny,
    )
    preflight = preflight_model_budget(
        GovernanceRunMode.SHADOW,
        candidate_count=len(bundles),
        estimated_cost_cny=hard_budget_cny * 0.8,
        explicit_execute=True,
        policy=policy,
    )
    if not preflight.api_execution_allowed:
        raise RuntimeError("SHADOW_PREFLIGHT_REJECTED:" + ",".join(preflight.reasons))
    output_dir.mkdir(parents=True, exist_ok=True)
    flash_client = DeepSeekJsonClient(DeepSeekConfig.load(flash_config))
    pro_client = DeepSeekJsonClient(DeepSeekConfig.load(pro_config))
    results: list[dict[str, Any]] = []
    reports = []
    for bundle, scope in zip(bundles, scopes):
        adapters = FixedRoleGatewayAdapters(
            GovernanceModelGateway(
                GovernanceRunMode.SHADOW,
                output_dir / "cache" / "novelty_flash.jsonl",
                client=flash_client,
                explicit_execute=True,
                budget_policy=policy,
            ),
            GovernanceModelGateway(
                GovernanceRunMode.SHADOW,
                output_dir / "cache" / "falsifier_pro.jsonl",
                client=pro_client,
                explicit_execute=True,
                budget_policy=policy,
            ),
            GovernanceModelGateway(
                GovernanceRunMode.SHADOW,
                output_dir / "cache" / "auditor_flash.jsonl",
                client=flash_client,
                explicit_execute=True,
                budget_policy=policy,
            ),
        )
        arbitrator = ConditionalArbitratorGatewayAdapter(
            GovernanceModelGateway(
                GovernanceRunMode.SHADOW,
                output_dir / "cache" / "arbitrator_pro.jsonl",
                client=pro_client,
                explicit_execute=True,
                budget_policy=policy,
            )
        )
        state = run_fixed_governance_workflow(
            bundle,
            scope,
            adapters.novelty_runner,
            adapters.falsifier_runner,
            adapters.auditor_runner,
            arbitrator.arbitrator_runner,
        )
        role_reports = [*adapters.reports, *arbitrator.reports]
        reports.extend(role_reports)
        results.append({
            "subject_id": bundle.subject_id,
            "bundle_hash": bundle.bundle_hash,
            "evidence_scope_hash": evidence_scope_hash(scope),
            "final_decision": state["final_decision"].model_dump(mode="json"),
            "conflict_report": state["conflict_report"].model_dump(mode="json"),
            "audit_report": state["audit_report"].model_dump(mode="json"),
            "events": state["events"],
            "api_called": any(report.api_called for report in role_reports),
        })
    total_cost = round(sum(report.estimated_or_actual_spent_cny for report in reports), 6)
    if total_cost > hard_budget_cny:
        raise RuntimeError("SHADOW_ACTUAL_COST_EXCEEDED_HARD_BUDGET")
    manifest = {
        "workflow_version": bundles[0].workflow_version,
        "run_at": datetime.now(timezone.utc).isoformat(),
        "mode": "shadow",
        "dataset_role": "development",
        "candidate_count": len(bundles),
        "model_calls": sum(report.api_attempted_count for report in reports),
        "cache_hits": sum(report.cache_hit_count for report in reports),
        "actual_cost_cny": total_cost,
        "hard_budget_cny": hard_budget_cny,
        "api_called": any(report.api_called for report in reports),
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
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return manifest
