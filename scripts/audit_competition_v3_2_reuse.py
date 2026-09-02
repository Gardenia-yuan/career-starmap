from __future__ import annotations

import hashlib
import json
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
OUTPUT_ROOT = ROOT / "outputs" / "competition_v3_2"
MATRIX_PATH = OUTPUT_ROOT / "manifests" / "V32_T01_reuse_matrix.json"
AUDIT_PATH = OUTPUT_ROOT / "audits" / "V32_T01_reuse_audit.json"
PROTOCOL_PATH = ROOT / "config" / "competition_v3_2_protocol.json"


CAPABILITIES: list[dict[str, Any]] = [
    {
        "capability": "v3.1 current candidates and duplicate-aware evidence",
        "action": "REUSE_AS_IS",
        "paths": [
            "outputs/full_2022_2026_v3_1/discovery_current/候选新岗位发现结果表.json",
            "outputs/full_2022_2026_v3_1/discovery_current/JD证据表.json",
            "outputs/full_2022_2026_v3_1/duplicate_aware/structured_jds_t15_slim.jsonl",
        ],
        "reason": "Frozen upstream evidence; v3.2 must not re-extract 277373 rows by default.",
    },
    {
        "capability": "community algorithm experiment implementation",
        "action": "ADAPT",
        "paths": ["scripts/run_community_algorithm_experiments.py"],
        "reason": "Existing implementation already runs the required methods; extract a reusable backend contract instead of rewriting algorithms.",
    },
    {
        "capability": "community structure, stability and cost results",
        "action": "REUSE_AS_IS",
        "paths": [
            "outputs/full_2022_2026_v3_1/experiments/community_algorithms/community_algorithm_comparison.json",
            "outputs/full_2022_2026_v3_1/audits/T12_community_comparison.json",
        ],
        "reason": "Same frozen graph and fair comparison already completed.",
    },
    {
        "capability": "score and edge formula ablations",
        "action": "REUSE_AS_IS",
        "paths": [
            "outputs/full_2022_2026_v3_1/experiments/score_ablation/score_ablation.json",
            "outputs/full_2022_2026_v3_1/experiments/edge_ablation/edge_formula_ablation.json",
        ],
        "reason": "Registered fixed-candidate and fixed-graph ablations already passed.",
    },
    {
        "capability": "candidate bootstrap raw evidence",
        "action": "EXTEND",
        "paths": [
            "outputs/full_2022_2026_v3_1/experiments/robustness/parameter_and_bootstrap_robustness.json",
            "outputs/full_2022_2026_v3_1/audits/T16_robustness.json",
        ],
        "reason": "Bootstrap runs exist; v3.2 must derive candidate-level stability, stable skill core and rank intervals.",
    },
    {
        "capability": "cross-algorithm candidate alignment",
        "action": "EXTEND",
        "paths": ["outputs/full_2022_2026_v3_1/experiments/community_algorithms/community_algorithm_comparison.json"],
        "reason": "Method candidate sets exist; v3.2 needs a persisted candidate-level consensus table.",
    },
    {
        "capability": "human candidate and semantic review",
        "action": "REUSE_AS_IS",
        "paths": [
            "outputs/full_2022_2026_v3_1/human_evaluation/final_review_ingestion.json",
            "outputs/full_2022_2026_v3_1/experiments/claims/T19_human_task_metrics.json",
        ],
        "reason": "Current competition-internal human review is explicitly reusable under the v3.2 protocol.",
    },
    {
        "capability": "current-candidate evidence card generator",
        "action": "MISSING",
        "paths": [],
        "reason": "AIDD case artifacts exist, but no generator currently emits JSON and HTML cards for all 164 v3.1 candidates.",
    },
    {
        "capability": "AIDD case evidence and agent replay",
        "action": "REUSE_AS_IS",
        "paths": [
            "outputs/competition_showcase_v1/aidd_pdf_profile/aidd_pdf_position_profile.json",
            "outputs/competition_showcase_v1/aidd_agent_replay/aidd_agent_replay.json",
            "outputs/competition_showcase_v1/aidd_c2d_controlled/aidd_c1_c2_d_comparison.json",
        ],
        "reason": "Frozen historical showcase and controlled C1/C2/D traces already exist.",
    },
    {
        "capability": "GovernanceBundle and EvidenceScope",
        "action": "ADAPT",
        "paths": [
            "src/agent_governance/evidence/bundle_builder.py",
            "src/agent_governance/evidence/scope_builder.py",
            "src/agent_governance/schemas.py",
        ],
        "reason": "Core contracts exist; add an adapter for v3.1 candidate fields, stability and consensus.",
    },
    {
        "capability": "fixed multi-role C1 and bounded-tool C2 workflows",
        "action": "REUSE_AS_IS",
        "paths": [
            "src/agent_governance/graph/fixed_workflow.py",
            "src/agent_governance/graph/bounded_workflow.py",
            "src/agent_governance/graph/fixed_runners.py",
            "src/agent_governance/agents/executor.py",
        ],
        "reason": "Novelty, Falsifier, Auditor, Arbitration and bounded tool execution are already implemented.",
    },
    {
        "capability": "A/B/C1/C2/D experiment runner",
        "action": "ADAPT",
        "paths": [
            "src/agent_governance/experiments/runner.py",
            "src/agent_governance/experiments/schemas.py",
            "config/agent_governance_v1.json",
        ],
        "reason": "Experiment cells exist; reuse historical results and run current bundles only where field changes can affect conclusions.",
    },
    {
        "capability": "agent v1.3 real development result",
        "action": "HISTORICAL_NEGATIVE_RESULT",
        "paths": [
            "outputs/agent_governance_v1_3_acceptance/v1_3_release_candidate_manifest.json",
            "outputs/agent_governance_v1_3_acceptance/actual_50_20260809/v1_3_actual_ablation_report.json",
        ],
        "reason": "C2/D did not establish superiority over C1 and all C2/D cases deferred; this result must remain disclosed.",
    },
    {
        "capability": "ReviewedCase storage and retrieval",
        "action": "REUSE_AS_IS",
        "paths": [
            "src/agent_governance/evolution/reviewed_cases.py",
            "src/agent_governance/tools/reviewed_case_tools.py",
            "src/agent_governance/review/workflow.py",
        ],
        "reason": "Human-gated reviewed memory already exists.",
    },
    {
        "capability": "evolution diagnosis, genome and challenger",
        "action": "REUSE_AS_IS",
        "paths": [
            "src/agent_governance/evolution/diagnosis.py",
            "src/agent_governance/evolution/genome.py",
            "src/agent_governance/evolution/challenger.py",
        ],
        "reason": "Strategy-level diagnosis and whitelist mutation are already implemented.",
    },
    {
        "capability": "Champion-Challenger replay and human promotion gate",
        "action": "REUSE_AS_IS",
        "paths": [
            "src/agent_governance/evolution/replay.py",
            "src/agent_governance/evolution/promotion.py",
            "src/agent_governance/evolution/reliability.py",
        ],
        "reason": "Offline replay, safety gates and promotion proposal already exist.",
    },
    {
        "capability": "current-human-review to ReviewedCase adapter",
        "action": "MISSING",
        "paths": [],
        "reason": "The v3.1 reconciled labels are not yet converted into the existing ReviewedCase contract with an agent-before/human-after pair.",
    },
    {
        "capability": "v3.2 autonomous evolution competition demo",
        "action": "ADAPT",
        "paths": [
            "outputs/agent_governance_v1_3_acceptance/replay_20260809/reviewed_cases.json",
            "outputs/agent_governance_v1_3_acceptance/replay_20260809/v1_3_replay_ablation_summary.json",
        ],
        "reason": "A historical closed loop exists; v3.2 must package one traceable competition demo and optionally bind a current candidate.",
    },
    {
        "capability": "RoleNovelty evidence",
        "action": "EXTEND",
        "paths": [
            "src/discovery/new_job_discovery.py",
            "outputs/full_2022_2026_v3_1/experiments/score_ablation/score_ablation.json",
        ],
        "reason": "SkillNovelty exists; responsibility, title and combination novelty remain structured evidence extensions.",
    },
    {
        "capability": "final v3.2 module integration and package",
        "action": "MISSING",
        "paths": [],
        "reason": "Must be built after champion backend, evidence cards, current Agent adapter and evolution demo are complete.",
    },
]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> int:
    started_at = datetime.now().astimezone().isoformat(timespec="seconds")
    errors: list[str] = []
    rows: list[dict[str, Any]] = []
    counts: dict[str, int] = {}

    for item in CAPABILITIES:
        action = item["action"]
        counts[action] = counts.get(action, 0) + 1
        evidence: list[dict[str, Any]] = []
        missing_paths: list[str] = []
        for relative in item["paths"]:
            path = ROOT / relative
            exists = path.is_file() or path.is_dir()
            if not exists:
                missing_paths.append(relative)
                continue
            evidence.append(
                {
                    "path": relative,
                    "type": "directory" if path.is_dir() else "file",
                    "bytes": path.stat().st_size if path.is_file() else None,
                    "sha256": sha256(path) if path.is_file() else None,
                }
            )
        if missing_paths:
            errors.extend(f"DECLARED_REUSE_PATH_MISSING:{item['capability']}:{path}" for path in missing_paths)
        rows.append({**item, "evidence": evidence, "missing_paths": missing_paths})

    matrix = {
        "schema_version": "career_starmap_competition_v3_2_reuse_matrix_v1",
        "task_id": "V32-T01",
        "generated_at": started_at,
        "status": "PASS" if not errors else "FAIL",
        "counts": counts,
        "capabilities": rows,
        "principles": {
            "reuse_before_rebuild": True,
            "historical_negative_results_preserved": True,
            "full_upstream_rerun_required": False,
            "unified_dictionary_retained": True,
            "extra_dataset_split_required": False,
        },
        "errors": errors,
    }
    write_json(MATRIX_PATH, matrix)

    completed_at = datetime.now().astimezone().isoformat(timespec="seconds")
    audit = {
        "schema_version": "career_starmap_competition_v3_2_audit_v1",
        "task_id": "V32-T01",
        "status": "PASS" if not errors else "FAIL",
        "started_at": started_at,
        "completed_at": completed_at,
        "inputs": [str(PROTOCOL_PATH.relative_to(ROOT)).replace("\\", "/")],
        "input_sha256": {str(PROTOCOL_PATH.relative_to(ROOT)).replace("\\", "/"): sha256(PROTOCOL_PATH)},
        "configuration": {"capability_count": len(CAPABILITIES), "allowed_actions": ["REUSE_AS_IS", "ADAPT", "EXTEND", "MISSING", "HISTORICAL_NEGATIVE_RESULT"]},
        "config_sha256": sha256(PROTOCOL_PATH),
        "code_version": sha256(Path(__file__)),
        "outputs": [str(MATRIX_PATH.relative_to(ROOT)).replace("\\", "/"), str(AUDIT_PATH.relative_to(ROOT)).replace("\\", "/")],
        "output_sha256": {str(MATRIX_PATH.relative_to(ROOT)).replace("\\", "/"): sha256(MATRIX_PATH)},
        "counts": {"capabilities": len(CAPABILITIES), **counts, "declared_paths_missing": len(errors)},
        "metrics": {},
        "checks": {
            "all_declared_reuse_paths_exist": not errors,
            "agent_negative_result_preserved": counts.get("HISTORICAL_NEGATIVE_RESULT", 0) >= 1,
            "missing_work_is_explicit": counts.get("MISSING", 0) >= 1,
            "reuse_work_is_explicit": counts.get("REUSE_AS_IS", 0) >= 1,
            "adaptation_work_is_explicit": counts.get("ADAPT", 0) >= 1,
            "extension_work_is_explicit": counts.get("EXTEND", 0) >= 1,
        },
        "warnings": [],
        "errors": errors,
        "external_api_called": False,
        "restricted_data_read": False,
        "formal_asset_writes": 0,
        "frozen_asset_drift": 0,
        "next_gate": "V32-T02" if not errors else "FIX_REUSE_MATRIX_PATHS",
    }
    write_json(AUDIT_PATH, audit)
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
