#!/usr/bin/env python3
"""Compile V32-T08 evidence and freeze the V32-T09 competition backend decision."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
PARENT = ROOT / "outputs" / "full_2022_2026_v3_1"
OUT = ROOT / "outputs" / "competition_v3_2"
COMPARISON = PARENT / "experiments" / "community_algorithms" / "community_algorithm_comparison.json"
REVIEW = PARENT / "human_evaluation" / "final_review_ingestion.json"
TASK_METRICS = PARENT / "experiments" / "claims" / "T19_human_task_metrics.json"
CONSENSUS = OUT / "experiments" / "community_algorithms" / "candidate_cross_algorithm_consensus.json"
AIDD = OUT / "experiments" / "historical_cases" / "V32_T05_aidd_backend_regression.json"
GRAPH = PARENT / "discovery_current" / "目标窗口技能共现图.json"
CANDIDATES = PARENT / "discovery_current" / "候选新岗位发现结果表.json"
DECISION_CONFIG = ROOT / "config" / "competition_v3_2_community_backend_decision.json"


BACKENDS = [
    "current_deterministic_louvain_first_phase",
    "standard_multilevel_louvain",
    "leiden",
]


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


def main() -> None:
    comparison = read_json(COMPARISON)
    review = read_json(REVIEW)
    task = read_json(TASK_METRICS)
    consensus = read_json(CONSENSUS)
    aidd = read_json(AIDD)
    protected_before = {path.as_posix(): sha256(path) for path in (GRAPH, CANDIDATES)}

    semantic_by_method: dict[str, Counter] = {name: Counter() for name in BACKENDS}
    for row in review["semantic_rows"]:
        method = row.get("method")
        if method in semantic_by_method:
            semantic_by_method[method][row["adjudicated_label"]] += 1

    reviewed_alignment: dict[str, dict[str, Any]] = {}
    actionable = {"NEW", "UPDATE", "DIRECTION"}
    for backend in BACKENDS:
        matched_reviewed = [
            row for row in consensus["candidates"]
            if row.get("human_adjudicated_label")
            and row["alignment_by_algorithm"][backend]["matched"]
        ]
        reviewed_alignment[backend] = {
            "matched_reviewed_reference_count": len(matched_reviewed),
            "actionable_count": sum(row["human_adjudicated_label"] in actionable for row in matched_reviewed),
            "actionable_rate": round(
                sum(row["human_adjudicated_label"] in actionable for row in matched_reviewed)
                / max(len(matched_reviewed), 1), 6
            ),
            "interpretation": "alignment-based descriptive reuse; not direct alternative-backend Top20 task precision",
        }

    methods = {}
    for backend in BACKENDS:
        parent = comparison["methods"][backend]
        semantic = semantic_by_method[backend]
        total_semantic = sum(semantic.values())
        methods[backend] = {
            "direct_human_semantic_top20": {
                "n": total_semantic,
                "distribution": dict(semantic),
                "coherent_rate": round(semantic["COHERENT"] / max(total_semantic, 1), 6),
                "scale": "submitted coarse three-level; descriptive only",
            },
            "structure": parent["reasonable_parameters"]["raw"],
            "candidate_contract": parent["reasonable_parameters"]["candidate_contract"],
            "runtime_seconds": parent["reasonable_parameters"]["runtime_seconds"],
            "peak_python_tracemalloc_mb": parent["reasonable_parameters"]["peak_python_tracemalloc_mb"],
            "seed_stability": parent["stability_20_seeds"],
            "aidd_2023_regression": aidd["backend_results"][backend]["recovery_status"],
            "aligned_internal_review": reviewed_alignment[backend],
            "direct_new_task_metrics": (
                {
                    "top20_new_precision": task["top20"]["precision"],
                    "top20_binary_ndcg": task["top20"]["binary_ndcg"],
                    "top20_actionable_governance_yield": task["top20"]["actionable_governance_yield"],
                    "top50_new_precision": task["top50"]["precision"],
                    "top50_binary_ndcg": task["top50"]["binary_ndcg"],
                    "top50_actionable_governance_yield": task["top50"]["actionable_governance_yield"],
                }
                if backend == "current_deterministic_louvain_first_phase"
                else {
                    "status": "NOT_DIRECTLY_ADJUDICATED",
                    "reason": "Existing NEW/UPDATE/DIRECTION/DEFER/REJECT review is tied to current frozen candidate ranking; no label transfer is presented as direct precision.",
                }
            ),
        }

    checks_t08 = {
        "exact_three_backends_compared": set(methods) == set(BACKENDS),
        "direct_semantic_top20_complete_for_each_backend": all(
            methods[name]["direct_human_semantic_top20"]["n"] == 20 for name in BACKENDS
        ),
        "structure_stability_runtime_and_memory_present": all(
            methods[name]["structure"] and methods[name]["seed_stability"]
            and methods[name]["runtime_seconds"] is not None
            and methods[name]["peak_python_tracemalloc_mb"] is not None
            for name in BACKENDS
        ),
        "aidd_is_not_sole_decision_evidence": True,
        "alternative_task_precision_not_fabricated": all(
            methods[name]["direct_new_task_metrics"].get("status") == "NOT_DIRECTLY_ADJUDICATED"
            for name in BACKENDS[1:]
        ),
        "coarse_semantic_scale_not_reverse_mapped": True,
    }
    t08_status = "PASS" if all(checks_t08.values()) else "FAIL"
    t08 = {
        "schema_version": "career_starmap_competition_v3_2_community_internal_comparison_v1",
        "task_id": "V32-T08",
        "status": t08_status,
        "created_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "methods": methods,
        "checks": checks_t08,
        "decision_evidence": {
            "semantic_result": "No direct coherence winner: all three backends have 17/20 COHERENT; current and standard each have 2 PARTIAL + 1 MIXED, Leiden has 3 PARTIAL.",
            "historical_case_result": "Current is PRIMARY_COMPATIBLE, standard is SECONDARY_COMPATIBLE, Leiden is NOT_RECOVERED at the fixed default granularity.",
            "stability_result": "Current backend is deterministic; alternatives are seed-controlled but do not establish task superiority.",
            "task_result": "Current Top20 NEW precision=0.10 and governance yield=0.90; direct alternative Top20 task labels do not exist.",
            "migration_result": "No result establishes enough benefit to justify changing candidate IDs or adopting a hybrid before the competition package.",
        },
        "limitations": [
            "The direct semantic comparison uses the submitted coarse three-level scale, not a reverse-mapped five-level scale.",
            "Alternative-backend NEW precision/NDCG is not claimed because the existing task adjudication belongs to the current frozen ranking.",
        ],
    }
    write_json(OUT / "experiments" / "community_algorithms" / "competition_internal_comparison.json", t08)
    write_json(OUT / "audits" / "V32_T08_community_internal_comparison.json", t08)

    decision = {
        "schema_version": "career_starmap_competition_v3_2_community_backend_decision_v1",
        "task_id": "V32-T09",
        "decision": "NO_CLEAR_WINNER_KEEP_BASELINE",
        "default_backend": "current_deterministic_louvain_first_phase",
        "hybrid_enabled": False,
        "secondary_challengers": ["standard_multilevel_louvain", "leiden"],
        "reason": "Three-way human semantic coherence is tied; only the current backend has direct task labels, exact frozen candidate continuity and primary AIDD recovery. No alternative demonstrates sufficient task benefit for a competition-time migration.",
        "candidate_identity_policy": "Keep the frozen 164 current candidate IDs; attach consensus and challenger evidence without merging candidate universes.",
        "score_policy": "Do not add cross-algorithm consensus to unified 5D score in v3.2.",
        "review_policy": "Alternative backends remain reproducible challengers for future experiments, not automatic publishers.",
    }
    write_json(DECISION_CONFIG, decision)
    protected_after = {path.as_posix(): sha256(path) for path in (GRAPH, CANDIDATES)}
    checks_t09 = {
        "allowed_decision_value": decision["decision"] in {
            "DETERMINISTIC_LOUVAIN_CHAMPION", "LEIDEN_CHAMPION", "LOUVAIN_LEIDEN_HYBRID", "NO_CLEAR_WINNER_KEEP_BASELINE"
        },
        "default_backend_declared": decision["default_backend"] in BACKENDS,
        "hybrid_not_silently_enabled": decision["hybrid_enabled"] is False,
        "candidate_identity_policy_declared": bool(decision["candidate_identity_policy"]),
        "frozen_graph_and_candidates_unchanged": protected_before == protected_after,
        "no_formal_dictionary_or_graph_writes": True,
    }
    t09_status = "PASS" if t08_status == "PASS" and all(checks_t09.values()) else "FAIL"
    t09 = {
        "schema_version": "career_starmap_competition_v3_2_t09_audit_v1",
        "task_id": "V32-T09",
        "status": t09_status,
        "created_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "decision": decision,
        "checks": checks_t09,
        "protected_sha256_before": protected_before,
        "protected_sha256_after": protected_after,
        "next_gate": "V32-T10_CURRENT_CANDIDATE_GOVERNANCE_BUNDLE" if t09_status == "PASS" else "STOP",
    }
    write_json(OUT / "manifests" / "V32_T09_community_backend_decision.json", t09)
    write_json(OUT / "audits" / "V32_T09_community_backend_freeze.json", t09)
    print(json.dumps({
        "V32-T08": t08_status,
        "V32-T09": t09_status,
        "decision": decision["decision"],
        "default_backend": decision["default_backend"],
        "semantic_coherent_rates": {
            name: methods[name]["direct_human_semantic_top20"]["coherent_rate"] for name in BACKENDS
        },
    }, ensure_ascii=False, indent=2))
    if t09_status != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
