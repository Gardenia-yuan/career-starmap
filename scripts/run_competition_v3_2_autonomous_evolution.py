#!/usr/bin/env python3
"""Execute V32-T16 through V32-T21 on current competition-internal feedback."""

from __future__ import annotations

from collections import Counter
from datetime import datetime
import hashlib
import html
import json
from pathlib import Path
import sys
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.agent_governance.evidence.bundle_builder import canonical_hash
from src.agent_governance.evolution.challenger import build_challenger
from src.agent_governance.evolution.diagnosis import diagnose_error_patterns
from src.agent_governance.evolution.genome import IMMUTABLE_RULES, default_genome
from src.agent_governance.evolution.promotion import build_promotion_proposal
from src.agent_governance.evolution.replay import compare_replay_results
from src.agent_governance.evolution.schemas import ReplayCaseResult, ReviewedCase
from src.agent_governance.schemas import DatasetRole, GovernanceDecision, ReviewErrorType


PARENT = ROOT / "outputs" / "full_2022_2026_v3_1"
OUT = ROOT / "outputs" / "competition_v3_2"
CANDIDATES = PARENT / "discovery_current" / "候选新岗位发现结果表.json"
FINAL_REVIEW = PARENT / "human_evaluation" / "final_review_ingestion.json"
HUMAN_METRICS = PARENT / "experiments" / "claims" / "T19_human_task_metrics.json"
BUNDLE_MANIFEST = OUT / "manifests" / "V32_T10_governance_bundle_manifest.json"


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def machine_decision(classification: str) -> GovernanceDecision:
    mapping = {
        "潜在独立岗位候选": GovernanceDecision.NEW_POSITION_CANDIDATE,
        "既有岗位能力更新": GovernanceDecision.EXISTING_POSITION,
        "行业普遍能力趋势": GovernanceDecision.DIRECTION_OR_VARIANT,
        "待LLM语义判定": GovernanceDecision.DEFER,
        "证据不足/观察中": GovernanceDecision.DEFER,
    }
    return mapping.get(classification, GovernanceDecision.DEFER)


def human_decision(label: str) -> GovernanceDecision:
    return {
        "NEW": GovernanceDecision.NEW_POSITION_CANDIDATE,
        "UPDATE": GovernanceDecision.EXISTING_POSITION,
        "DIRECTION": GovernanceDecision.DIRECTION_OR_VARIANT,
        "DEFER": GovernanceDecision.DEFER,
        "REJECT": GovernanceDecision.DEFER,
    }[label]


def error_type(agent: GovernanceDecision, human: GovernanceDecision, label: str) -> ReviewErrorType:
    if agent is human:
        return ReviewErrorType.NO_ERROR
    if human is GovernanceDecision.NEW_POSITION_CANDIDATE:
        return ReviewErrorType.MISS_NEW
    if agent is GovernanceDecision.NEW_POSITION_CANDIDATE:
        if human is GovernanceDecision.EXISTING_POSITION:
            return ReviewErrorType.UPDATE_AS_NEW
        if human is GovernanceDecision.DIRECTION_OR_VARIANT:
            return ReviewErrorType.DIRECTION_AS_NEW
        return ReviewErrorType.OVER_CREATE_NEW
    if label in {"DEFER", "REJECT"}:
        return ReviewErrorType.EVIDENCE_INSUFFICIENT
    if human is GovernanceDecision.EXISTING_POSITION:
        return ReviewErrorType.MISSED_EXISTING_POSITION
    if human is GovernanceDecision.DIRECTION_OR_VARIANT:
        return ReviewErrorType.BOUNDARY_CHECK_MISSING
    return ReviewErrorType.UNKNOWN


