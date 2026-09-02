#!/usr/bin/env python3
"""Adapt all current v3.1 candidates to immutable v3.2 GovernanceBundles."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sys
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.agent_governance.evidence.bundle_builder import build_new_job_bundles
from src.agent_governance.evidence.scope_builder import build_evidence_scope, evidence_scope_hash
from src.agent_governance.schemas import DatasetRole, GovernanceBundle


PARENT = ROOT / "outputs" / "full_2022_2026_v3_1"
OUT = ROOT / "outputs" / "competition_v3_2"
CANDIDATES = PARENT / "discovery_current" / "候选新岗位发现结果表.json"
EVIDENCE = PARENT / "discovery_current" / "JD证据表.json"
CLUSTERS = PARENT / "discovery_current" / "目标窗口能力簇.json"
STRUCTURED = PARENT / "duplicate_aware" / "structured_jds_t15_slim.jsonl"
PARENT_MANIFEST = PARENT / "full_run_manifest.json"
AGENT_CONFIG = ROOT / "config" / "agent_governance_v1.json"
STABILITY = OUT / "experiments" / "stability" / "candidate_stability.json"
CONSENSUS = OUT / "experiments" / "community_algorithms" / "candidate_cross_algorithm_consensus.json"
ROLE_NOVELTY = OUT / "role_novelty" / "role_novelty_evidence.json"
BUNDLE_ROOT = OUT / "agent_governance" / "bundles"
SCOPE_ROOT = OUT / "agent_governance" / "evidence_scopes"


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
    candidates = read_json(CANDIDATES)
    original_candidate_hash = sha256(CANDIDATES)
    original_evidence = read_json(EVIDENCE)
    clusters = read_json(CLUSTERS)
    config = read_json(AGENT_CONFIG)
    stability = {
        row["stable_candidate_id"]: row for row in read_json(STABILITY)["candidates"]
    }
    consensus = {
        row["stable_candidate_id"]: row for row in read_json(CONSENSUS)["candidates"]
    }
    role_novelty = {
        row["stable_candidate_id"]: row for row in read_json(ROLE_NOVELTY)["candidates"]
    }
    legacy_to_stable = {row["candidate_id"]: row["stable_candidate_id"] for row in candidates}

    adapted = []
    for row in candidates:
        stable_id = row["stable_candidate_id"]
        stability_row = stability[stable_id]
        consensus_row = consensus[stable_id]
        support = row.get("score_diagnostics") or {}
        copied = dict(row)
        copied["legacy_candidate_id"] = row["candidate_id"]
        copied["candidate_id"] = stable_id
        copied["target_partial_year"] = True
        copied["community_stability_level"] = stability_row["stability_level"]
        copied["cross_algorithm_consensus_count"] = consensus_row["consensus_algorithm_count"]
        copied["competition_v3_2_support"] = {
            "raw_record_support": support.get("raw_record_support"),
            "independent_text_support": support.get("independent_text_support"),
            "independent_enterprise_support": support.get("independent_enterprise_support"),
            "duplicate_adjusted_support": support.get("duplicate_adjusted_support"),
        }
        copied["competition_v3_2_scores"] = dict(row.get("unified_v2") or {})
        copied["competition_v3_2_stability"] = {
            key: stability_row.get(key)
            for key in (
                "community_stability", "skill_core_stability", "stability_level",
                "rank_median", "rank_p10", "rank_p90", "rank_basis", "stable_core_skill_names"
            )
        }
        copied["competition_v3_2_consensus"] = {
            key: consensus_row.get(key)
            for key in (
                "consensus_algorithm_count", "matched_algorithms", "best_match_algorithm",
                "best_match_weighted_jaccard", "cross_algorithm_stable", "score_integration"
            )
        }
        copied["competition_v3_2_role_novelty"] = role_novelty[stable_id]
        adapted.append(copied)

    evidence = []
    for row in original_evidence:
        legacy = row.get("candidate_id")
        if legacy not in legacy_to_stable:
            continue
        copied = dict(row)
        copied["legacy_candidate_id"] = legacy
        copied["candidate_id"] = legacy_to_stable[legacy]
        evidence.append(copied)

    # The bundle builder only needs current-window records; filtering while
    # reading avoids retaining the other four years in memory.
    structured = []
    with STRUCTURED.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            if int(row.get("year") or 0) == 2026:
                structured.append(row)

    input_hash = sha256(PARENT_MANIFEST)
    config_hash = sha256(AGENT_CONFIG)
    bundles = build_new_job_bundles(
        adapted,
        evidence,
        structured,
        clusters,
        config,
        input_hash,
        config_hash,
        max_candidates=len(adapted),
    )
    scopes = [
        build_evidence_scope(
            bundle,
            structured,
            clusters,
            dataset_role=DatasetRole.PRODUCTION,
            max_records_per_call=5,
            max_total_records=20,
        )
        for bundle in bundles
    ]

    BUNDLE_ROOT.mkdir(parents=True, exist_ok=True)
    SCOPE_ROOT.mkdir(parents=True, exist_ok=True)
    manifest_rows = []
    for bundle, scope in zip(bundles, scopes):
        bundle_path = BUNDLE_ROOT / f"{bundle.subject_id}.json"
        scope_path = SCOPE_ROOT / f"{scope.subject_id}.json"
        write_json(bundle_path, bundle.model_dump(mode="json"))
        write_json(scope_path, scope.model_dump(mode="json"))
        manifest_rows.append({
            "stable_candidate_id": bundle.subject_id,
            "bundle_path": bundle_path.relative_to(ROOT).as_posix(),
            "bundle_hash": bundle.bundle_hash,
            "bundle_file_sha256": sha256(bundle_path),
            "scope_path": scope_path.relative_to(ROOT).as_posix(),
            "scope_hash": evidence_scope_hash(scope),
            "scope_file_sha256": sha256(scope_path),
            "allowed_evidence_count": len(bundle.allowed_evidence),
            "authorized_jd_count": len(scope.authorized_jd_ids),
            "risk_flags": bundle.risk_flags,
        })

    model_roundtrip = all(
        GovernanceBundle.model_validate_json(
            (BUNDLE_ROOT / f"{bundle.subject_id}.json").read_text(encoding="utf-8")
        )
        for bundle in bundles
    )
    checks = {
        "all_164_candidates_adapted": len(bundles) == len(scopes) == 164,
        "stable_candidate_ids_are_subject_ids": {
            bundle.subject_id for bundle in bundles
        } == {row["stable_candidate_id"] for row in candidates},
        "governance_bundle_schema_roundtrip": bool(model_roundtrip),
        "four_support_dimensions_attached": all(
            len(bundle.source_candidate["competition_v3_2_support"]) == 4 for bundle in bundles
        ),
        "unified_five_dimensions_attached": all(
            set(bundle.source_candidate["competition_v3_2_scores"]) >= {
                "demand", "emergence", "cohesion", "skill_novelty", "market_diffusion"
            }
            for bundle in bundles
        ),
        "stability_and_consensus_attached": all(
            bundle.source_candidate.get("competition_v3_2_stability")
            and bundle.source_candidate.get("competition_v3_2_consensus")
            for bundle in bundles
        ),
        "role_novelty_evidence_attached": all(
            bundle.source_candidate.get("competition_v3_2_role_novelty")
            and bundle.source_candidate["competition_v3_2_role_novelty"].get("evidence_only_not_overall_score")
            for bundle in bundles
        ),
        "partial_year_locked_and_disclosed": all(bundle.time_window.partial_year for bundle in bundles),
        "formal_publication_forbidden": all(not bundle.formal_publication_allowed for bundle in bundles),
        "evidence_belongs_to_stable_subject": all(
            evidence_record.subject_id == bundle.subject_id
            for bundle in bundles for evidence_record in bundle.allowed_evidence
        ),
        "candidate_source_not_modified": original_candidate_hash == sha256(CANDIDATES),
    }
    status = "PASS" if all(checks.values()) else "FAIL"
    manifest = {
        "schema_version": "career_starmap_competition_v3_2_governance_bundle_manifest_v1",
        "task_id": "V32-T10",
        "status": status,
        "created_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "counts": {
            "candidates": len(candidates),
            "bundles": len(bundles),
            "evidence_scopes": len(scopes),
            "current_structured_records_loaded": len(structured),
            "allowed_evidence_records": sum(len(bundle.allowed_evidence) for bundle in bundles),
        },
        "rows": manifest_rows,
        "checks": checks,
        "input_sha256": {
            path.relative_to(ROOT).as_posix(): sha256(path)
            for path in (CANDIDATES, EVIDENCE, CLUSTERS, STRUCTURED, PARENT_MANIFEST, AGENT_CONFIG, STABILITY, CONSENSUS, ROLE_NOVELTY)
        },
        "safety": {
            "dataset_role": "production",
            "external_api_called": False,
            "formal_candidate_write": False,
            "formal_dictionary_write": False,
            "formal_graph_write": False,
            "human_labels_modified": False,
        },
    }
    write_json(OUT / "manifests" / "V32_T10_governance_bundle_manifest.json", manifest)
    write_json(OUT / "audits" / "V32_T10_governance_bundle_adapter.json", manifest)
    print(json.dumps({"task_id": "V32-T10", "status": status, "counts": manifest["counts"], "checks": checks}, ensure_ascii=False, indent=2))
    if status != "PASS":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
