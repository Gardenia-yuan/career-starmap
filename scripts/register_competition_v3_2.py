from __future__ import annotations

import hashlib
import json
import subprocess
from datetime import datetime
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "config" / "competition_v3_2_protocol.json"
OUTPUT_ROOT = ROOT / "outputs" / "competition_v3_2"
MANIFEST_PATH = OUTPUT_ROOT / "manifests" / "v3_2_parent_manifest.json"
AUDIT_PATH = OUTPUT_ROOT / "audits" / "V32_T00_registration.json"


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def git_revision() -> str:
    completed = subprocess.run(
        ["git", "rev-parse", "HEAD"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    return completed.stdout.strip() if completed.returncode == 0 else "UNAVAILABLE"


def resolve_manifest_path(raw_path: str) -> Path:
    path = Path(raw_path)
    return path if path.is_absolute() else ROOT / path


def main() -> int:
    started_at = datetime.now().astimezone().isoformat(timespec="seconds")
    config = read_json(CONFIG_PATH)
    errors: list[str] = []
    warnings: list[str] = []

    expected_output = (ROOT / config["output_root"]).resolve()
    if expected_output != OUTPUT_ROOT.resolve():
        errors.append("OUTPUT_ROOT_CONTRACT_MISMATCH")

    protected_roots = [(ROOT / item).resolve() for item in config["protected_roots"]]
    if any(OUTPUT_ROOT.resolve() == item or OUTPUT_ROOT.resolve().is_relative_to(item) for item in protected_roots):
        errors.append("OUTPUT_ROOT_INSIDE_PROTECTED_ROOT")

    assets: dict[str, dict[str, Any]] = {}
    for relative in config["key_parent_assets"]:
        path = ROOT / relative
        if not path.is_file():
            errors.append(f"MISSING_KEY_PARENT_ASSET:{relative}")
            continue
        assets[relative] = {"bytes": path.stat().st_size, "sha256": sha256(path)}

    t22_path = ROOT / "outputs/full_2022_2026_v3_1/audits/T22_final_repository_audit.json"
    t22 = read_json(t22_path) if t22_path.is_file() else {}
    if t22.get("status") != "PASS":
        errors.append("T22_PARENT_NOT_PASS")

    required = config["required_parent_facts"]
    t22_counts = t22.get("counts", {})
    for key in ("active_test_failures", "p8_frozen_assets", "p8_hash_mismatches"):
        if t22_counts.get(key) != required[key]:
            errors.append(f"T22_FACT_MISMATCH:{key}")

    graph_path = ROOT / "outputs/full_2022_2026_v3_1/discovery_current/目标窗口技能共现图.json"
    graph = read_json(graph_path) if graph_path.is_file() else {}
    graph_nodes = len(graph.get("nodes", []))
    graph_edges = len(graph.get("edges", []))
    if graph_nodes != required["graph_nodes"]:
        errors.append("GRAPH_NODE_COUNT_MISMATCH")
    if graph_edges != required["graph_edges"]:
        errors.append("GRAPH_EDGE_COUNT_MISMATCH")

    candidate_path = ROOT / "outputs/full_2022_2026_v3_1/discovery_current/候选新岗位发现结果表.json"
    candidate_payload = read_json(candidate_path) if candidate_path.is_file() else []
    candidates = candidate_payload if isinstance(candidate_payload, list) else candidate_payload.get("candidates", [])
    channel_counts: dict[str, int] = {}
    for row in candidates:
        channel = str(row.get("cluster_method") or row.get("discovery_channel") or row.get("source_channel") or "UNKNOWN")
        channel_counts[channel] = channel_counts.get(channel, 0) + 1
    if len(candidates) != required["candidate_count"]:
        errors.append("CANDIDATE_COUNT_MISMATCH")

    p8_path = ROOT / "outputs/p8_competition_evidence_v1/p8_manifest.json"
    p8 = read_json(p8_path) if p8_path.is_file() else {}
    p8_expected = p8.get("frozen_hashes_after", {})
    p8_mismatches: list[dict[str, str]] = []
    p8_missing: list[str] = []
    for raw_path, expected_hash in p8_expected.items():
        path = resolve_manifest_path(raw_path)
        if not path.is_file():
            p8_missing.append(str(path))
            continue
        actual_hash = sha256(path)
        if actual_hash.lower() != str(expected_hash).lower():
            p8_mismatches.append(
                {"path": str(path), "expected_sha256": str(expected_hash), "actual_sha256": actual_hash}
            )
    if len(p8_expected) != required["p8_frozen_assets"]:
        errors.append("P8_FROZEN_ASSET_COUNT_MISMATCH")
    if p8_missing:
        errors.append("P8_FROZEN_ASSET_MISSING")
    if p8_mismatches:
        errors.append("P8_FROZEN_ASSET_HASH_MISMATCH")

    agent_manifest_path = ROOT / "outputs/agent_governance_v1_3_acceptance/v1_3_release_candidate_manifest.json"
    agent_manifest = read_json(agent_manifest_path) if agent_manifest_path.is_file() else {}
    agent_status = str(agent_manifest.get("status") or "")
    if "KEEP_CHAMPION" not in agent_status:
        warnings.append("AGENT_V1_3_STATUS_DOES_NOT_CONTAIN_KEEP_CHAMPION")

    manifest = {
        "schema_version": "career_starmap_competition_v3_2_parent_manifest_v1",
        "version": config["version"],
        "status": "REGISTERED" if not errors else "REGISTRATION_FAILED",
        "created_at": started_at,
        "parent_version": config["parent_version"],
        "business_cutoff": config["business_cutoff"],
        "partial_year": config["partial_year"],
        "dictionary_policy": config["dictionary_policy"],
        "evaluation_policy": config["evaluation_policy"],
        "code_revision": git_revision(),
        "protocol": str(CONFIG_PATH.relative_to(ROOT)).replace("\\", "/"),
        "protocol_sha256": sha256(CONFIG_PATH),
        "parent_assets": assets,
        "parent_facts": {
            "graph_nodes": graph_nodes,
            "graph_edges": graph_edges,
            "candidate_count": len(candidates),
            "candidate_channel_counts": channel_counts,
            "t22_status": t22.get("status"),
            "p8_frozen_asset_count": len(p8_expected),
            "p8_hash_mismatch_count": len(p8_mismatches),
            "p8_missing_count": len(p8_missing),
            "aidd_primary_id": p8.get("aidd_primary_id"),
            "agent_v1_3_status": agent_status,
            "agent_v1_3_effect_superiority_over_c1_established": (
                agent_manifest.get("innovation_acceptance", {}).get("effect_superiority_over_c1_established")
            ),
        },
        "protected_roots": config["protected_roots"],
        "formal_asset_writes": 0,
        "external_api_called": False,
        "restricted_data_read": False,
        "errors": errors,
        "warnings": warnings,
    }
    write_json(MANIFEST_PATH, manifest)

    completed_at = datetime.now().astimezone().isoformat(timespec="seconds")
    audit = {
        "schema_version": "career_starmap_competition_v3_2_audit_v1",
        "task_id": "V32-T00",
        "status": "PASS" if not errors else "FAIL",
        "started_at": started_at,
        "completed_at": completed_at,
        "inputs": [str(CONFIG_PATH.relative_to(ROOT)).replace("\\", "/"), *config["key_parent_assets"]],
        "input_sha256": {**{str(CONFIG_PATH.relative_to(ROOT)).replace("\\", "/"): sha256(CONFIG_PATH)}, **{key: value["sha256"] for key, value in assets.items()}},
        "configuration": config,
        "config_sha256": sha256(CONFIG_PATH),
        "code_version": git_revision(),
        "outputs": [str(MANIFEST_PATH.relative_to(ROOT)).replace("\\", "/"), str(AUDIT_PATH.relative_to(ROOT)).replace("\\", "/")],
        "output_sha256": {str(MANIFEST_PATH.relative_to(ROOT)).replace("\\", "/"): sha256(MANIFEST_PATH)},
        "counts": {
            "key_parent_assets": len(assets),
            "graph_nodes": graph_nodes,
            "graph_edges": graph_edges,
            "candidates": len(candidates),
            "p8_frozen_assets": len(p8_expected),
            "p8_missing": len(p8_missing),
            "p8_hash_mismatches": len(p8_mismatches),
        },
        "metrics": {},
        "checks": {
            "parent_t22_pass": t22.get("status") == "PASS",
            "key_parent_assets_present": len(assets) == len(config["key_parent_assets"]),
            "graph_contract_matches": graph_nodes == required["graph_nodes"] and graph_edges == required["graph_edges"],
            "candidate_contract_matches": len(candidates) == required["candidate_count"],
            "p8_assets_63_of_63_match": len(p8_expected) == 63 and not p8_missing and not p8_mismatches,
            "aidd_primary_id_registered": bool(p8.get("aidd_primary_id")),
            "agent_v1_3_registered": bool(agent_status),
            "output_root_isolated": not any(OUTPUT_ROOT.resolve() == item or OUTPUT_ROOT.resolve().is_relative_to(item) for item in protected_roots),
        },
        "warnings": warnings,
        "errors": errors,
        "details": {"candidate_channel_counts": channel_counts, "p8_missing": p8_missing, "p8_mismatches": p8_mismatches},
        "external_api_called": False,
        "restricted_data_read": False,
        "formal_asset_writes": 0,
        "frozen_asset_drift": len(p8_mismatches),
        "next_gate": "V32-T01" if not errors else "STOP_AND_RESTORE_PARENT_ASSETS",
    }
    write_json(AUDIT_PATH, audit)
    return 0 if not errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