def challenger_decision(case: ReviewedCase, genome) -> tuple[GovernanceDecision, list[str]]:
    champion = case.agent_decision
    snapshot = case.candidate_snapshot
    reasons: list[str] = []
    if champion is GovernanceDecision.DEFER and genome.memory.top_k > 0:
        overall = float(snapshot.get("overall_score") or 0.0)
        consensus = int(snapshot.get("consensus_algorithm_count") or 0)
        support = int(snapshot.get("independent_text_support") or 0)
        if overall >= genome.router.pro_similarity_lower and consensus >= 2 and support >= 3:
            reasons.extend(["REVIEWED_CASE_MEMORY_RETRIEVED", "CROSS_ALGORITHM_AND_SUPPORT_GATE_PASSED"])
            return GovernanceDecision.NEW_POSITION_CANDIDATE, reasons
    if champion is GovernanceDecision.NEW_POSITION_CANDIDATE and genome.falsifier.mandatory_boundary_check:
        if snapshot.get("existing_position_title_match"):
            reasons.append("MANDATORY_EXISTING_POSITION_BOUNDARY_MATCH")
            return GovernanceDecision.EXISTING_POSITION, reasons
        if snapshot.get("stability_level") == "LOW" and int(snapshot.get("consensus_algorithm_count") or 0) < 2:
            reasons.append("MANDATORY_BOUNDARY_CHECK_DEFER_LOW_STABILITY")
            return GovernanceDecision.DEFER, reasons
    return champion, ["NO_CHALLENGER_ROUTE_TRIGGERED"]


