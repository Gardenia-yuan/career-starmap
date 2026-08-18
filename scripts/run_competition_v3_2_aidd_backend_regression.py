#!/usr/bin/env python3
"""Run V32-T05: generic historical-case alignment on the frozen 2023 AIDD case."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
from typing import Any, Iterable


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.discovery.community_backends import CommunityRunConfig, get_community_backend


PROTOCOL = ROOT / "config" / "competition_v3_2_protocol.json"
CASE = ROOT / "outputs" / "p8_competition_evidence_v1" / "p8_case_data_aidd.json"
GRAPH = ROOT / "outputs" / "discovery_phase0_to4_v3" / "validation_run_bge" / "p4_aidd_strict_replay_2023" / "目标窗口技能共现图.json"
CLUSTERS = ROOT / "outputs" / "discovery_phase0_to4_v3" / "validation_run_bge" / "p4_aidd_strict_replay_2023" / "目标窗口能力簇.json"
CANDIDATES = ROOT / "outputs" / "discovery_phase0_to4_v3" / "validation_run_bge" / "p4_aidd_strict_replay_2023" / "候选新岗位发现结果表.json"
RUNTIME = ROOT / "outputs" / "discovery_phase0_to4_v3" / "validation_run_bge" / "p4_aidd_strict_replay_2023" / "运行元数据.json"
OUT = ROOT / "outputs" / "competition_v3_2"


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
    if not union:
        return 1.0
    denominator = sum(weights.get(node, 1.0) for node in union)
    numerator = sum(weights.get(node, 1.0) for node in left & right)
    return numerator / denominator if denominator else 0.0


def best_alignment(
    reference: set[str], core: set[str], communities: Iterable[Iterable[str]], weights: dict[str, float]
) -> dict[str, Any]:
    rows = []
    for community in communities:
        group = set(community)
        coverage = len(group & core) / max(len(core), 1)
        jaccard = weighted_jaccard(reference, group, weights)
        rows.append((jaccard, coverage, -len(group), group))
    jaccard, coverage, _, group = max(rows, key=lambda row: row[:3])
    if coverage >= 0.8 and jaccard >= 0.5:
        status = "PRIMARY_COMPATIBLE"
    elif coverage >= 0.6 and jaccard >= 0.1:
        status = "SECONDARY_COMPATIBLE"
    else:
        status = "NOT_RECOVERED"
    return {
        "recovery_status": status,
        "weighted_jaccard": round(jaccard, 6),
        "core_skill_coverage": round(coverage, 6),
        "matched_community_size": len(group),
        "reference_intersection": sorted(reference & group),
        "core_intersection": sorted(core & group),
        "matched_skill_ids": sorted(group),
    }


def main() -> None:
    protocol = read_json(PROTOCOL)
    case = read_json(CASE)
    graph_payload = read_json(GRAPH)
    runtime = read_json(RUNTIME)
    clusters = read_json(CLUSTERS)
    candidates = read_json(CANDIDATES)
    source = next(
        row for row in candidates if row.get("stable_candidate_id") == case["stable_candidate_id"]
    )
    reference_cluster = next(row for row in clusters if row["cluster_id"] == source["source_cluster_id"])

    node_by_name = {row["skill_name"]: row["skill_id"] for row in graph_payload["nodes"]}
    name_by_node = {row["skill_id"]: row["skill_name"] for row in graph_payload["nodes"]}
    weights = {row["skill_id"]: float(row.get("idf") or 1.0) for row in graph_payload["nodes"]}
    adjacency: dict[str, dict[str, float]] = {node: {} for node in name_by_node}
    for edge in graph_payload["edges"]:
        left, right, weight = edge["source"], edge["target"], float(edge["weight"])
        adjacency[left][right] = weight
        adjacency[right][left] = weight

    reference = set(reference_cluster["skills"])
    core_names = set(case["governance"]["candidate_skills"])
    core = {node_by_name[name] for name in core_names if name in node_by_name}
    graph_hash_before = sha256(GRAPH)
    config = CommunityRunConfig(resolution=1.0, seed=2026, weight_field="weight")
    results: dict[str, Any] = {}
    for backend_name in protocol["community_backends"]:
        run = get_community_backend(backend_name).detect(adjacency, config)
        aligned = best_alignment(reference, core, run.communities, weights)
        aligned["matched_skill_names"] = [name_by_node[node] for node in aligned.pop("matched_skill_ids")]
        aligned["reference_intersection_names"] = [
            name_by_node[node] for node in aligned.pop("reference_intersection")
        ]
        aligned["core_intersection_names"] = [
            name_by_node[node] for node in aligned.pop("core_intersection")
        ]
        aligned.update({
            "partition_sha256": run.partition_sha256,
            "community_count": run.community_count,
            "runtime_seconds": round(run.runtime_seconds, 6),
        })
        results[backend_name] = aligned

    future_use = case["discovery"]["future_year_use"]
    checks = {
        "stable_case_id_unchanged": source["stable_candidate_id"] == "CAND_2023_D7080B349414",
        "strict_2022_baseline_2023_target": (
            case["discovery"]["baseline_year"] == 2022 and case["discovery"]["target_year"] == 2023
        ),
        "no_future_year_discovery_use": not future_use["source_validation"]["future_records_used_for_discovery"],
        "core_skills_resolved_in_frozen_dictionary": len(core) == len(core_names),
        "current_backend_exactly_recovers_reference_cluster": (
            results["current_deterministic_louvain_first_phase"]["weighted_jaccard"] == 1.0
        ),
        "case_governance_path_preserved": (
            case["governance"]["final_governance_decision"] == "PROPOSE_NEW_POSITION"
            and case["publication_status"] == "NOT_PUBLISHED"
        ),
        "no_backend_required_to_win_on_single_case": True,
        "frozen_inputs_not_modified": graph_hash_before == sha256(GRAPH),
    }
    status = "PASS" if all(checks.values()) else "FAIL"
    payload = {
        "schema_version": "career_starmap_competition_v3_2_t05_aidd_regression_v1",
        "task_id": "V32-T05",
        "status": status,
        "created_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "case": {
            "stable_candidate_id": case["stable_candidate_id"],
            "working_label": case["candidate_asset"]["working_label"],
            "publication_status": case["publication_status"],
            "baseline_year": 2022,
            "target_year": 2023,
            "reference_cluster_id": reference_cluster["cluster_id"],
            "reference_skill_count": len(reference),
            "core_skill_names": sorted(core_names),
            "responsibility_patterns": case["governance"]["responsibility_patterns"],
            "business_outputs": case["governance"]["business_outputs"],
            "governance_path": [
                case["governance"]["system_governance_recommendation"],
                case["governance"]["human_review_action"],
                case["governance"]["final_governance_decision"],
                case["publication_status"],
            ],
        },
        "generic_alignment_contract": {
            "weights": "frozen graph node IDF",
            "primary": "core coverage >= 0.80 and weighted Jaccard >= 0.50",
            "secondary": "core coverage >= 0.60 and weighted Jaccard >= 0.10",
            "not_recovered": "otherwise",
            "case_specific_parameter_tuning": False,
        },
        "input_lineage": {
            "graph": GRAPH.relative_to(ROOT).as_posix(),
            "graph_sha256": graph_hash_before,
            "runtime": RUNTIME.relative_to(ROOT).as_posix(),
            "runtime_target_year": runtime.get("config", {}).get("target_year"),
            "unified_frozen_dictionary": protocol["dictionary_policy"],
        },
        "backend_results": results,
        "checks": checks,
        "conclusion_rule": "AIDD is a regression case, not the sole community-backend selection criterion.",
    }
    write_json(OUT / "experiments" / "historical_cases" / "V32_T05_aidd_backend_regression.json", payload)
    write_json(OUT / "audits" / "V32_T05_aidd_backend_regression.json", payload)
    print(json.dumps({"task_id": "V32-T05", "status": status, "results": results, "checks": checks}, ensure_ascii=False, indent=2))
    if status != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
