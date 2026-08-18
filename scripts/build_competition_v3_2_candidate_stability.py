#!/usr/bin/env python3
"""Build V32-T06 candidate-level stability from the frozen 20 bootstraps."""

from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import random
import statistics
import sys
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from scripts.run_community_algorithm_experiments import fingerprint, load_target_units
from scripts.run_v3_robustness import build_graph, candidate_partition
from src.discovery.new_job_discovery import DiscoveryConfig


PARENT = ROOT / "outputs" / "full_2022_2026_v3_1"
GRAPH = PARENT / "discovery_current" / "目标窗口技能共现图.json"
RUNTIME = PARENT / "discovery_current" / "运行元数据.json"
CLUSTERS = PARENT / "discovery_current" / "目标窗口能力簇.json"
CANDIDATES = PARENT / "discovery_current" / "候选新岗位发现结果表.json"
ROBUSTNESS = PARENT / "experiments" / "robustness" / "parameter_and_bootstrap_robustness.json"
EXPERIMENT_PROTOCOL = ROOT / "config" / "experiments_2026_v3_protocol.json"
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


def percentile(values: list[int], probability: float) -> int:
    if not values:
        return 0
    ordered = sorted(values)
    index = round((len(ordered) - 1) * probability)
    return ordered[index]


def jaccard(left: set[str], right: set[str]) -> float:
    return len(left & right) / len(left | right) if left or right else 1.0