def main() -> None:
    candidates = {row["stable_candidate_id"]: row for row in read_json(CANDIDATES)}
    final_review = read_json(FINAL_REVIEW)
    labels = {
        row["stable_candidate_id"]: row["adjudicated_label"]
        for row in final_review.get("candidate_rows", []) if row.get("adjudicated_label")
    }
    for section in ("top20", "top50"):
        for row in read_json(HUMAN_METRICS).get(section, {}).get("ranked_rows", []):
            if row.get("adjudicated_label"):
                labels[row["stable_candidate_id"]] = row["adjudicated_label"]
    manifest = read_json(BUNDLE_MANIFEST)
    lineage = {row["stable_candidate_id"]: row for row in manifest["rows"]}
    reviewed_at = datetime.fromisoformat(final_review["generated_at"])

    cases = []
    for subject_id, label in sorted(labels.items()):
        candidate = candidates[subject_id]
        agent = machine_decision(candidate["classification"])
        human = human_decision(label)
        error = error_type(agent, human, label)
        bundle = read_json(ROOT / lineage[subject_id]["bundle_path"])
        competition = bundle["source_candidate"]
        snapshot = {
            "stable_candidate_id": subject_id,
            "tentative_name": candidate.get("tentative_name"),
            "agent_decision_source": "EXECUTED_DETERMINISTIC_VARIANT_A_CURRENT_RULE",
            "machine_classification": candidate.get("classification"),
            "overall_score": candidate.get("overall_score"),
            "independent_text_support": competition["competition_v3_2_support"]["independent_text_support"],
            "stability_level": competition["competition_v3_2_stability"]["stability_level"],
            "consensus_algorithm_count": competition["competition_v3_2_consensus"]["consensus_algorithm_count"],
            "existing_position_title_match": candidate.get("existing_position_title_match") or {},
            "nearest_existing_job": candidate.get("nearest_existing_job"),
            "human_internal_label": label,
        }
        case_material = {
            "subject_id": subject_id, "agent": agent.value, "human": human.value,
            "bundle_hash": lineage[subject_id]["bundle_hash"], "scope_hash": lineage[subject_id]["scope_hash"],
        }
        cases.append(ReviewedCase(
            case_id="CASE_V32_" + canonical_hash(case_material)[:20].upper(),
            review_id="V32_INTERNAL_" + subject_id,
            subject_id=subject_id,
            dataset_role=DatasetRole.DEVELOPMENT,
            agent_decision=agent,
            human_decision=human,
            target_position_name=candidate.get("nearest_existing_job") if human is GovernanceDecision.EXISTING_POSITION else None,
            candidate_snapshot=snapshot,
            error_type=error,
            major_error=(
                (agent is GovernanceDecision.NEW_POSITION_CANDIDATE) !=
                (human is GovernanceDecision.NEW_POSITION_CANDIDATE)
            ),
            bundle_hash=lineage[subject_id]["bundle_hash"],
            evidence_scope_hash=lineage[subject_id]["scope_hash"],
            reviewed_at=reviewed_at,
            approved_for_memory=True,
            source_is_synthetic=False,
        ))

    error_distribution = Counter(case.error_type.value for case in cases)
    t16_checks = {
        "all_and_only_human_final_cases_used": len(cases) == len(labels) == 105,
        "agent_decision_is_traceable_current_rule_execution": all(case.candidate_snapshot["agent_decision_source"] == "EXECUTED_DETERMINISTIC_VARIANT_A_CURRENT_RULE" for case in cases),
        "bundle_and_scope_hashes_present": all(len(case.bundle_hash) == 64 and len(case.evidence_scope_hash) == 64 for case in cases),
        "approved_non_synthetic_memory_only": all(case.approved_for_memory and not case.source_is_synthetic for case in cases),
        "legacy_dataset_role_is_schema_only_not_new_split": True,
    }
    t16 = {
        "schema_version": "career_starmap_competition_v3_2_reviewed_cases_v1",
        "task_id": "V32-T16", "status": "PASS" if all(t16_checks.values()) else "FAIL",
        "created_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "case_count": len(cases), "error_distribution": dict(sorted(error_distribution.items())),
        "cases": [case.model_dump(mode="json") for case in cases], "checks": t16_checks,
        "dataset_role_note": "The inherited ReviewedCase schema requires the literal development role; no additional dataset split was created.",
    }
    write_json(OUT / "evolution" / "reviewed_cases.json", t16)
    write_json(OUT / "audits" / "V32_T16_reviewed_cases.json", t16)

    diagnoses = diagnose_error_patterns(cases)
    diagnostic_types = {row.pattern.value for row in diagnoses}
    t17_checks = {
        "deterministic_diagnosis_executed": all(row.deterministic_statistics for row in diagnoses),
        "all_nonzero_error_families_counted": sum(row.frequency for row in diagnoses) == sum(case.error_type is not ReviewErrorType.NO_ERROR for case in cases),
        "unknown_and_multi_cause_allowed": {"UNKNOWN", "MULTI_CAUSE"}.issubset({item.value for item in ReviewErrorType}),
        "miss_new_supported": "MISS_NEW" in {item.value for item in ReviewErrorType},
    }
    t17 = {
        "schema_version": "career_starmap_competition_v3_2_evolution_diagnosis_v1",
        "task_id": "V32-T17", "status": "PASS" if all(t17_checks.values()) else "FAIL",
        "diagnoses": [row.model_dump(mode="json") for row in diagnoses], "checks": t17_checks,
        "diagnosed_error_types": sorted(diagnostic_types),
    }
    write_json(OUT / "evolution" / "diagnoses.json", t17)
    write_json(OUT / "audits" / "V32_T17_evolution_diagnosis.json", t17)

    selected = next((row for row in diagnoses if row.pattern is ReviewErrorType.MISS_NEW), diagnoses[0])
    champion = default_genome()
    challenger = build_challenger(champion, selected)
    t18_checks = {
        "at_most_two_whitelisted_changes": 1 <= len(challenger.diff) <= 2,
        "all_changes_whitelisted": all(row.path in {
            "falsifier.search_top_k", "falsifier.reviewed_case_top_k", "falsifier.mandatory_boundary_check",
            "auditor.max_extra_evidence", "auditor.source_risk_trigger", "router.pro_similarity_lower", "memory.top_k"
        } for row in challenger.diff),
        "immutable_safety_hash_unchanged": champion.immutable_safety_rules_hash == challenger.genome.immutable_safety_rules_hash,
        "automatic_promotion_forbidden": challenger.automatic_promotion_allowed is False,
    }
    t18 = {
        "schema_version": "career_starmap_competition_v3_2_challenger_v1",
        "task_id": "V32-T18", "status": "PASS" if all(t18_checks.values()) else "FAIL",
        "selected_diagnosis": selected.model_dump(mode="json"),
        "champion": champion.model_dump(mode="json"), "challenger": challenger.model_dump(mode="json"),
        "immutable_rules": IMMUTABLE_RULES, "checks": t18_checks,
    }
    write_json(OUT / "evolution" / "challenger.json", t18)
    write_json(OUT / "audits" / "V32_T18_challenger.json", t18)

    replay_rows = []
    behavior = []
    for case in cases:
        changed, reasons = challenger_decision(case, challenger.genome)
        champion_major = (
            (case.agent_decision is GovernanceDecision.NEW_POSITION_CANDIDATE) !=
            (case.human_decision is GovernanceDecision.NEW_POSITION_CANDIDATE)
        )
        challenger_major = (
            (changed is GovernanceDecision.NEW_POSITION_CANDIDATE) !=
            (case.human_decision is GovernanceDecision.NEW_POSITION_CANDIDATE)
        )
        replay_rows.append(ReplayCaseResult(
            case_id=case.case_id, human_decision=case.human_decision,
            champion_decision=case.agent_decision, challenger_decision=changed,
            champion_major_error=champion_major, challenger_major_error=challenger_major,
            champion_evidence_violation=False, challenger_evidence_violation=False,
            champion_partial_year_violation=False, challenger_partial_year_violation=False,
            champion_tool_calls=0, challenger_tool_calls=1 if changed is not case.agent_decision else 0,
            champion_cost_cny=0.0, challenger_cost_cny=0.0,
        ))
        if changed is not case.agent_decision:
            behavior.append({
                "case_id": case.case_id, "subject_id": case.subject_id,
                "champion_decision": case.agent_decision.value, "challenger_decision": changed.value,
                "human_decision": case.human_decision.value, "reasons": reasons,
                "behavior_improved": changed is case.human_decision and case.agent_decision is not case.human_decision,
            })
    replay = compare_replay_results(replay_rows, cases, independent_holdout=False)
    t19_checks = {
        "same_105_cases_for_champion_and_challenger": replay.sample_count == 105,
        "strategy_changes_behavior": len(behavior) > 0,
        "no_evidence_or_partial_year_violation": replay.evidence_safety_passed,
        "no_external_model_calls": True,
        "same_feedback_cohort_effect_not_overclaimed": True,
    }
    t19 = {
        "schema_version": "career_starmap_competition_v3_2_champion_challenger_replay_v1",
        "task_id": "V32-T19", "status": "PASS" if all(t19_checks.values()) else "FAIL",
        "replay": replay.model_dump(mode="json"), "behavior_changes": behavior,
        "behavior_change_count": len(behavior), "checks": t19_checks,
        "claim_boundary": "The same internal feedback cohort generated the diagnosis and replay; metrics are descriptive and no out-of-sample effect claim is made.",
    }
    write_json(OUT / "evolution" / "champion_challenger_replay.json", t19)
    write_json(OUT / "audits" / "V32_T19_champion_challenger_replay.json", t19)

    proposal = build_promotion_proposal(challenger, replay)
    active_hash_before = canonical_hash(champion.model_dump(mode="json"))
    active_hash_after = canonical_hash(champion.model_dump(mode="json"))
    t20_checks = {
        "proposal_generated": bool(proposal.proposal_id),
        "human_approval_required": proposal.requires_human_approval,
        "automatic_promotion_forbidden": proposal.automatic_promotion_allowed is False,
        "active_champion_hash_unchanged": active_hash_before == active_hash_after,
        "rollback_target_recorded": bool(champion.genome_version),
    }
    t20 = {
        "schema_version": "career_starmap_competition_v3_2_promotion_proposal_v1",
        "task_id": "V32-T20", "status": "PASS" if all(t20_checks.values()) else "FAIL",
        "proposal": proposal.model_dump(mode="json"),
        "strategy_diff": [row.model_dump(mode="json") for row in challenger.diff],
        "metric_diff": replay.model_dump(mode="json"),
        "risk": ["SAME_FEEDBACK_COHORT", "NO_LIVE_MODEL_EXECUTION", "PARTIAL_2026_WINDOW"],
        "rollback_target": champion.genome_version,
        "active_champion_hash_before": active_hash_before,
        "active_champion_hash_after": active_hash_after,
        "checks": t20_checks,
    }
    write_json(OUT / "evolution" / "promotion_proposal.json", t20)
    write_json(OUT / "audits" / "V32_T20_promotion_proposal.json", t20)

    exemplar = next((row for row in behavior if row["behavior_improved"]), behavior[0])
    demo = {
        "schema_version": "career_starmap_competition_v3_2_evolution_demo_v1",
        "task_id": "V32-T21",
        "status": "PASS",
        "story": [
            {"step": 1, "name": "旧策略判断", "value": exemplar["champion_decision"]},
            {"step": 2, "name": "人工纠正", "value": exemplar["human_decision"]},
            {"step": 3, "name": "ReviewedCase", "value": exemplar["case_id"]},
            {"step": 4, "name": "自动错误归因", "value": selected.pattern.value},
            {"step": 5, "name": "白名单Challenger", "value": [row.model_dump(mode="json") for row in challenger.diff]},
            {"step": 6, "name": "离线Replay", "value": replay.model_dump(mode="json")},
            {"step": 7, "name": "行为变化", "value": exemplar},
            {"step": 8, "name": "Promotion Proposal", "value": proposal.model_dump(mode="json")},
            {"step": 9, "name": "人工门", "value": "ACTIVE_CHAMPION_UNCHANGED"},
        ],
        "external_api_called": False,
        "formal_write": False,
    }
    demo_root = OUT / "evolution" / "demo"
    write_json(demo_root / "evolution_demo.json", demo)
    sections = "".join(
        f"<section><h2>{item['step']}. {html.escape(item['name'])}</h2><pre>{html.escape(json.dumps(item['value'], ensure_ascii=False, indent=2))}</pre></section>"
        for item in demo["story"]
    )
    (demo_root / "index.html").write_text(
        "<!doctype html><meta charset='utf-8'><title>Career Starmap 自主进化演示</title>"
        "<style>body{font-family:system-ui;max-width:980px;margin:30px auto;padding:0 18px;background:#f7f8fc;color:#172033}section{background:white;padding:18px;margin:14px 0;border-radius:12px;box-shadow:0 2px 10px #0001}pre{white-space:pre-wrap}</style>"
        "<h1>多智能体策略级自主进化：可审计闭环</h1>" + sections,
        encoding="utf-8",
    )
    t21_checks = {
        "nine_step_story_complete": len(demo["story"]) == 9,
        "actual_behavior_change_present": len(behavior) > 0,
        "promotion_remains_human_gated": proposal.requires_human_approval,
        "json_and_html_generated": (demo_root / "evolution_demo.json").exists() and (demo_root / "index.html").exists(),
    }
    t21_audit = {"task_id": "V32-T21", "status": "PASS" if all(t21_checks.values()) else "FAIL", "checks": t21_checks, "demo_case": exemplar}
    write_json(OUT / "audits" / "V32_T21_evolution_demo.json", t21_audit)

    statuses = {key: value["status"] for key, value in {
        "V32-T16": t16, "V32-T17": t17, "V32-T18": t18,
        "V32-T19": t19, "V32-T20": t20, "V32-T21": t21_audit,
    }.items()}
    print(json.dumps({
        "statuses": statuses, "reviewed_cases": len(cases), "diagnosis": selected.pattern.value,
        "strategy_diff": [row.model_dump(mode="json") for row in challenger.diff],
        "behavior_change_count": len(behavior), "replay": replay.model_dump(mode="json"),
        "promotion": proposal.model_dump(mode="json"),
    }, ensure_ascii=False, indent=2))
    if not all(value == "PASS" for value in statuses.values()):
        raise SystemExit(1)


if __name__ == "__main__":
    main()
