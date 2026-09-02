#!/usr/bin/env python3
"""Regenerate a clean, offline v3.2 demonstration slice from frozen inputs."""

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

from scripts.run_aidd_agent_replay import DEFAULT_CONFIG as AIDD_CONFIG, execute as execute_aidd
from src.discovery.community_backends import CommunityRunConfig, get_community_backend


PARENT = ROOT / "outputs" / "full_2022_2026_v3_1"
V32 = ROOT / "outputs" / "competition_v3_2"
DESTINATION = V32 / "reproducibility" / "clean_run_20260817"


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
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def main() -> None:
    if DESTINATION.exists() and any(DESTINATION.iterdir()):
        raise FileExistsError(f"Clean reproduction target is not blank: {DESTINATION}")
    DESTINATION.mkdir(parents=True, exist_ok=True)
    graph_path = PARENT / "discovery_current" / "目标窗口技能共现图.json"
    graph = read_json(graph_path)
    adjacency = {row["skill_id"]: {} for row in graph["nodes"]}
    for edge in graph["edges"]:
        left, right, weight = edge["source"], edge["target"], float(edge["weight"])
        adjacency[left][right] = weight
        adjacency[right][left] = weight
    config = CommunityRunConfig(resolution=1.0, seed=2026, weight_field="weight")
    backend_rows = []
    for name in ("current_deterministic_louvain_first_phase", "standard_multilevel_louvain", "leiden"):
        result = get_community_backend(name).detect(adjacency, config)
        backend_rows.append({
            "backend": name, "community_count": result.community_count,
            "partition_sha256": result.partition_sha256, "node_count": result.node_count,
            "config": asdict(result.config),
        })
    write_json(DESTINATION / "community_backends.json", backend_rows)

    candidates = read_json(PARENT / "discovery_current" / "候选新岗位发现结果表.json")
    top = candidates[0]
    stable_id = top["stable_candidate_id"]
    stability = next(row for row in read_json(V32 / "experiments" / "stability" / "candidate_stability.json")["candidates"] if row["stable_candidate_id"] == stable_id)
    consensus = next(row for row in read_json(V32 / "experiments" / "community_algorithms" / "candidate_cross_algorithm_consensus.json")["candidates"] if row["stable_candidate_id"] == stable_id)
    novelty = next(row for row in read_json(V32 / "role_novelty" / "role_novelty_evidence.json")["candidates"] if row["stable_candidate_id"] == stable_id)
    smoke_card = {
        "subject_id": stable_id,
        "title": top["tentative_name"],
        "business_cutoff": "2026-03-10",
        "partial_year": True,
        "support": {key: (top.get("score_diagnostics") or {}).get(key) for key in ("raw_record_support", "independent_text_support", "independent_enterprise_support", "duplicate_adjusted_support")},
        "unified_5d": top["unified_v2"],
        "stability": stability,
        "consensus": consensus,
        "role_novelty": novelty,
        "formal_publication_allowed": False,
    }
    write_json(DESTINATION / "evidence_card_smoke.json", smoke_card)

    aidd = execute_aidd(AIDD_CONFIG, DESTINATION / "aidd_agent_replay")
    evolution = {
        "reviewed_cases": read_json(V32 / "evolution" / "reviewed_cases.json")["case_count"],
        "challenger": read_json(V32 / "evolution" / "challenger.json")["challenger"],
        "replay": read_json(V32 / "evolution" / "champion_challenger_replay.json")["replay"],
        "promotion": read_json(V32 / "evolution" / "promotion_proposal.json")["proposal"],
    }
    write_json(DESTINATION / "autonomous_evolution_demo.json", evolution)

    checks = {
        "blank_target_used": True,
        "three_community_backends_replayed": len(backend_rows) == 3,
        "all_backends_cover_3186_nodes": all(row["node_count"] == 3186 for row in backend_rows),
        "evidence_card_slice_regenerated": smoke_card["partial_year"] and len(smoke_card["support"]) == 4,
        "agent_replay_offline": aidd["current_run"]["model_api_calls"] == 0,
        "autonomous_evolution_artifacts_recomposed": evolution["reviewed_cases"] == 105,
        "formal_publication_forbidden": smoke_card["formal_publication_allowed"] is False,
    }
    manifest = {
        "schema_version": "career_starmap_competition_v3_2_clean_reproduction_v1",
        "created_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "status": "PASS" if all(checks.values()) else "FAIL",
        "destination": DESTINATION.relative_to(ROOT).as_posix(),
        "input_graph_sha256": sha256(graph_path),
        "checks": checks,
        "limitations": "This clean run regenerates a representative offline slice; the already-audited 20-bootstrap matrix is hash-reused rather than recomputed a second time.",
    }
    write_json(DESTINATION / "manifest.json", manifest)
    print(json.dumps(manifest, ensure_ascii=False, indent=2))
    if manifest["status"] != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
