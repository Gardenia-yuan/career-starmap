#!/usr/bin/env python3
"""Audit V32-T04's common three-backend community interface."""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.discovery.community_backends import CommunityRunConfig, get_community_backend


PROTOCOL = ROOT / "config" / "competition_v3_2_protocol.json"
GRAPH = ROOT / "outputs" / "full_2022_2026_v3_1" / "discovery_current" / "目标窗口技能共现图.json"
HISTORICAL = ROOT / "outputs" / "full_2022_2026_v3_1" / "experiments" / "community_algorithms" / "community_algorithm_comparison.json"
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


def main() -> None:
    protocol = read_json(PROTOCOL)
    graph_payload = read_json(GRAPH)
    historical = read_json(HISTORICAL)
    names = {row["skill_id"] for row in graph_payload["nodes"]}
    adjacency: dict[str, dict[str, float]] = {node: {} for node in names}
    for edge in graph_payload["edges"]:
        left, right, weight = edge["source"], edge["target"], float(edge["weight"])
        adjacency[left][right] = weight
        adjacency[right][left] = weight

    graph_hash_before = sha256(GRAPH)
    config = CommunityRunConfig(resolution=1.0, seed=2026, weight_field="weight")
    results: dict[str, Any] = {}
    all_repeatable = True
    all_cover_graph = True
    for name in protocol["community_backends"]:
        backend = get_community_backend(name)
        first = backend.detect(adjacency, config)
        second = backend.detect(adjacency, config)
        repeatable = first.partition_sha256 == second.partition_sha256
        covers_graph = first.node_count == len(names)
        all_repeatable = all_repeatable and repeatable
        all_cover_graph = all_cover_graph and covers_graph
        results[name] = {
            "backend": first.backend,
            "community_count": first.community_count,
            "node_count": first.node_count,
            "partition_sha256": first.partition_sha256,
            "repeat_partition_sha256": second.partition_sha256,
            "same_seed_repeatable": repeatable,
            "covers_every_graph_node_once": covers_graph,
            "runtime_seconds": round(first.runtime_seconds, 6),
            "config": asdict(first.config),
        }

    historical_current = historical["methods"]["current_deterministic_louvain_first_phase"]["reasonable_parameters"]
    current = results["current_deterministic_louvain_first_phase"]
    checks = {
        "exact_three_declared_backends": set(results) == {
            "current_deterministic_louvain_first_phase", "standard_multilevel_louvain", "leiden"
        },
        "same_graph_for_all_backends": all(row["node_count"] == len(names) for row in results.values()),
        "same_weight_resolution_seed_contract": all(
            row["config"] == asdict(config) for row in results.values()
        ),
        "same_seed_repeatability": all_repeatable,
        "partition_is_total_and_non_overlapping": all_cover_graph,
        "current_backend_reproduces_frozen_partition": (
            current["partition_sha256"] == historical_current["partition_sha256"]
            and current["community_count"] == historical_current["raw"]["community_count"]
        ),
        "frozen_graph_not_modified": graph_hash_before == sha256(GRAPH),
    }
    status = "PASS" if all(checks.values()) else "FAIL"
    audit = {
        "schema_version": "career_starmap_competition_v3_2_t04_audit_v1",
        "task_id": "V32-T04",
        "status": status,
        "created_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "scope": "partition-only adapters; downstream split/support/semantic contracts deliberately excluded",
        "input_graph": {
            "path": GRAPH.relative_to(ROOT).as_posix(),
            "sha256": graph_hash_before,
            "nodes": len(names),
            "edges": len(graph_payload["edges"]),
            "rebuilt": False,
        },
        "fairness_contract": asdict(config),
        "results": results,
        "checks": checks,
        "limitations": [
            "This task validates a fair common partition interface; candidate-level superiority is evaluated later.",
            "Runtime is descriptive and may vary by machine; it is not used as the sole default-backend criterion.",
        ],
    }
    write_json(OUT / "manifests" / "V32_T04_community_backend_manifest.json", audit)
    write_json(OUT / "audits" / "V32_T04_community_backend.json", audit)
    print(json.dumps({"task_id": "V32-T04", "status": status, "checks": checks, "results": results}, ensure_ascii=False, indent=2))
    if status != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
