"""Real bounded-tool C2 shadow runner over isolated development candidates."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any, Sequence

from src.common.deepseek_client import DeepSeekConfig, DeepSeekJsonClient

from .agents.executor import BoundedAuditAgent, BoundedStanceAgent
from .agents.gateway_policy import EvolvedFalsifierPolicy, GatewayNextActionPolicy
from .evolution.schemas import GovernanceGenome
from .graph.bounded_workflow import run_bounded_governance_workflow
from .graph.fixed_runners import ConditionalArbitratorGatewayAdapter
from .model_gateway import GovernanceModelGateway
from .preflight import BudgetPolicy, GovernanceRunMode, preflight_model_budget
from .schemas import AgentRole
from .shadow import _load_list, _sha256_file, build_shadow_inputs
from .tools.position_tools import PositionRepository
from .tools.reviewed_case_tools import ReviewedCaseRepository
from .tools.runtime import ToolRuntime


def run_real_c2_shadow(
    *,
    task_file: Path,
    candidate_file: Path,
    upstream_manifest: Path,
    governance_config: Path,
    flash_config: Path,
    pro_config: Path,
    position_dictionary: Path,
    output_dir: Path,
    reviewed_case_repository: ReviewedCaseRepository | None = None,
    hard_budget_cny: float = 10.0,
    max_candidates: int = 3,
    subject_ids: Sequence[str] | None = None,
    genome: GovernanceGenome | None = None,
) -> dict[str, Any]:
    if output_dir.exists() and any(output_dir.iterdir()):
        raise FileExistsError("C2 shadow output directory must be empty")
    bundles, scopes, structured, _ = build_shadow_inputs(
        _load_list(task_file),
        _load_list(candidate_file),
        upstream_manifest,
        governance_config,
        max_candidates=max_candidates,
        subject_ids=subject_ids,
    )
    policy = BudgetPolicy(
        max_candidates=max_candidates,
        max_model_calls_per_candidate=13,
        max_total_model_calls=max_candidates * 13,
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
        raise RuntimeError("C2_SHADOW_PREFLIGHT_REJECTED:" + ",".join(preflight.reasons))
    output_dir.mkdir(parents=True, exist_ok=True)
    flash_client = DeepSeekJsonClient(DeepSeekConfig.load(flash_config))
    pro_client = DeepSeekJsonClient(DeepSeekConfig.load(pro_config))
    positions = PositionRepository.from_path(position_dictionary)
    results: list[dict[str, Any]] = []
    reports = []
    for bundle, scope in zip(bundles, scopes):
        novelty_policy = GatewayNextActionPolicy(GovernanceModelGateway(
            GovernanceRunMode.SHADOW,
            output_dir / "cache" / "novelty_flash.jsonl",
            client=flash_client,
            explicit_execute=True,
            budget_policy=policy,
            expected_output_tokens=1200,
        ))
        falsifier_policy = GatewayNextActionPolicy(GovernanceModelGateway(
            GovernanceRunMode.SHADOW,
            output_dir / "cache" / "falsifier_pro.jsonl",
            client=pro_client,
            explicit_execute=True,
            budget_policy=policy,
            expected_output_tokens=1800,
        ))
        audit_policies: list[GatewayNextActionPolicy] = []
        novelty_agent = BoundedStanceAgent(
            AgentRole.NOVELTY_ADVOCATE,
            ToolRuntime(bundle, scope, structured),
            novelty_policy.stance_policy,
            max_iterations=3,
            max_tool_calls=3,
        )
        falsifier_runner_policy = (
            EvolvedFalsifierPolicy(
                falsifier_policy,
                search_top_k=genome.falsifier.search_top_k,
                reviewed_case_top_k=genome.falsifier.reviewed_case_top_k,
                mandatory_boundary_check=genome.falsifier.mandatory_boundary_check,
            ).stance_policy
            if genome is not None
            else falsifier_policy.stance_policy
        )
        falsifier_agent = BoundedStanceAgent(
            AgentRole.EXISTING_POSITION_FALSIFIER,
            ToolRuntime(
                bundle,
                scope,
                structured,
                position_repository=positions,
                reviewed_case_repository=reviewed_case_repository,
            ),
            falsifier_runner_policy,
            max_iterations=5,
            max_tool_calls=5,
        )

        def auditor_factory(links):
            audit_policy = GatewayNextActionPolicy(GovernanceModelGateway(
                GovernanceRunMode.SHADOW,
                output_dir / "cache" / "auditor_flash.jsonl",
                client=flash_client,
                explicit_execute=True,
                budget_policy=policy,
                expected_output_tokens=1400,
            ))
            audit_policies.append(audit_policy)
            return BoundedAuditAgent(
                ToolRuntime(bundle, scope, structured),
                audit_policy.audit_policy,
                links,
                max_iterations=4,
                max_tool_calls=4,
            )

        arbitrator = ConditionalArbitratorGatewayAdapter(GovernanceModelGateway(
            GovernanceRunMode.SHADOW,
            output_dir / "cache" / "arbitrator_pro.jsonl",
            client=pro_client,
            explicit_execute=True,
            budget_policy=policy,
            expected_output_tokens=1400,
        ))
        workflow = run_bounded_governance_workflow(
            bundle,
            scope,
            novelty_agent,
            falsifier_agent,
            auditor_factory,
            arbitrator.arbitrator_runner,
        )
        case_reports = [
            *novelty_policy.reports,
            *falsifier_policy.reports,
            *(report for item in audit_policies for report in item.reports),
            *arbitrator.reports,
        ]
        reports.extend(case_reports)
        results.append({
            "subject_id": bundle.subject_id,
            "final_decision": workflow.state["final_decision"].model_dump(mode="json"),
            "conflict_report": workflow.state["conflict_report"].model_dump(mode="json"),
            "audit_report": workflow.state["audit_report"].model_dump(mode="json"),
            "trajectories": {
                role.value: trajectory.model_dump(mode="json")
                for role, trajectory in workflow.trajectories.items()
            },
            "api_called": any(report.api_called for report in case_reports),
        })
    total_cost = round(sum(report.estimated_or_actual_spent_cny for report in reports), 6)
    if total_cost > hard_budget_cny:
        raise RuntimeError("C2_SHADOW_ACTUAL_COST_EXCEEDED_HARD_BUDGET")
    manifest = {
        "workflow_version": bundles[0].workflow_version,
        "run_at": datetime.now(timezone.utc).isoformat(),
        "mode": "shadow",
        "variant": "D" if genome is not None else "C2",
        "genome": genome.model_dump(mode="json") if genome is not None else None,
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
            "position_dictionary": _sha256_file(position_dictionary),
        },
    }
    (output_dir / "shadow_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return manifest
