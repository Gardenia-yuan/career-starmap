#!/usr/bin/env python3
"""Build V32-T07 candidate evidence from three fair community backends."""

from __future__ import annotations

from collections import Counter, defaultdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.run_community_algorithm_experiments import apply_support_contract, load_target_units, normalize_partition
from src.discovery.community_backends import CommunityRunConfig, get_community_backend
from src.discovery.new_job_discovery import DiscoveryConfig


PARENT = ROOT / "outputs" / "full_2022_2026_v3_1"
GRAPH = PARENT / "discovery_current" / "目标窗口技能共现图.json"
RUNTIME = PARENT / "discovery_current" / "运行元数据.json"
CLUSTERS = PARENT / "discovery_current" / "目标窗口能力簇.json"
CANDIDATES = PARENT / "discovery_current" / "候选新岗位发现结果表.json"
HUMAN = PARENT / "human_evaluation" / "final_review_ingestion.json"
HUMAN_METRICS = PARENT / "experiments" / "claims" / "T19_human_task_metrics.json"
PROTOCOL = ROOT / "config" / "competition_v3_2_protocol.json"
OUT = ROOT / "outputs" / "competition_v3_2"
STABILITY = OUT / "experiments" / "stability" / "candidate_stability.json"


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


def weighted_jaccard(left: set[str], right: set[str], weights: dict[str, float]) -> float:
    union = left | right
    return (
        sum(weights.get(node, 1.0) for node in left & right)
        / max(sum(weights.get(node, 1.0) for node in union), 1e-12)
    )


