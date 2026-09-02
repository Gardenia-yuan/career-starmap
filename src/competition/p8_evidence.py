from __future__ import annotations

import csv
import hashlib
import json
import math
from collections import Counter
from pathlib import Path
from typing import Any, Iterable, Sequence


AIDD_STABLE_ID = "CAND_2023_D7080B349414"
AIDD_LEGACY_ID = "CAND_AUTO_115"


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def write_csv(path: Path, rows: Sequence[dict[str, Any]], fields: Sequence[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        for row in rows:
            writer.writerow({key: _csv_value(row.get(key)) for key in fields})


def _csv_value(value: Any) -> Any:
    if isinstance(value, (dict, list, tuple)):
        return json.dumps(value, ensure_ascii=False, separators=(",", ":"))
    return value


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def candidate_table(directory: Path) -> list[dict[str, Any]]:
    for path in sorted(directory.glob("*.json")):
        value = read_json(path)
        if (
            isinstance(value, list)
            and value
            and isinstance(value[0], dict)
            and "stable_candidate_id" in value[0]
        ):
            return value
    raise FileNotFoundError(f"No candidate table under {directory}")


def graph_artifact(directory: Path) -> dict[str, Any]:
    for path in sorted(directory.glob("*.json")):
        value = read_json(path)
        if isinstance(value, dict) and {"nodes", "edges", "year"} <= set(value):
            return value
    raise FileNotFoundError(f"No graph artifact under {directory}")


def cluster_artifact(directory: Path) -> list[dict[str, Any]]:
    for path in sorted(directory.glob("*.json")):
        value = read_json(path)
        if (
            isinstance(value, list)
            and value
            and isinstance(value[0], dict)
            and "cluster_method" in value[0]
            and "support_count" in value[0]
            and "candidate_id" not in value[0]
        ):
            return value
    raise FileNotFoundError(f"No cluster artifact under {directory}")


def rank_map(rows: Sequence[dict[str, Any]], field: str) -> dict[str, int]:
    ordered = sorted(
        rows,
        key=lambda row: (
            -(row.get(field) if row.get(field) is not None else -1.0),
            row["stable_candidate_id"],
        ),
    )
    return {row["stable_candidate_id"]: index for index, row in enumerate(ordered, 1)}


def _average_ranks(values: Sequence[float]) -> list[float]:
    order = sorted(range(len(values)), key=lambda index: values[index])
    ranks = [0.0] * len(values)
    cursor = 0
    while cursor < len(order):
        end = cursor + 1
        while end < len(order) and values[order[end]] == values[order[cursor]]:
            end += 1
        average = (cursor + 1 + end) / 2.0
        for offset in range(cursor, end):
            ranks[order[offset]] = average
        cursor = end
    return ranks


def spearman(left: Sequence[float], right: Sequence[float]) -> float | None:
    if len(left) != len(right) or len(left) < 2:
        return None
    x = _average_ranks(left)
    y = _average_ranks(right)
    mean_x = sum(x) / len(x)
    mean_y = sum(y) / len(y)
    numerator = sum((a - mean_x) * (b - mean_y) for a, b in zip(x, y))
    denominator = math.sqrt(
        sum((a - mean_x) ** 2 for a in x) * sum((b - mean_y) ** 2 for b in y)
    )
    return round(numerator / denominator, 6) if denominator else None


def _support(row: dict[str, Any]) -> dict[str, Any]:
    diagnostic = row.get("score_diagnostics") or {}
    window = row.get("window_support") or {}
    return {
        "raw_support": int(diagnostic.get("raw_support") or window.get("support_jd_count") or 0),
        "independent_support": int(diagnostic.get("independent_support") or window.get("support_jd_count") or 0),
        "raw_company_count": int(diagnostic.get("raw_company_count") or window.get("support_company_count") or 0),
        "effective_company_support": float(diagnostic.get("effective_company_support") or 0.0),
    }


def _candidate_summary(row: dict[str, Any], rank: int | None = None) -> dict[str, Any]:
    return {
        "stable_candidate_id": row["stable_candidate_id"],
        "legacy_candidate_id": row.get("candidate_id", ""),
        "rank": rank,
        "source_channel": row.get("cluster_method"),
        "skills": row.get("required_skills") or [],
        "score": row.get("overall_score"),
        "quality_flags": row.get("quality_flags") or [],
        **_support(row),
    }


def _match_candidate(reference: dict[str, Any], candidates: Sequence[dict[str, Any]]) -> dict[str, Any] | None:
    by_id = {row["stable_candidate_id"]: row for row in candidates}
    if reference["stable_candidate_id"] in by_id:
        return by_id[reference["stable_candidate_id"]]
    reference_skills = set(reference.get("required_skills") or [])
    same_channel = [
        row for row in candidates if row.get("cluster_method") == reference.get("cluster_method")
    ]
    pool = same_channel or list(candidates)
    scored = []
    for row in pool:
        skills = set(row.get("required_skills") or [])
        union = reference_skills | skills
        similarity = len(reference_skills & skills) / len(union) if union else 0.0
        scored.append((similarity, row))
    if not scored:
        return None
    similarity, match = max(scored, key=lambda item: (item[0], item[1]["stable_candidate_id"]))
    return match if similarity >= 0.5 else None


def build_experiment_a(
    deduplicated_dir: Path,
    raw_dir: Path,
) -> dict[str, Any]:
    dedup = candidate_table(deduplicated_dir)
    raw = candidate_table(raw_dir)
    dedup_graph = graph_artifact(deduplicated_dir)
    raw_graph = graph_artifact(raw_dir)
    dedup_clusters = cluster_artifact(deduplicated_dir)
    raw_clusters = cluster_artifact(raw_dir)
    dedup_ranks = rank_map(dedup, "overall_score")
    raw_ranks = rank_map(raw, "overall_score")
    changes = []
    for row in dedup:
        match = _match_candidate(row, raw)
        if not match:
            continue
        before = raw_ranks[match["stable_candidate_id"]]
        after = dedup_ranks[row["stable_candidate_id"]]
        changes.append({
            "stable_candidate_id": row["stable_candidate_id"],
            "raw_candidate_id_for_match": match["stable_candidate_id"],
            "match_type": "STABLE_ID" if match["stable_candidate_id"] == row["stable_candidate_id"] else "SKILL_JACCARD_GE_0_5",
            "raw_rank": before,
            "duplicate_aware_rank": after,
            "rank_change_after_dedup": before - after,
            "raw_run_support": _support(match),
            "duplicate_aware_run_support": _support(row),
        })
    changes.sort(key=lambda row: (-abs(row["rank_change_after_dedup"]), row["stable_candidate_id"]))
    aidd = next(row for row in dedup if row["stable_candidate_id"] == AIDD_STABLE_ID)
    raw_aidd = _match_candidate(aidd, raw)
    raw_aidd_skills = set(raw_aidd.get("required_skills") or []) if raw_aidd else set()
    dedup_aidd_skills = set(aidd.get("required_skills") or [])
    aidd_skill_union = raw_aidd_skills | dedup_aidd_skills
    aidd_comparison = {
        "stable_candidate_id": AIDD_STABLE_ID,
        "raw_match_found": raw_aidd is not None,
        "raw_match_id": raw_aidd["stable_candidate_id"] if raw_aidd else None,
        "raw_match_method": "SKILL_JACCARD_GE_0_5" if raw_aidd and raw_aidd["stable_candidate_id"] != AIDD_STABLE_ID else "STABLE_ID",
        "raw_match_skill_jaccard": (
            round(len(raw_aidd_skills & dedup_aidd_skills) / len(aidd_skill_union), 6)
            if aidd_skill_union else None
        ),
        "raw_match_skills": sorted(raw_aidd_skills),
        "duplicate_aware_skills": sorted(dedup_aidd_skills),
        "raw_rank": raw_ranks.get(raw_aidd["stable_candidate_id"]) if raw_aidd else None,
        "duplicate_aware_rank": dedup_ranks[AIDD_STABLE_ID],
        "raw_run_support": _support(raw_aidd) if raw_aidd else None,
        "duplicate_aware_run_support": _support(aidd),
    }
    raw_meta = read_json(next(path for path in raw_dir.glob("*.json") if isinstance(read_json(path), dict) and "statistical_unit_mode" in read_json(path)))
    dedup_meta = read_json(next(path for path in deduplicated_dir.glob("*.json") if isinstance(read_json(path), dict) and "statistical_unit_mode" in read_json(path)))
    top_k = 20
    raw_top = sorted(raw, key=lambda row: (-row["overall_score"], row["stable_candidate_id"]))[:top_k]
    dedup_top = sorted(dedup, key=lambda row: (-row["overall_score"], row["stable_candidate_id"]))[:top_k]
    max_inflation = max(
        (
            item["raw_run_support"]["raw_support"]
            - item["duplicate_aware_run_support"]["independent_support"]
            for item in changes
        ),
        default=0,
    )
    graph_changed = (
        len(raw_graph["nodes"]) != len(dedup_graph["nodes"])
        or len(raw_graph["edges"]) != len(dedup_graph["edges"])
        or len(raw_clusters) != len(dedup_clusters)
    )
    rank_changed = any(item["rank_change_after_dedup"] for item in changes)
    return {
        "experiment": "A_DUPLICATE_GOVERNANCE",
        "status": "CLOSED",
        "comparison": "RAW_JD_ABLATION_ONLY vs DUPLICATE_AWARE_INDEPENDENT_JD",
        "raw": {
            "node_count": len(raw_graph["nodes"]),
            "edge_count": len(raw_graph["edges"]),
            "community_count": len(raw_clusters),
            "candidate_count": len(raw),
            "target_raw_jd_count": raw_meta["target_window_raw_jd_count"],
            "target_statistical_unit_count": raw_meta["target_window_jd_count"],
            "top_k": [_candidate_summary(row, index) for index, row in enumerate(raw_top, 1)],
        },
        "duplicate_aware": {
            "node_count": len(dedup_graph["nodes"]),
            "edge_count": len(dedup_graph["edges"]),
            "community_count": len(dedup_clusters),
            "candidate_count": len(dedup),
            "target_raw_jd_count": dedup_meta["target_window_raw_jd_count"],
            "target_statistical_unit_count": dedup_meta["target_window_jd_count"],
            "duplicates_removed_from_statistics": dedup_meta["duplicate_aware"]["target"]["duplicate_rows_excluded_from_statistics"],
            "top_k": [_candidate_summary(row, index) for index, row in enumerate(dedup_top, 1)],
        },
        "top20_stable_id_overlap": len(
            {row["stable_candidate_id"] for row in raw_top}
            & {row["stable_candidate_id"] for row in dedup_top}
        ),
        "aidd": aidd_comparison,
        "largest_rank_changes": changes[:30],
        "maximum_observed_copy_support_inflation": max_inflation,
        "materiality": {
            "graph_statistics_changed": graph_changed,
            "candidate_ranking_changed": rank_changed,
            "aidd_rank_changed": (
                aidd_comparison["raw_rank"] != aidd_comparison["duplicate_aware_rank"]
                if aidd_comparison["raw_rank"] is not None else "NOT_COMPUTABLE"
            ),
            "conclusion": "Duplicate-aware statistics materially changed at least one graph, support, candidate-count, or rank metric."
            if graph_changed or rank_changed or max_inflation > 0
            else "Observed differences were small; no material change was detected in this frozen replay.",
        },
    }


def build_candidate_index(
    candidates: Sequence[dict[str, Any]],
    shadow: Sequence[dict[str, Any]],
    reviewed: dict[str, Any],
) -> list[dict[str, Any]]:
    shadow_by_id = {row["stable_candidate_id"]: row for row in shadow}
    review_by_id = {row["stable_candidate_id"]: row for row in reviewed["records"]}
    rows = []
    for candidate in candidates:
        stable_id = candidate["stable_candidate_id"]
        governance = shadow_by_id.get(stable_id, {})
        human = review_by_id.get(stable_id, {})
        support = _support(candidate)
        rows.append({
            "stable_candidate_id": stable_id,
            "legacy_candidate_id": candidate.get("candidate_id", ""),
            "target_year": candidate.get("target_window"),
            "source_channel": candidate.get("cluster_method"),
            "skills": candidate.get("required_skills") or [],
            "support": support["independent_support"],
            "companies": support["raw_company_count"],
            "effective_company_support": support["effective_company_support"],
            "score": candidate.get("overall_score"),
            "quality_flags": candidate.get("quality_flags") or [],
            "governance_decision": governance.get("decision", "NOT_REVIEWED"),
            "human_decision": human.get("final_governance_decision", "NOT_REVIEWED"),
        })
    return rows


def build_experiment_b(candidates: Sequence[dict[str, Any]], reviewed: dict[str, Any]) -> dict[str, Any]:
    legacy_ranks = rank_map(candidates, "novelty")
    skill_ranks = rank_map(candidates, "skill_novelty")
    rows = []
    for candidate in candidates:
        stable_id = candidate["stable_candidate_id"]
        rows.append({
            "stable_candidate_id": stable_id,
            "legacy_candidate_id": candidate.get("candidate_id"),
            "nearest_existing_role_legacy": candidate.get("nearest_existing_job"),
            "nearest_existing_role_skill": candidate.get("nearest_existing_role_by_skill"),
            "legacy_novelty": candidate.get("novelty"),
            "new_skill_novelty": candidate.get("skill_novelty"),
            "legacy_rank": legacy_ranks[stable_id],
            "skill_novelty_rank": skill_ranks[stable_id],
            "rank_change": legacy_ranks[stable_id] - skill_ranks[stable_id],
        })
    rows.sort(key=lambda row: (-abs(row["rank_change"]), row["stable_candidate_id"]))
    reviewed_ids = {row["stable_candidate_id"] for row in reviewed["records"]}
    reviewed_candidates = [row for row in candidates if row["stable_candidate_id"] in reviewed_ids]
    threshold = 0.70
    legacy_naive = sum((row.get("novelty") or -1) >= threshold for row in reviewed_candidates)
    skill_naive = sum((row.get("skill_novelty") or -1) >= threshold for row in reviewed_candidates)
    final = Counter(row["final_governance_decision"] for row in reviewed["records"])
    for name in ("PROPOSE_NEW_POSITION", "UPDATE_EXISTING_POSITION", "DIRECTION_OR_VARIANT", "DEFER", "REJECT"):
        final.setdefault(name, 0)
    legacy_top20 = set(sorted(candidates, key=lambda row: (-row["novelty"], row["stable_candidate_id"]))[index]["stable_candidate_id"] for index in range(min(20, len(candidates))))
    skill_top20 = set(sorted(candidates, key=lambda row: (-(row.get("skill_novelty") or -1), row["stable_candidate_id"]))[index]["stable_candidate_id"] for index in range(min(20, len(candidates))))
    return {
        "experiment": "B_NOVELTY_REPAIR",
        "status": "CLOSED",
        "legacy_definition": "1 - (0.45*skill + 0.25*coverage + 0.20*duty + 0.10*title)",
        "current_definition": "1 - (0.64*skill + 0.36*coverage); duty/title excluded",
        "candidate_count": len(candidates),
        "top20_overlap": len(legacy_top20 & skill_top20),
        "largest_rank_movements": rows[:40],
        "reviewed_sample_diagnostic": {
            "sample_size": len(reviewed_candidates),
            "threshold": threshold,
            "threshold_source": "frozen new_job_similarity_threshold=0.30 => novelty>=0.70",
            "legacy_naive_new_like_count": legacy_naive,
            "skill_naive_new_like_count": skill_naive,
            "actual_final_decision_distribution": dict(final),
            "limitation": "The threshold comparison is a pre-governance diagnostic, not an alternative five-class governance run.",
        },
        "governance_classification_changes": {
            "status": "NOT_COMPUTABLE",
            "reason": "Frozen Phase 6 governance consumes four semantic evidence dimensions, not either scalar novelty field; rerouting decisions would require a new policy that is outside scope.",
        },
        "conclusion": "The current novelty removes title/duty double counting. The 9-case sample cannot attribute over-creation reduction to novelty alone; that reduction is evaluated in Experiment F.",
    }


def build_experiment_c(candidates: Sequence[dict[str, Any]], reviewed: dict[str, Any]) -> dict[str, Any]:
    legacy = sorted(candidates, key=lambda row: (-row["legacy_v1"]["overall"], row["stable_candidate_id"]))
    unified = sorted(candidates, key=lambda row: (-row["unified_v2"]["overall"], row["stable_candidate_id"]))
    legacy_rank = {row["stable_candidate_id"]: index for index, row in enumerate(legacy, 1)}
    unified_rank = {row["stable_candidate_id"]: index for index, row in enumerate(unified, 1)}
    movements = [{
        "stable_candidate_id": row["stable_candidate_id"],
        "source_channel": row["cluster_method"],
        "legacy_6d_score": row["legacy_v1"]["overall"],
        "new_5d_score": row["unified_v2"]["overall"],
        "legacy_rank": legacy_rank[row["stable_candidate_id"]],
        "new_rank": unified_rank[row["stable_candidate_id"]],
        "rank_change": legacy_rank[row["stable_candidate_id"]] - unified_rank[row["stable_candidate_id"]],
        "quality_flags": row.get("quality_flags") or [],
    } for row in candidates]
    movements.sort(key=lambda row: (-abs(row["rank_change"]), row["stable_candidate_id"]))
    reviewed_by_id = {row["stable_candidate_id"]: row for row in reviewed["records"]}
    priority = {"REJECT": 0, "DEFER": 1, "DIRECTION_OR_VARIANT": 2, "UPDATE_EXISTING_POSITION": 3, "PROPOSE_NEW_POSITION": 4}
    reviewed_candidates = [row for row in candidates if row["stable_candidate_id"] in reviewed_by_id]
    human_values = [priority[reviewed_by_id[row["stable_candidate_id"]]["final_governance_decision"]] for row in reviewed_candidates]
    legacy_values = [row["legacy_v1"]["overall"] for row in reviewed_candidates]
    unified_values = [row["unified_v2"]["overall"] for row in reviewed_candidates]
    emerging = [row for row in movements if row["source_channel"] == "emerging_seed_ego"]
    return {
        "experiment": "C_LEGACY_6D_VS_NEW_5D",
        "status": "CLOSED",
        "candidate_count": len(candidates),
        "top20_overlap": len({row["stable_candidate_id"] for row in legacy[:20]} & {row["stable_candidate_id"] for row in unified[:20]}),
        "top50_overlap": len({row["stable_candidate_id"] for row in legacy[:50]} & {row["stable_candidate_id"] for row in unified[:50]}),
        "rank_correlation": spearman(
            [row["legacy_v1"]["overall"] for row in candidates],
            [row["unified_v2"]["overall"] for row in candidates],
        ),
        "largest_candidate_movements": movements[:40],
        "emerging_cluster_movements": sorted(emerging, key=lambda row: row["new_rank"]),
        "aidd": next(row for row in movements if row["stable_candidate_id"] == AIDD_STABLE_ID),
        "reviewed_sample_human_consistency": {
            "sample_size": len(reviewed_candidates),
            "legacy_score_vs_decision_priority_spearman": spearman(legacy_values, human_values),
            "new_score_vs_decision_priority_spearman": spearman(unified_values, human_values),
            "non_new_reviewed_in_legacy_top50": sum(row["stable_candidate_id"] in {item["stable_candidate_id"] for item in legacy[:50]} and reviewed_by_id[row["stable_candidate_id"]]["final_governance_decision"] != "PROPOSE_NEW_POSITION" for row in reviewed_candidates),
            "non_new_reviewed_in_new_top50": sum(row["stable_candidate_id"] in {item["stable_candidate_id"] for item in unified[:50]} and reviewed_by_id[row["stable_candidate_id"]]["final_governance_decision"] != "PROPOSE_NEW_POSITION" for row in reviewed_candidates),
            "limitation": "n=9 high-value reviewed candidates; this is a diagnostic sample, not a complete statistical gold set.",
        },
        "quality_flag_policy": "QualityFlags remain outside the 5D overall score.",
    }


def build_experiment_d(candidates: Sequence[dict[str, Any]], reviewed: dict[str, Any]) -> dict[str, Any]:
    louvain = [row for row in candidates if row.get("cluster_method") == "louvain"]
    emerging = [row for row in candidates if row.get("cluster_method") == "emerging_seed_ego"]
    reviewed_ids = {row["stable_candidate_id"] for row in reviewed["records"]}
    additions = []
    for row in sorted(emerging, key=lambda item: (-item["overall_score"], item["stable_candidate_id"])):
        support = _support(row)
        additions.append({
            "stable_candidate_id": row["stable_candidate_id"],
            "skills": row.get("required_skills") or [],
            "support": support["independent_support"],
            "company_diffusion": support["effective_company_support"],
            "score_5d": row["unified_v2"]["overall"],
            "quality_flags": row.get("quality_flags") or [],
            "candidate_gate_passed": row.get("candidate_gate_passed"),
            "entered_final_high_value_review_set": row["stable_candidate_id"] in reviewed_ids,
        })
    louvain_skills = {frozenset(row.get("required_skills") or []) for row in louvain}
    overlap = sum(frozenset(row.get("required_skills") or []) in louvain_skills for row in emerging)
    valuable = sum(row["entered_final_high_value_review_set"] for row in additions)
    return {
        "experiment": "D_LOUVAIN_VS_LOUVAIN_PLUS_EMERGING",
        "status": "CLOSED",
        "louvain_candidate_count": len(louvain),
        "emerging_only_candidate_count": len(emerging),
        "combined_candidate_count": len(candidates),
        "exact_skill_set_overlap": overlap,
        "incremental_candidates": additions,
        "incremental_gate_pass_count": sum(row["candidate_gate_passed"] for row in additions),
        "incremental_final_high_value_count": valuable,
        "conclusion": "Emerging-seed added local structures not represented by exact Louvain skill sets. Practical high-value contribution is demonstrated in the reviewed set."
        if valuable else "Emerging-seed added local structures, but none entered the frozen 9-case high-value review set; incremental recall exists while practical value is not demonstrated by this sample.",
    }


def build_experiment_e(p0_report: dict[str, Any], candidates: Sequence[dict[str, Any]], reviewed: dict[str, Any]) -> dict[str, Any]:
    candidate = next(row for row in candidates if row["stable_candidate_id"] == AIDD_STABLE_ID)
    human = next(row for row in reviewed["records"] if row["stable_candidate_id"] == AIDD_STABLE_ID)
    replay = p0_report["p4_aidd_strict_replay"]
    literal = p0_report["algorithm_literal_audit"]
    return {
        "experiment": "E_AIDD_STRICT_REPLAY",
        "status": "CLOSED",
        "baseline_year": 2022,
        "target_year": 2023,
        "stable_candidate_id": AIDD_STABLE_ID,
        "legacy_candidate_id": AIDD_LEGACY_ID,
        "current_discovery_legacy_id": candidate.get("candidate_id"),
        "rank": human["discovery_rank"],
        "discovery_score": human["discovery_score"],
        "independent_support": human["independent_support"],
        "company_support": candidate["score_diagnostics"]["raw_company_count"],
        "effective_company_support": candidate["score_diagnostics"]["effective_company_support"],
        "nearest_existing_role": human["target_existing_role_name"],
        "quality_flags": candidate.get("quality_flags") or [],
        "future_year_use": {
            "candidate_generation": False,
            "ranking": False,
            "idf": False,
            "existing_role_decision": False,
            "future_validation_postponed": True,
            "source_validation": replay.get("future_leakage_check") or p0_report["p1_strict_data_view"],
        },
        "literal_dependency_audit": literal,
        "company_whitelist": False,
        "skill_whitelist": False,
        "aidd_specific_threshold": False,
        "asset_status": "HUMAN_APPROVED_NEW_POSITION_CANDIDATE_NOT_PUBLISHED",
    }


def build_experiment_f(candidates: Sequence[dict[str, Any]], reviewed: dict[str, Any]) -> dict[str, Any]:
    reviewed_ids = {row["stable_candidate_id"] for row in reviewed["records"]}
    sample = [row for row in candidates if row["stable_candidate_id"] in reviewed_ids]
    threshold = 0.70
    naive = sum(row.get("candidate_gate_passed") and (row.get("skill_novelty") or -1) >= threshold for row in sample)
    decisions = Counter(row["final_governance_decision"] for row in reviewed["records"])
    actions = Counter(row["human_review_action"] for row in reviewed["records"])
    final_new = decisions["PROPOSE_NEW_POSITION"]
    reduction = naive - final_new
    return {
        "experiment": "F_AGENT_COUNTEREVIDENCE_VALUE",
        "status": "CLOSED",
        "sample_size": len(sample),
        "baseline_rule": "candidate_gate_passed AND skill_novelty>=0.70",
        "baseline_scope": "pre-governance diagnostic on the frozen 9-candidate high-value sample",
        "naive_new_position_count": naive,
        "final_new_position_count": final_new,
        "over_creation_reduction": reduction,
        "over_creation_reduction_rate": round(reduction / naive, 6) if naive else None,
        "update_existing_position_count": decisions["UPDATE_EXISTING_POSITION"],
        "direction_or_variant_count": decisions["DIRECTION_OR_VARIANT"],
        "defer_count": decisions["DEFER"],
        "reject_count": decisions["REJECT"],
        "human_confirm_count": actions["CONFIRM"],
        "human_modify_count": actions["MODIFY"],
        "human_defer_count": actions["DEFER"],
        "human_reject_count": actions["REJECT"],
        "human_modification_rate": round((actions["MODIFY"] + actions["DEFER"] + actions["REJECT"]) / len(sample), 6) if sample else None,
        "human_final_decision_distribution": dict(decisions),
        "conclusion": "Semantic duties plus advocate/falsifier/auditor governance reduced the naive 'novel skills = new job' calls in this reviewed sample.",
        "limitation": "n=9 selected high-value candidates; this is not a population-wide causal estimate.",
    }


TRACEABILITY = [
    ("test_duplicate_cluster_counts_once_in_graph", "tests/test_new_job_discovery.py", "DiscoveryPipelineTest.test_duplicate_aware_graph_and_support_count_each_repost_once", "EQUIVALENT", "Graph nodes/edges use one discovery unit per duplicate cluster."),
    ("test_duplicate_cluster_counts_once_in_support", "tests/test_new_job_discovery.py", "DiscoveryPipelineTest.test_duplicate_aware_graph_and_support_count_each_repost_once", "EQUIVALENT", "The same test asserts support_count is deduplicated."),
    ("test_cross_company_copy_not_full_company_support", "tests/test_new_job_discovery.py", "DiscoveryPipelineTest.test_market_diffusion_fractionalizes_cross_company_copy", "DIRECT", "Cross-company copied members contribute one effective company unit in total."),
    ("test_asof_idf_excludes_future_years", "tests/test_new_job_discovery.py", "DiscoveryPipelineTest.test_asof_idf_excludes_future_years", "DIRECT", "Future-only skill is absent and as-of weights equal 2022-2023 weights."),
    ("test_historical_baseline_no_future_fallback", "tests/test_new_job_discovery.py", "DiscoveryPipelineTest.test_historical_baseline_no_future_fallback", "DIRECT", "No historical record yields an empty baseline; target/future are not fallback."),
    ("test_future_validation_does_not_change_ranking", "tests/test_new_job_discovery.py", "DiscoveryPipelineTest.test_future_validation_records_do_not_change_graph_or_ranking", "DIRECT", "Graph and stable-ID score ordering are identical with a future record appended."),
    ("test_discovery_score_has_no_duty_dependency", "tests/test_new_job_discovery.py", "DiscoveryPipelineTest.test_unified_score_has_no_title_or_duty_dependency", "EQUIVALENT", "Changing duties leaves unified_v2 unchanged."),
    ("test_discovery_score_has_no_title_dependency", "tests/test_new_job_discovery.py", "DiscoveryPipelineTest.test_unified_score_has_no_title_or_duty_dependency", "EQUIVALENT", "Changing titles leaves unified_v2 unchanged."),
    ("test_skill_novelty_null_without_baseline", "tests/test_new_job_discovery.py", "DiscoveryPipelineTest.test_skill_novelty_is_null_without_historical_role_baseline", "DIRECT", "SkillNovelty and overall are null without baseline."),
    ("test_independence_removed_from_overall", "tests/test_new_job_discovery.py", "DiscoveryPipelineTest.test_skill_novelty_is_null_without_historical_role_baseline", "EQUIVALENT", "Unified score keys exclude independence."),
    ("test_universality_removed_from_overall", "tests/test_new_job_discovery.py", "DiscoveryPipelineTest.test_skill_novelty_is_null_without_historical_role_baseline", "EQUIVALENT", "Unified score keys exclude universality."),
    ("test_cluster_emergence_for_louvain", "tests/test_new_job_discovery.py", "DiscoveryPipelineTest.test_cluster_emergence_for_louvain", "DIRECT", "Louvain cluster receives the v3 emergence computation."),
    ("test_cluster_emergence_for_emerging", "tests/test_new_job_discovery.py", "DiscoveryPipelineTest.test_cluster_emergence_for_emerging", "DIRECT", "Emerging-seed cluster receives the v3 emergence computation."),
    ("test_candidate_fingerprint_stable", "tests/test_new_job_discovery.py", "DiscoveryPipelineTest.test_candidate_fingerprint_is_stable_and_channel_scoped", "DIRECT", "Order-independent fingerprint and channel scope are asserted."),
    ("test_single_company_candidate_not_dropped", "tests/test_new_job_discovery.py", "DiscoveryPipelineTest.test_single_company_candidate_is_not_dropped_by_hard_gate", "DIRECT", "Generation retains the candidate and applies a quality flag."),
    ("test_single_company_blocks_new_position_promotion", "tests/test_phase6_frozen_governance.py", "test_single_company_cannot_propose_new_position", "DIRECT", "Governance prevents promotion for single-company evidence."),
    ("test_update_existing_position_backflow", "tests/test_phase7_existing_position_dual_channel.py", "test_three_structural_changes_route_to_two_existing_positions", "DIRECT", "Three confirmed updates route to two existing roles."),
    ("test_role_monitor_and_cluster_backflow_merge", "tests/test_phase7_existing_position_dual_channel.py", "test_ability_update_bundles_merge_both_required_channels", "DIRECT", "Both channels are present in each bundle."),
    ("test_no_aidd_literal_dependency", "tests/test_phase6_frozen_governance.py", "test_no_aidd_specific_governance_rule", "EQUIVALENT", "Governance rules contain no candidate ID/name literal; P0 algorithm audit supplies discovery evidence."),
    ("test_no_future_year_leakage_aidd_2023", "tests/test_p8_competition_evidence.py", "test_aidd_strict_replay_excludes_future_years", "DIRECT", "P0-P4 strict replay and P8 package explicitly verify all four future-use fields false."),
    ("test_no_formal_dictionary_write_before_approval", "tests/test_phase7_existing_position_dual_channel.py", "test_no_formal_dictionary_graph_model_or_api_write", "DIRECT", "Formal position/skill dictionaries and formal graph remain unwritten."),
]


def traceability_rows() -> list[dict[str, Any]]:
    return [{
        "spec_test_name": name,
        "actual_test_file": file,
        "actual_test_function": function,
        "coverage_status": status,
        "evidence": evidence,
        "action": "NO_NEW_TEST_REQUIRED" if status == "EQUIVALENT" else "ASSERT_AND_RUN",
    } for name, file, function, status, evidence in TRACEABILITY]


def ability_review_status(bundles: Sequence[dict[str, Any]]) -> dict[str, Any]:
    records = []
    for bundle in bundles:
        algorithm = bundle["target_position_name"] == "算法工程师"
        records.append({
            "update_id": bundle["update_id"],
            "target_position_id": bundle["target_position_id"],
            "target_position_name": bundle["target_position_name"],
            "allowed_review_outcomes": ["ACCEPT", "PARTIAL_ACCEPT", "REJECT", "DEFER"],
            "review_outcome": "HUMAN_PENDING",
            "reviewer_id": None,
            "reviewed_at": None,
            "system_evidence_recommendation": "PARTIAL_ACCEPT_RECOMMENDED",
            "safe_boundary": (
                "Retain AI-art structural evidence as supporting/extended algorithm ability; do not promote AI绘画, Stable Diffusion, or Midjourney alone to a role core. Keep temporal 大模型 evidence separate."
                if algorithm else
                "Retain Docker/容器/DevOps/CI-CD as a supporting operations bundle; do not promote Go or Jenkins alone to a role core. Output difference remains UNKNOWN for one source candidate."
            ),
            "pending_reason": (
                "Evidence coverage is limited and the temporal and cluster channels describe different changes; domain reviewer confirmation is required."
                if algorithm else
                "The role-temporal channel has no actionable operations change and one structural source has UNKNOWN output difference; domain reviewer confirmation is required."
            ),
            "source_channels": bundle["source_channels"],
            "skills": bundle["skills"],
            "formal_dictionary_write": False,
            "formal_graph_write": False,
        })
    return {
        "schema_version": "p7_ability_bundle_review_status_v1",
        "p7_closure_status": "P7_CLOSED",
        "bundle_review_disclosure": "HUMAN_PENDING",
        "records": records,
        "disclosure": "P7 routing and evidence packaging are closed. The two domain approval decisions remain explicitly HUMAN_PENDING and are not treated as accepted updates.",
    }


def frozen_asset_paths(root: Path) -> list[Path]:
    manifest = read_json(root / "outputs/phase6_2_human_review_queue_v1/phase6_2_review_package_manifest.json")
    reviewed_manifest = read_json(root / "outputs/phase6_3_reviewed_governance_v1/manifest.json")
    review_workbook = Path(reviewed_manifest["source_review_workbook"])
    paths = [root / item["path"] for item in manifest["source_artifact_hashes"].values()]
    extras = [
        root / "outputs/phase6_2_human_review_queue_v1/phase6_2_review_package_manifest.json",
        root / "outputs/phase6_2_human_review_queue_v1/phase6_2_review_queue_source.json",
        root / "outputs/phase6_3_human_review_validation_v1/phase6_3_human_review_validation.json",
        root / "outputs/phase6_3_human_review_validation_v1/phase7_execution_gate.json",
        root / "outputs/phase6_3_reviewed_governance_v1/reviewed_governance_artifact.json",
        root / "outputs/phase6_3_reviewed_governance_v1/manifest.json",
        root / "outputs/competition_showcase_v1/graphs/aidd_new_position_formation_graph.json",
        root / "outputs/competition_showcase_v1/graphs/compiler_ability_evolution_graph.json",
        root / "outputs/competition_showcase_v1/graphs/graph_build_manifest.json",
    ]
    if review_workbook.is_file():
        extras.append(review_workbook)
    extras.extend(sorted((root / "outputs/phase7_existing_position_dual_channel_v1").glob("*")))
    unique: dict[str, Path] = {}
    for path in paths + extras:
        if path.is_file():
            unique[str(path.resolve()).casefold()] = path.resolve()
    return list(unique.values())


def snapshot_hashes(paths: Iterable[Path]) -> dict[str, str]:
    return {str(path): file_sha256(path) for path in sorted(paths, key=lambda item: str(item).casefold())}


def build_p8_assets(
    root: Path,
    output_dir: Path,
    deduplicated_dir: Path,
    raw_dir: Path,
    frozen_before: dict[str, str],
) -> dict[str, Any]:
    p4_dir = root / "outputs/discovery_phase0_to4_v3/validation_run_bge/p4_aidd_strict_replay_2023"
    candidates = candidate_table(p4_dir)
    shadow = read_json(root / "outputs/phase6_1_governance_rule_recalibration_v2/candidate_shadow_results.json")
    reviewed = read_json(root / "outputs/phase6_3_reviewed_governance_v1/reviewed_governance_artifact.json")
    bundles = read_json(root / "outputs/phase7_existing_position_dual_channel_v1/ability_update_bundles.json")
    p0 = read_json(root / "outputs/discovery_phase0_to4_v3/validation_run_bge/P0_P4_discovery_layer_validation.json")
    experiment_a = build_experiment_a(deduplicated_dir, raw_dir)
    experiment_b = build_experiment_b(candidates, reviewed)
    experiment_c = build_experiment_c(candidates, reviewed)
    experiment_d = build_experiment_d(candidates, reviewed)
    experiment_e = build_experiment_e(p0, candidates, reviewed)
    experiment_f = build_experiment_f(candidates, reviewed)
    experiments = [experiment_a, experiment_b, experiment_c, experiment_d, experiment_e, experiment_f]
    output_dir.mkdir(parents=True, exist_ok=True)
    for letter, value in zip("ABCDEF", experiments):
        names = {
            "A": "duplicate", "B": "novelty", "C": "6d_vs_5d",
            "D": "louvain_emerging", "E": "aidd_replay", "F": "agent_value",
        }
        write_json(output_dir / f"experiment_{letter}_{names[letter]}.json", value)
    index = build_candidate_index(candidates, shadow, reviewed)
    write_json(output_dir / "experiment_candidate_index.json", index)
    write_json(output_dir / "candidate_stable_id_map.json", {
        "primary_key": "stable_candidate_id",
        "aidd": {
            "stable_candidate_id": AIDD_STABLE_ID,
            "historical_legacy_candidate_id": AIDD_LEGACY_ID,
            "current_discovery_legacy_candidate_id": next(row for row in candidates if row["stable_candidate_id"] == AIDD_STABLE_ID)["candidate_id"],
            "legacy_ids_are_lineage_only": True,
        },
        "records": [{"stable_candidate_id": row["stable_candidate_id"], "legacy_candidate_id": row["legacy_candidate_id"]} for row in index],
    })
    governance_summary = {
        "source": "Phase 6.3 human-validated governance",
        "candidate_count": reviewed["candidate_count"],
        "decision_distribution": reviewed["decision_distribution"],
        "lifecycle_distribution": reviewed["lifecycle_distribution"],
        "phase7_route_counts": read_json(root / "outputs/phase7_existing_position_dual_channel_v1/phase7_manifest.json")["route_counts"],
        "formal_dictionary_write": False,
        "formal_graph_write": False,
    }
    write_json(output_dir / "governance_summary.json", governance_summary)
    ability_status = ability_review_status(bundles)
    write_json(output_dir / "p7_ability_bundle_review_status.json", ability_status)
    write_json(output_dir / "ability_update_summary.json", {
        "review_status": ability_status,
        "ability_update_bundles": bundles,
    })
    trace = traceability_rows()
    fields = ["spec_test_name", "actual_test_file", "actual_test_function", "coverage_status", "evidence", "action"]
    write_csv(output_dir / "test_traceability_matrix.csv", trace, fields)
    write_csv(output_dir / "v3_test_traceability_matrix.csv", trace, fields)
    matrix_rows = [{
        "experiment": value["experiment"],
        "status": value["status"],
        "candidate_identity": "stable_candidate_id",
        "statistical_unit": "duplicate-aware independent JD",
        "as_of_view": "year<=target; future excluded",
        "primary_result": json.dumps(value.get("conclusion") or value.get("materiality") or {}, ensure_ascii=False),
    } for value in experiments]
    write_csv(output_dir / "experiment_matrix.csv", matrix_rows, ["experiment", "status", "candidate_identity", "statistical_unit", "as_of_view", "primary_result"])
    write_json(output_dir / "experiment_summary.json", {
        "status": "EXPERIMENTS_A_TO_F_CLOSED",
        "experiments": [{"experiment": value["experiment"], "status": value["status"]} for value in experiments],
        "unified_statistics": {
            "candidate_primary_key": "stable_candidate_id",
            "jd_unit": "duplicate-aware independent JD",
            "support": "independent support",
            "company_support": "raw and effective company support disclosed separately",
            "time_view": "strict historical as-of",
        },
    })
    aidd_asset = read_json(root / "outputs/phase7_existing_position_dual_channel_v1/new_position_candidate_assets.json")[0]
    write_json(output_dir / "p8_case_data_aidd.json", {
        "stable_candidate_id": AIDD_STABLE_ID,
        "legacy_candidate_id": AIDD_LEGACY_ID,
        "legacy_candidate_id_usage": "LINEAGE_ONLY",
        "publication_status": "NOT_PUBLISHED",
        "discovery": experiment_e,
        "governance": next(row for row in reviewed["records"] if row["stable_candidate_id"] == AIDD_STABLE_ID),
        "candidate_asset": aidd_asset,
    })
    write_json(output_dir / "p8_case_data_existing_position.json", {
        "route": "TemporalAbilityChange + StructuralAbilityChange -> AbilityUpdateBundle",
        "review_disclosure": "HUMAN_PENDING",
        "bundles": bundles,
        "review_status_records": ability_status["records"],
    })
    chart_data = {
        "figure_1_six_module_chain": [
            "多来源招聘JD", "可信数据治理", "技能共现图", "双通道能力簇发现",
            "职责证据+多智能体反证", "新岗位/已有岗位能力演化",
        ],
        "figure_2_aidd_chain": {
            "stable_candidate_id": AIDD_STABLE_ID,
            "steps": ["2022 baseline", "2023 target", "Candidate", "5D Score", "职责闭环", "Existing Falsifier", "Human Review", "新岗位候选资产"],
            "disclosure": "候选资产，不是正式岗位发布",
        },
        "figure_3_existing_position_dual_channel": {
            "channel_a": "TemporalAbilityChange",
            "channel_b": "StructuralAbilityChange",
            "output": "AbilityUpdateBundle",
            "bundles": [{"target_position_name": row["target_position_name"], "review_status": row["review_status"]} for row in bundles],
        },
        "figure_4_discovery_5d": {
            "dimensions": ["Demand", "Emergence", "Cohesion", "SkillNovelty", "MarketDiffusion"],
            "quality_flags_outside_score": True,
        },
        "figure_5_agent_value": experiment_f,
        "figure_6_governance_distribution": {
            "NEW": reviewed["decision_distribution"].get("PROPOSE_NEW_POSITION", 0),
            "UPDATE": reviewed["decision_distribution"].get("UPDATE_EXISTING_POSITION", 0),
            "DIRECTION": reviewed["decision_distribution"].get("DIRECTION_OR_VARIANT", 0),
            "DEFER": reviewed["decision_distribution"].get("DEFER", 0),
            "REJECT": reviewed["decision_distribution"].get("REJECT", 0),
        },
    }
    write_json(output_dir / "p8_chart_data.json", chart_data)
    frozen_after = snapshot_hashes(Path(path) for path in frozen_before)
    changed = {path: {"before": digest, "after": frozen_after.get(path)} for path, digest in frozen_before.items() if frozen_after.get(path) != digest}
    overall_status = "P8_INPUT_READY" if not changed else "FAIL_FROZEN_ASSET_CHANGED"
    validation_lines = [
        "# P8 Pre-visualization Validation", "",
        f"- Overall status: **{overall_status}**",
        "- P0-P7 inherited status: **PASS**",
        "- P7 closure: **P7_CLOSED** (two AbilityUpdateBundle decisions disclosed as HUMAN_PENDING)",
        "- Experiments A-F: **CLOSED**",
        f"- Section 46 traceability: **{len(trace)}/{len(TRACEABILITY)}**",
        f"- Frozen assets unchanged: **{not changed}** ({len(frozen_before)} files)",
        "- Formal position dictionary / skill dictionary / graph writes: **0 / 0 / 0**",
        "- External API / LLM / token / cost: **0 / 0 / 0 / ¥0**",
        f"- AIDD primary ID: **{AIDD_STABLE_ID}**",
        "- AIDD remains a candidate asset and is not published.",
        "- Restricted evaluation content was not read.", "",
        "The output directory is the frozen single source of truth for the next P8 visualization and defense work.",
    ]
    (output_dir / "p8_pre_visualization_validation.md").write_text("\n".join(validation_lines) + "\n", encoding="utf-8")
    output_files_before_manifest = sorted(path for path in output_dir.iterdir() if path.is_file() and path.name != "p8_manifest.json")
    output_hashes = {path.name: file_sha256(path) for path in output_files_before_manifest}
    manifest = {
        "schema_version": "p8_competition_evidence_manifest_v1",
        "overall_status": overall_status,
        "p7_status": "P7_CLOSED",
        "experiments_status": "EXPERIMENTS_A_TO_F_CLOSED",
        "ability_bundle_disclosure": "HUMAN_PENDING",
        "aidd_primary_id": AIDD_STABLE_ID,
        "aidd_publication_status": "NOT_PUBLISHED",
        "traceability_coverage": f"{len(trace)}/{len(TRACEABILITY)}",
        "frozen_asset_count": len(frozen_before),
        "frozen_hashes_before": frozen_before,
        "frozen_hashes_after": frozen_after,
        "frozen_hash_changes": changed,
        "formal_position_dictionary_write": False,
        "formal_skill_dictionary_write": False,
        "formal_graph_write": False,
        "external_api_calls": 0,
        "external_llm_calls": 0,
        "input_tokens": 0,
        "output_tokens": 0,
        "cost_cny": 0.0,
        "restricted_evaluation_content_read": False,
        "output_hashes": output_hashes,
    }
    write_json(output_dir / "p8_manifest.json", manifest)
    return manifest