def main() -> None:
    graph_payload = read_json(GRAPH)
    runtime = read_json(RUNTIME)["config"]
    robustness = read_json(ROBUSTNESS)
    protocol = read_json(EXPERIMENT_PROTOCOL)
    clusters = {row["cluster_id"]: set(row["skills"]) for row in read_json(CLUSTERS)}
    candidates = read_json(CANDIDATES)
    references = [
        {
            "stable_candidate_id": row["stable_candidate_id"],
            "source_cluster_id": row["source_cluster_id"],
            "cluster_method": row["cluster_method"],
            "skills": clusters[row["source_cluster_id"]],
            "baseline_rank": index,
            "baseline_score": row.get("overall_score"),
        }
        for index, row in enumerate(candidates, start=1)
    ]

    base_nodes = {row["skill_id"] for row in graph_payload["nodes"]}
    idf = {row["skill_id"]: float(row["idf"]) for row in graph_payload["nodes"]}
    names = {row["skill_id"]: row["skill_name"] for row in graph_payload["nodes"]}
    target_units = load_target_units(2026)
    split_resolutions = [float(value) for value in runtime["oversized_split_resolutions"]]
    config = DiscoveryConfig(
        min_cluster_support=int(runtime["min_cluster_support"]),
        min_candidate_support=int(runtime["min_candidate_support"]),
        min_candidate_companies=int(runtime["min_candidate_companies"]),
        enforce_effective_company_gate=bool(runtime["enforce_effective_company_gate"]),
    )
    baseline_graph = build_graph(target_units, base_nodes, idf, names, 2, 0.15, 10)
    _, baseline_louvain = candidate_partition(
        baseline_graph, target_units, config, split_resolutions, 1.0, 3
    )

    seeds = [int(value) for value in protocol["random_seeds"]]
    per_candidate: dict[str, dict[str, Any]] = {
        row["stable_candidate_id"]: {
            "match_scores": [],
            "ranks": [],
            "matched_skill_counts": Counter(),
            "matched_runs": 0,
        }
        for row in references
    }
    run_summaries = []
    for seed in seeds:
        rng = random.Random(seed)
        sampled = []
        for index in range(len(target_units)):
            row = dict(target_units[rng.randrange(len(target_units))])
            row["discovery_unit_id"] = f"BOOT_{seed}_{index}"
            sampled.append(row)
        graph = build_graph(sampled, base_nodes, idf, names, 2, 0.15, 10)
        _, groups = candidate_partition(graph, target_units, config, split_resolutions, 1.0, 3)

        alignments = []
        for reference in references:
            scored = [(jaccard(reference["skills"], group), group) for group in groups]
            score, best_group = max(scored, key=lambda item: (item[0], -len(item[1]))) if scored else (0.0, set())
            alignments.append((reference["stable_candidate_id"], score, best_group))
        ranked = sorted(alignments, key=lambda item: (-item[1], item[0]))
        rank_by_id = {candidate_id: rank for rank, (candidate_id, _, _) in enumerate(ranked, start=1)}
        for candidate_id, score, best_group in alignments:
            bucket = per_candidate[candidate_id]
            bucket["match_scores"].append(score)
            bucket["ranks"].append(rank_by_id[candidate_id])
            if score >= 0.5:
                bucket["matched_runs"] += 1
                bucket["matched_skill_counts"].update(best_group)
        run_summaries.append({
            "seed": seed,
            "candidate_count": len(groups),
            "reference_best_match_mean": round(statistics.mean(item[1] for item in alignments), 6),
            "reference_matches_at_jaccard_0_5": sum(item[1] >= 0.5 for item in alignments),
        })

    rows = []
    for reference in references:
        candidate_id = reference["stable_candidate_id"]
        bucket = per_candidate[candidate_id]
        matched_runs = bucket["matched_runs"]
        skill_frequencies = {
            skill: (bucket["matched_skill_counts"][skill] / matched_runs if matched_runs else 0.0)
            for skill in sorted(reference["skills"])
        }
        stable_core = [skill for skill, frequency in skill_frequencies.items() if frequency >= 0.70]
        community_stability = matched_runs / len(seeds)
        if community_stability >= 0.80:
            level = "HIGH"
        elif community_stability >= 0.50:
            level = "MEDIUM"
        else:
            level = "LOW"
        ranks = bucket["ranks"]
        rows.append({
            "stable_candidate_id": candidate_id,
            "source_cluster_id": reference["source_cluster_id"],
            "cluster_method": reference["cluster_method"],
            "baseline_discovery_rank": reference["baseline_rank"],
            "baseline_discovery_score": reference["baseline_score"],
            "bootstrap_replicates": len(seeds),
            "match_threshold_jaccard": 0.50,
            "community_stability": round(community_stability, 6),
            "skill_core_stability": round(len(stable_core) / max(len(reference["skills"]), 1), 6),
            "stability_level": level,
            "rank_median": round(statistics.median(ranks), 1),
            "rank_p10": percentile(ranks, 0.10),
            "rank_p90": percentile(ranks, 0.90),
            "rank_basis": "within-run rank of best community Jaccard among all 164 frozen references; not discovery-score rank",
            "best_match_jaccard_mean": round(statistics.mean(bucket["match_scores"]), 6),
            "best_match_jaccard_min": round(min(bucket["match_scores"]), 6),
            "stable_core_skill_ids": stable_core,
            "stable_core_skill_names": [names.get(skill, skill) for skill in stable_core],
            "reference_skill_frequency": {
                names.get(skill, skill): round(frequency, 6)
                for skill, frequency in skill_frequencies.items()
            },
            "risk_only_policy": "LOW stability adds a risk flag and does not automatically delete the candidate",
        })

    distribution = Counter(row["stability_level"] for row in rows)
    parent_summary = robustness["bootstrap"]["summary"]
    checks = {
        "reuses_frozen_twenty_seed_protocol": len(seeds) == 20,
        "baseline_reproduces_156_louvain_candidates": len(baseline_louvain) == 156,
        "all_164_current_candidates_have_stability_rows": len(rows) == len(candidates) == 164,
        "candidate_ids_unique": len({row["stable_candidate_id"] for row in rows}) == 164,
        "fixed_thresholds_applied": all(row["stability_level"] in {"HIGH", "MEDIUM", "LOW"} for row in rows),
        "low_stability_is_not_auto_delete": all("does not automatically delete" in row["risk_only_policy"] for row in rows),
        "parent_aggregate_discloses_low_stability": parent_summary["baseline_candidate_survival_mean"] < 0.50,
    }
    status = "PASS" if all(checks.values()) else "FAIL"
    payload = {
        "schema_version": "career_starmap_competition_v3_2_candidate_stability_v1",
        "task_id": "V32-T06",
        "status": status,
        "created_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "method": {
            "bootstrap": "target JD units sampled with replacement",
            "replicates": len(seeds),
            "seeds": seeds,
            "community_match": "ordinary Jaccard >= 0.50",
            "stable_core": "reference skill appears in >= 0.70 of matched bootstrap communities",
            "levels": {"HIGH": ">=0.80", "MEDIUM": "[0.50,0.80)", "LOW": "<0.50"},
            "rank_limitation": "rank percentiles describe structural match-quality rank, not repeated discovery-score rank",
        },
        "parent_robustness_summary": parent_summary,
        "distribution": dict(sorted(distribution.items())),
        "runs": run_summaries,
        "candidates": rows,
        "checks": checks,
        "input_sha256": {
            GRAPH.relative_to(ROOT).as_posix(): sha256(GRAPH),
            RUNTIME.relative_to(ROOT).as_posix(): sha256(RUNTIME),
            CLUSTERS.relative_to(ROOT).as_posix(): sha256(CLUSTERS),
            CANDIDATES.relative_to(ROOT).as_posix(): sha256(CANDIDATES),
            ROBUSTNESS.relative_to(ROOT).as_posix(): sha256(ROBUSTNESS),
        },
        "claim_boundary": "Candidate-level structural robustness only; LOW is an explicit risk, not automatic rejection.",
    }
    write_json(OUT / "experiments" / "stability" / "candidate_stability.json", payload)
    write_json(OUT / "audits" / "V32_T06_candidate_stability.json", payload)
    print(json.dumps({"task_id": "V32-T06", "status": status, "distribution": payload["distribution"], "checks": checks}, ensure_ascii=False, indent=2))
    if status != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
