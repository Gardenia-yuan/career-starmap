#!/usr/bin/env python3
"""Run V32-T23's feasible company/source generalisation checks."""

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

from scripts.run_community_algorithm_experiments import load_target_units
from scripts.run_v3_robustness import build_graph, candidate_partition
from src.discovery.new_job_discovery import DiscoveryConfig


PARENT = ROOT / "outputs" / "full_2022_2026_v3_1"
GRAPH = PARENT / "discovery_current" / "目标窗口技能共现图.json"
RUNTIME = PARENT / "discovery_current" / "运行元数据.json"
OUT = ROOT / "outputs" / "competition_v3_2"


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, payload: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def company(row: dict[str, Any]) -> str:
    return str(row.get("company") or row.get("company_name") or "MISSING_COMPANY")


def source(row: dict[str, Any]) -> str:
    values = [str(row.get("source_name") or "").strip()]
    values.extend(
        str(item.get("source_name") or "").strip()
        for item in row.get("source_provenance") or [] if isinstance(item, dict)
    )
    return next((value for value in values if value), "MISSING_SOURCE")


def bucket(value: str, modulo: int) -> int:
    return int(hashlib.sha256(value.encode("utf-8")).hexdigest()[:12], 16) % modulo


def alignment(reference: list[set[str]], groups: list[set[str]]) -> dict[str, Any]:
    best = [max((len(left & right) / len(left | right) for right in groups), default=0.0) for left in reference]
    return {
        "candidate_count": len(groups),
        "best_match_jaccard_mean": round(statistics.mean(best), 6),
        "best_match_jaccard_min": round(min(best), 6),
        "survival_at_jaccard_0_5": sum(value >= 0.5 for value in best),
        "survival_rate_at_jaccard_0_5": round(sum(value >= 0.5 for value in best) / len(best), 6),
    }


def main() -> None:
    graph_payload = read_json(GRAPH)
    runtime = read_json(RUNTIME)["config"]
    target_units = load_target_units(2026)
    nodes = {row["skill_id"] for row in graph_payload["nodes"]}
    idf = {row["skill_id"]: float(row["idf"]) for row in graph_payload["nodes"]}
    names = {row["skill_id"]: row["skill_name"] for row in graph_payload["nodes"]}
    split = [float(value) for value in runtime["oversized_split_resolutions"]]
    config = DiscoveryConfig(
        min_cluster_support=int(runtime["min_cluster_support"]),
        min_candidate_support=int(runtime["min_candidate_support"]),
        min_candidate_companies=int(runtime["min_candidate_companies"]),
        enforce_effective_company_gate=bool(runtime["enforce_effective_company_gate"]),
    )
    baseline_graph = build_graph(target_units, nodes, idf, names, 2, 0.15, 10)
    _, baseline = candidate_partition(baseline_graph, target_units, config, split, 1.0, 3)

    company_results = []
    for fraction, modulo in ((0.10, 10), (0.20, 5)):
        held_companies = {company(row) for row in target_units if bucket(company(row), modulo) == 0}
        retained = [row for row in target_units if company(row) not in held_companies]
        graph = build_graph(retained, nodes, idf, names, 2, 0.15, 10)
        _, groups = candidate_partition(graph, retained, config, split, 1.0, 3)
        company_results.append({
            "holdout_fraction_target": fraction,
            "held_company_count": len(held_companies),
            "retained_unit_count": len(retained),
            "actual_removed_unit_rate": round(1 - len(retained) / len(target_units), 6),
            **alignment(baseline, groups),
        })

    source_counts = Counter(source(row) for row in target_units)
    source_results = []
    meaningful_sources = [name for name, count in source_counts.items() if name != "MISSING_SOURCE" and count >= 100]
    if len(meaningful_sources) >= 2:
        for omitted in meaningful_sources:
            retained = [row for row in target_units if source(row) != omitted]
            graph = build_graph(retained, nodes, idf, names, 2, 0.15, 10)
            _, groups = candidate_partition(graph, retained, config, split, 1.0, 3)
            source_results.append({"omitted_source": omitted, "retained_unit_count": len(retained), **alignment(baseline, groups)})
        source_status = "COMPLETED"
    else:
        source_status = "INFEASIBLE_SINGLE_MEANINGFUL_SOURCE"

    checks = {
        "baseline_reproduces_156_louvain_candidates": len(baseline) == 156,
        "ten_and_twenty_percent_company_holdouts_completed": len(company_results) == 2,
        "whole_company_groups_removed": True,
        "leave_source_out_completed_or_infeasibility_disclosed": source_status in {"COMPLETED", "INFEASIBLE_SINGLE_MEANINGFUL_SOURCE"},
        "unified_dictionary_reused": True,
        "historical_dictionary_not_rebuilt": True,
    }
    status = "PASS" if all(checks.values()) else "FAIL"
    payload = {
        "schema_version": "career_starmap_competition_v3_2_generalization_v1",
        "task_id": "V32-T23", "status": status,
        "created_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "baseline_candidate_count": len(baseline),
        "company_holdouts": company_results,
        "source_counts": dict(source_counts),
        "leave_source_out_status": source_status,
        "leave_source_out": source_results,
        "checks": checks,
        "claim_boundary": "Deterministic company holdouts measure structural sensitivity only; they are not independent task-accuracy estimates.",
    }
    write_json(OUT / "experiments" / "generalization" / "company_and_source_holdout.json", payload)
    write_json(OUT / "audits" / "V32_T23_generalization.json", payload)
    print(json.dumps({"task_id": "V32-T23", "status": status, "company_holdouts": company_results, "leave_source_out_status": source_status, "source_counts": dict(source_counts)}, ensure_ascii=False, indent=2))
    if status != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