def main() -> None:
    protocol = read_json(PROTOCOL)
    graph_payload = read_json(GRAPH)
    runtime = read_json(RUNTIME)["config"]
    cluster_skills = {row["cluster_id"]: set(row["skills"]) for row in read_json(CLUSTERS)}
    candidates = read_json(CANDIDATES)
    human_labels = {
        row["stable_candidate_id"]: row.get("adjudicated_label")
        for row in read_json(HUMAN).get("candidate_rows", [])
        if row.get("stable_candidate_id")
    }
    for section in ("top20", "top50"):
        for row in read_json(HUMAN_METRICS).get(section, {}).get("ranked_rows", []):
            if row.get("stable_candidate_id") and row.get("adjudicated_label"):
                human_labels[row["stable_candidate_id"]] = row["adjudicated_label"]
    stability_by_id = {
        row["stable_candidate_id"]: row
        for row in read_json(STABILITY).get("candidates", [])
    }
    names = {row["skill_id"]: row["skill_name"] for row in graph_payload["nodes"]}
    ids_by_name = {name: node for node, name in names.items()}
    idf = {row["skill_id"]: float(row.get("idf") or 1.0) for row in graph_payload["nodes"]}
    adjacency: dict[str, dict[str, float]] = {node: {} for node in names}
    for edge in graph_payload["edges"]:
        left, right, weight = edge["source"], edge["target"], float(edge["weight"])
        adjacency[left][right] = weight
        adjacency[right][left] = weight

    target_units = load_target_units(2026)
    config = DiscoveryConfig(
        min_cluster_support=int(runtime["min_cluster_support"]),
        min_candidate_support=int(runtime["min_candidate_support"]),
        min_candidate_companies=int(runtime["min_candidate_companies"]),
        enforce_effective_company_gate=bool(runtime["enforce_effective_company_gate"]),
    )
    run_config = CommunityRunConfig(resolution=1.0, seed=2026, weight_field="weight")
    split_resolutions = [float(value) for value in runtime["oversized_split_resolutions"]]
    groups_by_backend: dict[str, list[set[str]]] = {}
    backend_meta: dict[str, Any] = {}
    graph_hash_before = sha256(GRAPH)
    for backend_name in protocol["community_backends"]:
        run = get_community_backend(backend_name).detect(adjacency, run_config)
        normalized = normalize_partition(
            [set(group) for group in run.communities], adjacency, split_resolutions
        )
        retained, _ = apply_support_contract(normalized, target_units, config)
        groups_by_backend[backend_name] = retained
        backend_meta[backend_name] = {
            "raw_community_count": run.community_count,
            "normalized_supported_candidate_count": len(retained),
            "partition_sha256": run.partition_sha256,
            "runtime_seconds": round(run.runtime_seconds, 6),
        }

    rows = []
    for rank, candidate in enumerate(candidates, start=1):
        candidate_id = candidate["stable_candidate_id"]
        reference = cluster_skills[candidate["source_cluster_id"]]
        core = {
            ids_by_name[name] for name in candidate.get("required_skills", []) if name in ids_by_name
        }
        alignments: dict[str, Any] = {}
        matched_backends = []
        for backend_name, groups in groups_by_backend.items():
            scored = []
            for group in groups:
                similarity = weighted_jaccard(reference, group, idf)
                core_coverage = len(core & group) / max(len(core), 1)
                scored.append((similarity, core_coverage, -len(group), group))
            similarity, core_coverage, _, best = max(scored, key=lambda item: item[:3]) if scored else (0.0, 0.0, 0, set())
            matched = similarity >= 0.50 or (core_coverage >= 0.80 and similarity >= 0.25)
            if matched:
                matched_backends.append(backend_name)
            alignments[backend_name] = {
                "matched": matched,
                "weighted_jaccard": round(similarity, 6),
                "core_skill_coverage": round(core_coverage, 6),
                "matched_community_size": len(best),
                "matched_skill_names_preview": [names[node] for node in sorted(best & reference)[:12]],
            }
        best_backend = max(
            alignments,
            key=lambda name: (
                alignments[name]["weighted_jaccard"],
                alignments[name]["core_skill_coverage"],
                name,
            ),
        )
        rows.append({
            "stable_candidate_id": candidate_id,
            "global_score_rank": rank,
            "source_cluster_id": candidate["source_cluster_id"],
            "source_channel": candidate["cluster_method"],
            "human_adjudicated_label": human_labels.get(candidate_id),
            "bootstrap_stability_level": stability_by_id[candidate_id]["stability_level"],
            "bootstrap_community_stability": stability_by_id[candidate_id]["community_stability"],
            "consensus_algorithm_count": len(matched_backends),
            "matched_algorithms": matched_backends,
            "best_match_algorithm": best_backend,
            "best_match_weighted_jaccard": alignments[best_backend]["weighted_jaccard"],
            "cross_algorithm_stable": len(matched_backends) >= 2,
            "alignment_by_algorithm": alignments,
            "score_integration": "EVIDENCE_ONLY_NOT_ADDED_TO_UNIFIED_5D_SCORE",
        })

    reviewed = [row for row in rows if row["human_adjudicated_label"]]
    label_stats: dict[str, dict[str, Any]] = {}
    for label in sorted({row["human_adjudicated_label"] for row in reviewed}):
        selected = [row for row in reviewed if row["human_adjudicated_label"] == label]
        label_stats[label] = {
            "reviewed_count": len(selected),
            "cross_algorithm_stable_count": sum(row["cross_algorithm_stable"] for row in selected),
            "cross_algorithm_stable_rate": round(
                sum(row["cross_algorithm_stable"] for row in selected) / len(selected), 6
            ),
            "mean_consensus_algorithm_count": round(
                statistics_mean(row["consensus_algorithm_count"] for row in selected), 6
            ),
        }
    consensus_distribution = Counter(row["consensus_algorithm_count"] for row in rows)
    stability_stats = {}
    for level in ("HIGH", "MEDIUM", "LOW"):
        selected = [row for row in rows if row["bootstrap_stability_level"] == level]
        stability_stats[level] = {
            "candidate_count": len(selected),
            "cross_algorithm_stable_count": sum(row["cross_algorithm_stable"] for row in selected),
            "cross_algorithm_stable_rate": round(
                sum(row["cross_algorithm_stable"] for row in selected) / max(len(selected), 1), 6
            ),
        }
    actionable_labels = {"NEW", "UPDATE", "DIRECTION"}
    reviewed_cross = [row for row in reviewed if row["cross_algorithm_stable"]]
    reviewed_non_cross = [row for row in reviewed if not row["cross_algorithm_stable"]]
    governance_yield = {
        "definition": "internal labels NEW/UPDATE/DIRECTION",
        "cross_algorithm_stable": {
            "reviewed_count": len(reviewed_cross),
            "actionable_count": sum(row["human_adjudicated_label"] in actionable_labels for row in reviewed_cross),
            "actionable_rate": round(
                sum(row["human_adjudicated_label"] in actionable_labels for row in reviewed_cross)
                / max(len(reviewed_cross), 1), 6
            ),
        },
        "not_cross_algorithm_stable": {
            "reviewed_count": len(reviewed_non_cross),
            "actionable_count": sum(row["human_adjudicated_label"] in actionable_labels for row in reviewed_non_cross),
            "actionable_rate": round(
                sum(row["human_adjudicated_label"] in actionable_labels for row in reviewed_non_cross)
                / max(len(reviewed_non_cross), 1), 6
            ),
        },
    }
    checks = {
        "three_backends_share_fair_contract": len(groups_by_backend) == 3,
        "current_backend_reproduces_156_supported_candidates": (
            len(groups_by_backend["current_deterministic_louvain_first_phase"]) == 156
        ),
        "all_164_candidates_aligned": len(rows) == 164,
        "weighted_jaccard_and_core_coverage_both_persisted": all(
            all("weighted_jaccard" in value and "core_skill_coverage" in value for value in row["alignment_by_algorithm"].values())
            for row in rows
        ),
        "consensus_is_evidence_only": all(
            row["score_integration"] == "EVIDENCE_ONLY_NOT_ADDED_TO_UNIFIED_5D_SCORE" for row in rows
        ),
        "existing_internal_human_labels_reused": len(reviewed) > 0,
        "frozen_graph_not_modified": graph_hash_before == sha256(GRAPH),
    }
    status = "PASS" if all(checks.values()) else "FAIL"
    payload = {
        "schema_version": "career_starmap_competition_v3_2_cross_algorithm_consensus_v1",
        "task_id": "V32-T07",
        "status": status,
        "created_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "alignment_contract": {
            "same_graph_weight_resolution_seed": True,
            "weighted_jaccard_weights": "frozen graph IDF",
            "matched": "weighted Jaccard >= 0.50 OR (core coverage >= 0.80 AND weighted Jaccard >= 0.25)",
            "cross_algorithm_stable": "matched by at least two of three algorithms",
            "score_integration": False,
        },
        "backend_meta": backend_meta,
        "summary": {
            "candidate_count": len(rows),
            "cross_algorithm_stable_count": sum(row["cross_algorithm_stable"] for row in rows),
            "consensus_count_distribution": {str(key): value for key, value in sorted(consensus_distribution.items())},
            "reviewed_candidate_count": len(reviewed),
            "reviewed_label_analysis": label_stats,
            "bootstrap_stability_analysis": stability_stats,
            "internal_governance_yield_analysis": governance_yield,
        },
        "candidates": rows,
        "checks": checks,
        "claim_boundary": "Consensus is supporting evidence, not proof of semantic correctness and not a sixth score dimension.",
    }
    write_json(OUT / "experiments" / "community_algorithms" / "candidate_cross_algorithm_consensus.json", payload)
    write_json(OUT / "audits" / "V32_T07_cross_algorithm_consensus.json", payload)
    print(json.dumps({"task_id": "V32-T07", "status": status, "summary": payload["summary"], "checks": checks}, ensure_ascii=False, indent=2))
    if status != "PASS":
        raise SystemExit(1)


def statistics_mean(values) -> float:
    materialized = list(values)
    return sum(materialized) / len(materialized) if materialized else 0.0


if __name__ == "__main__":
    main()
