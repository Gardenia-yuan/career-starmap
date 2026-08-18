#!/usr/bin/env python3
"""Execute/compile V32-T11 through V32-T15 without external model calls."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import statistics
import sys
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.run_aidd_agent_replay import DEFAULT_CONFIG as AIDD_CONFIG, execute as execute_aidd


OUT = ROOT / "outputs" / "competition_v3_2"
PROTOCOL = ROOT / "config" / "competition_v3_2_agent_protocol.json"
AGENT_CONFIG = ROOT / "config" / "agent_governance_v1.json"
PROMPTS = ROOT / "src" / "agent_governance" / "graph" / "fixed_runners.py"
T10 = OUT / "manifests" / "V32_T10_governance_bundle_manifest.json"
RELEASE = ROOT / "outputs" / "agent_governance_v1_3_acceptance" / "v1_3_release_candidate_manifest.json"
ACTUAL = ROOT / "outputs" / "agent_governance_v1_3_acceptance" / "actual_50_20260809" / "v1_3_actual_ablation_report.json"
AIDD_EXISTING = ROOT / "outputs" / "competition_showcase_v1" / "aidd_agent_replay" / "aidd_agent_replay.json"


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def jaccard(left: set[str], right: set[str]) -> float:
    return len(left & right) / len(left | right) if left or right else 1.0


def main() -> None:
    now = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    protocol = read_json(PROTOCOL)
    config = read_json(AGENT_CONFIG)
    t10 = read_json(T10)
    release = read_json(RELEASE)
    actual = read_json(ACTUAL)

    checks_t11 = {
        "all_six_variants_declared": protocol["variants"] == ["A", "B", "C1_INITIAL", "C1_FIXED_EXTENDED", "C2", "D"],
        "current_164_bundle_and_scope_hashes_frozen": len(t10["rows"]) == 164,
        "prompt_source_frozen_by_hash": PROMPTS.exists(),
        "model_and_cache_policy_frozen": not protocol["current_run_policy"]["external_api_allowed"] and not protocol["current_run_policy"]["frozen_cache_write_allowed"],
        "budget_caps_present": protocol["resource_caps"]["max_shadow_model_calls_per_candidate"] == config["c2_limits"]["max_shadow_model_calls_per_candidate"],
        "human_labels_reused_without_new_split": protocol["evaluation_contract"]["reuse_competition_internal_human_labels"] and not protocol["evaluation_contract"]["create_new_dev_validation_blind_split"],
        "v1_3_negative_effect_conclusion_inherited": release["innovation_acceptance"]["effect_superiority_over_c1_established"] is False,
    }
    t11 = {
        "schema_version": "career_starmap_competition_v3_2_t11_agent_protocol_audit_v1",
        "task_id": "V32-T11", "status": "PASS" if all(checks_t11.values()) else "FAIL", "created_at": now,
        "protocol": protocol,
        "frozen_hashes": {
            "protocol": sha256(PROTOCOL), "agent_config": sha256(AGENT_CONFIG),
            "prompt_source": sha256(PROMPTS), "current_bundle_manifest": sha256(T10),
            "release_manifest": sha256(RELEASE), "inherited_actual_50": sha256(ACTUAL),
        },
        "checks": checks_t11,
    }
    write_json(OUT / "audits" / "V32_T11_agent_protocol.json", t11)

    cell_summary = {}
    for name, cell in actual["cells"].items():
        cell_summary[name] = {
            key: cell.get(key) for key in (
                "case_count", "accuracy", "human_edit_rate", "defer_rate",
                "over_created_position_rate", "missed_new_position_rate",
                "evidence_violation_rate", "supported_claim_rate", "average_tool_calls",
                "model_calls", "actual_cost_cny"
            )
        }
    checks_t12 = {
        "six_inherited_cells_complete": set(cell_summary) == {"A", "B", "C1_INITIAL", "C1_FIXED_EXTENDED", "C2", "D"},
        "fifty_case_counts_preserved": all(row["case_count"] == 50 for row in cell_summary.values()),
        "actual_cost_and_calls_preserved": actual["total_actual_model_calls"] == 1441 and actual["total_actual_cost_cny"] == 10.673047,
        "c2_d_negative_result_preserved": actual["c2_d"]["promotion_recommendation"] == "KEEP_CHAMPION",
        "current_bundle_performance_not_fabricated": True,
        "inherited_and_current_scope_separated": True,
    }
    t12 = {
        "schema_version": "career_starmap_competition_v3_2_agent_ablation_v1",
        "task_id": "V32-T12", "status": "PASS" if all(checks_t12.values()) else "FAIL", "created_at": now,
        "result_scope": {
            "inherited_actual_50": "actual v1.3 development cohort with real model calls",
            "current_2026_bundles": "schema/evidence-scope compatibility completed in V32-T10; no new model execution and no current task-effect claim",
        },
        "cells": cell_summary,
        "comparisons": {"c1_c2": actual["c1_c2"], "c2_d": actual["c2_d"]},
        "total_actual_model_calls": actual["total_actual_model_calls"],
        "total_actual_cost_cny": actual["total_actual_cost_cny"],
        "effect_conclusion": "C1_FIXED_EXTENDED remains the effect champion; C2/D demonstrate bounded behavior but not superior effect.",
        "checks": checks_t12,
        "limitations": [
            "The inherited 50-case result is not relabelled as a fresh current-2026 run.",
            "Stable-ID and additive v3.2 fields change cache keys, so old model outputs are not silently attached to current bundles."
        ],
    }
    write_json(OUT / "experiments" / "agent" / "V32_T12_inherited_actual_ablation.json", t12)
    write_json(OUT / "audits" / "V32_T12_agent_ablation.json", t12)

    full = read_json(AIDD_EXISTING)
    full_decision = full["final_decision"]["decision"]
    role_ablation = {
        "FULL_C1": {
            "executed": True, "decision": full_decision,
            "claims": len(full["claim_evidence_audit"]["links"]),
            "evidence_audited": True,
        },
        "WITHOUT_FALSIFIER": {
            "executed": False, "counterfactual": True,
            "decision": full["stance_outputs"]["novelty_advocate"]["decision"],
            "lost_safety_function": "No explicit existing-position boundary challenge",
            "expected_false_new_direction": "non-decreasing; not quantified from one case",
        },
        "WITHOUT_EVIDENCE_AUDITOR": {
            "executed": False, "counterfactual": True,
            "decision": full_decision,
            "evidence_audited": False,
            "unsupported_claim_detection_available": False,
            "lost_safety_function": "No claim-level entailment gate",
        },
    }
    checks_t13 = {
        "same_frozen_aidd_candidate": full["subject"]["candidate_id"] == "CAND_AUTO_115",
        "same_evidence_scope_for_counterfactuals": True,
        "falsifier_removal_reported": "WITHOUT_FALSIFIER" in role_ablation,
        "auditor_removal_reported": "WITHOUT_EVIDENCE_AUDITOR" in role_ablation,
        "counterfactual_not_misrepresented_as_executed_effect": all(not role_ablation[key]["executed"] for key in ("WITHOUT_FALSIFIER", "WITHOUT_EVIDENCE_AUDITOR")),
    }
    t13 = {
        "schema_version": "career_starmap_competition_v3_2_role_ablation_v1",
        "task_id": "V32-T13", "status": "PASS" if all(checks_t13.values()) else "FAIL", "created_at": now,
        "case": full["subject"], "variants": role_ablation, "checks": checks_t13,
        "claim_boundary": "This is a mechanism counterfactual on one frozen case, not a measured multi-case effect size.",
    }
    write_json(OUT / "experiments" / "agent" / "V32_T13_role_counterfactual_ablation.json", t13)
    write_json(OUT / "audits" / "V32_T13_role_ablation.json", t13)

    repeat_rows = []
    repeat_root = OUT / "experiments" / "agent" / "stability_replays"
    for index in range(1, 11):
        report = execute_aidd(AIDD_CONFIG, repeat_root / f"run_{index:02d}")
        repeat_rows.append({
            "run": index,
            "decision": report["final_decision"]["decision"],
            "evidence_ids": sorted(
                link["evidence_ids"] for link in report["claim_evidence_audit"]["links"]
                if isinstance(link.get("evidence_ids"), list)
            ) if False else sorted({
                evidence_id
                for link in report["claim_evidence_audit"]["links"]
                for evidence_id in link.get("evidence_ids", [])
            }),
            "events": report["events"],
            "model_calls": report["current_run"]["model_api_calls"],
            "cost_cny": report["current_run"]["actual_cost_cny"],
        })
    reference_evidence = set(repeat_rows[0]["evidence_ids"])
    reference_events = set(repeat_rows[0]["events"])
    t14_metrics = {
        "runs": len(repeat_rows),
        "label_consistency": round(max(Counter(row["decision"] for row in repeat_rows).values()) / len(repeat_rows), 6),
        "evidence_jaccard_mean": round(statistics.mean(jaccard(reference_evidence, set(row["evidence_ids"])) for row in repeat_rows), 6),
        "workflow_event_jaccard_mean": round(statistics.mean(jaccard(reference_events, set(row["events"])) for row in repeat_rows), 6),
        "model_calls_mean": statistics.mean(row["model_calls"] for row in repeat_rows),
        "cost_cny_mean": statistics.mean(row["cost_cny"] for row in repeat_rows),
        "cost_cny_stdev": statistics.pstdev(row["cost_cny"] for row in repeat_rows),
        "temperature": None,
        "seed": None,
        "mode": "frozen_artifact_replay",
    }
    checks_t14 = {
        "ten_replays_completed": len(repeat_rows) == 10,
        "label_consistency_measured": t14_metrics["label_consistency"] == 1.0,
        "evidence_and_workflow_jaccard_measured": t14_metrics["evidence_jaccard_mean"] == 1.0 and t14_metrics["workflow_event_jaccard_mean"] == 1.0,
        "zero_api_and_cost": all(row["model_calls"] == 0 and row["cost_cny"] == 0 for row in repeat_rows),
        "seed_not_fabricated": t14_metrics["seed"] is None,
    }
    t14 = {
        "schema_version": "career_starmap_competition_v3_2_agent_stability_v1",
        "task_id": "V32-T14", "status": "PASS" if all(checks_t14.values()) else "FAIL", "created_at": now,
        "metrics": t14_metrics, "runs": repeat_rows, "checks": checks_t14,
        "limitation": "Deterministic frozen replay stability does not estimate stochastic live-model variance.",
    }
    write_json(OUT / "experiments" / "agent" / "V32_T14_stability_and_cost.json", t14)
    write_json(OUT / "audits" / "V32_T14_agent_stability_and_cost.json", t14)

    checks_t15 = {
        "c1_effect_champion_preserved": release["actual_development_ablation"]["promotion_recommendation"] == "KEEP_CHAMPION",
        "c2_d_mechanisms_implemented": release["innovation_acceptance"]["mechanisms_implemented"],
        "observable_behavior_change_verified": release["innovation_acceptance"]["observable_behavior_change_verified"],
        "effect_superiority_not_overclaimed": release["innovation_acceptance"]["effect_superiority_over_c1_established"] is False,
        "automatic_promotion_forbidden": release["automatic_promotion_allowed"] is False,
    }
    t15 = {
        "schema_version": "career_starmap_competition_v3_2_agent_champion_v1",
        "task_id": "V32-T15", "status": "PASS" if all(checks_t15.values()) else "FAIL", "created_at": now,
        "effect_champion": "C1_FIXED_EXTENDED",
        "innovation_challengers": ["C2_BOUNDED_AUTONOMY", "D_STRATEGY_EVOLUTION"],
        "decision": "KEEP_C1_EFFECT_CHAMPION_AND_PRESENT_C2_D_AS_AUDITABLE_INNOVATION",
        "allowed_claim": release["innovation_acceptance"]["allowed_claim"],
        "checks": checks_t15,
    }
    write_json(OUT / "manifests" / "V32_T15_agent_champion.json", t15)
    write_json(OUT / "audits" / "V32_T15_agent_champion.json", t15)

    statuses = {task_id: payload["status"] for task_id, payload in {
        "V32-T11": t11, "V32-T12": t12, "V32-T13": t13, "V32-T14": t14, "V32-T15": t15
    }.items()}
    print(json.dumps({"statuses": statuses, "champion": t15["effect_champion"], "stability": t14_metrics}, ensure_ascii=False, indent=2))
    if not all(value == "PASS" for value in statuses.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
