from __future__ import annotations

import hashlib
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable, Mapping


ROOT = Path(__file__).resolve().parents[2]

FINAL_TO_LIFECYCLE = {
    "PROPOSE_NEW_POSITION": "APPROVED",
    "UPDATE_EXISTING_POSITION": "APPROVED",
    "DIRECTION_OR_VARIANT": "MERGED",
    "DEFER": "DEFERRED",
    "REJECT": "REJECTED",
}


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _lines(value: str) -> list[str]:
    return [line.strip() for line in str(value or "").splitlines() if line.strip()]


def _pipe(value: str) -> list[str]:
    return [item.strip() for item in str(value or "").split("|") if item.strip()]


def _candidate_skills(display_name: str) -> list[str]:
    stem = str(display_name).replace("能力簇（待审核命名）", "").strip()
    return [item.strip() for item in stem.split("+") if item.strip()]


def snapshot_frozen_assets(manifest: Mapping[str, Any]) -> dict[str, dict[str, str]]:
    snapshot: dict[str, dict[str, str]] = {}
    for name, item in manifest["source_artifact_hashes"].items():
        path = ROOT / item["path"]
        if not path.is_file():
            raise FileNotFoundError(f"Frozen source missing: {path}")
        snapshot[name] = {"path": item["path"], "sha256": file_sha256(path)}
    return snapshot


def build_reviewed_governance_artifact(
    review_report: Mapping[str, Any],
    queue_source: Mapping[str, Any],
    workbook_path: Path,
) -> dict[str, Any]:
    if review_report["status"] != "PASS" or not review_report["phase7_enabled"]:
        raise ValueError("HUMAN_REVIEW_VALIDATION_NOT_PASSED")
    source_by_id = {
        row["stable_candidate_id"]: row for row in queue_source["queue_rows"]
    }
    records: list[dict[str, Any]] = []
    for reviewed in review_report["review_rows"]:
        candidate_id = reviewed["stable_candidate_id"]
        source = source_by_id[candidate_id]
        decision = reviewed["resolved_human_decision"]
        records.append(
            {
                "stable_candidate_id": candidate_id,
                "candidate_display_name": source["candidate_display_name"],
                "system_governance_recommendation": reviewed[
                    "system_governance_recommendation"
                ],
                "human_review_action": reviewed["human_review_action"],
                "final_governance_decision": decision,
                "candidate_lifecycle_status": FINAL_TO_LIFECYCLE[decision],
                "target_existing_role_id": reviewed[
                    "human_target_existing_role_id"
                ],
                "target_existing_role_name": reviewed[
                    "human_target_existing_role_name"
                ],
                "human_review_note": reviewed["human_review_note"],
                "human_confidence": reviewed["human_confidence"],
                "reviewer_id": reviewed["reviewer_id"],
                "reviewed_at": reviewed["reviewed_at"],
                "discovery_rank": source["discovery_rank"],
                "discovery_score": source["discovery_score"],
                "independent_support": source["independent_support"],
                "representative_jd_count": source["representative_jd_count"],
                "representative_company_count": source[
                    "representative_company_count"
                ],
                "quality_flags": _pipe(source["quality_flags"]),
                "governance_dimensions": {
                    "existing_role_coverage": source["existing_role_coverage"],
                    "duty_closure_difference": source[
                        "duty_closure_difference"
                    ],
                    "output_difference": source["output_difference"],
                    "cross_company_boundary_repeat": source[
                        "cross_company_boundary_repeat"
                    ],
                },
                "candidate_skills": _candidate_skills(
                    source["candidate_display_name"]
                ),
                "responsibility_patterns": _lines(
                    source["key_responsibility_patterns"]
                ),
                "business_outputs": _lines(source["key_business_outputs"]),
                "scenarios": _lines(source["key_scenarios"]),
                "evidence_ids": _pipe(source["key_evidence_ids"]),
            }
        )
    decisions = Counter(row["final_governance_decision"] for row in records)
    lifecycle = Counter(row["candidate_lifecycle_status"] for row in records)
    return {
        "schema_version": "phase6_3_reviewed_governance_artifact_v1",
        "artifact_status": "HUMAN_REVIEW_VALIDATED",
        "source_review_workbook": str(workbook_path),
        "source_review_workbook_sha256": review_report["workbook_sha256"],
        "candidate_count": len(records),
        "decision_distribution": dict(decisions),
        "lifecycle_distribution": dict(lifecycle),
        "records": records,
        "phase7_enabled": True,
        "formal_position_dictionary_write_allowed": False,
        "formal_skill_dictionary_write_allowed": False,
        "formal_graph_write_allowed": False,
        "external_api_calls": 0,
        "llm_calls": 0,
        "cost_cny": 0.0,
    }


def _evidence_refs(record: Mapping[str, Any]) -> list[dict[str, str]]:
    return [
        {"source": "CANDIDATE_SEMANTIC_EVIDENCE", "evidence_id": evidence_id}
        for evidence_id in record["evidence_ids"]
    ]


def build_phase7_artifacts(
    reviewed: Mapping[str, Any],
    temporal_changes: Iterable[Mapping[str, Any]],
    temporal_evidence: Iterable[Mapping[str, Any]],
) -> dict[str, Any]:
    records = list(reviewed["records"])
    temporal_rows = list(temporal_changes)
    evidence_rows = list(temporal_evidence)

    new_assets: list[dict[str, Any]] = []
    structural_changes: list[dict[str, Any]] = []
    direction_archive: list[dict[str, Any]] = []
    deferred_pool: list[dict[str, Any]] = []
    rejected_archive: list[dict[str, Any]] = []

    for record in records:
        decision = record["final_governance_decision"]
        common = {
            "stable_candidate_id": record["stable_candidate_id"],
            "candidate_display_name": record["candidate_display_name"],
            "candidate_skills": record["candidate_skills"],
            "responsibility_patterns": record["responsibility_patterns"],
            "business_outputs": record["business_outputs"],
            "scenarios": record["scenarios"],
            "governance_dimensions": record["governance_dimensions"],
            "semantic_evidence": _evidence_refs(record),
            "quality_flags": record["quality_flags"],
            "review_provenance": {
                "human_review_action": record["human_review_action"],
                "human_confidence": record["human_confidence"],
                "reviewer_id": record["reviewer_id"],
                "reviewed_at": record["reviewed_at"],
                "human_review_note": record["human_review_note"],
            },
            "formal_dictionary_write": False,
            "formal_graph_write": False,
        }
        if decision == "PROPOSE_NEW_POSITION":
            new_assets.append(
                {
                    "asset_id": f"NEW_POSITION_ASSET_{record['stable_candidate_id']}",
                    "asset_type": "NEW_POSITION_CANDIDATE",
                    "working_label": "AIDD（AI辅助药物研发）岗位候选"
                    if record["stable_candidate_id"] == "CAND_2023_D7080B349414"
                    else record["candidate_display_name"],
                    "name_status": "PENDING_FORMAL_NAMING",
                    **common,
                    "strongest_existing_role_alternative": {
                        "position_id": record["target_existing_role_id"],
                        "position_name": record["target_existing_role_name"],
                    },
                    "candidate_status": "HUMAN_APPROVED_NEW_POSITION_CANDIDATE",
                    "publication_status": "NOT_PUBLISHED",
                }
            )
        elif decision == "UPDATE_EXISTING_POSITION":
            structural_changes.append(
                {
                    "structural_change_id": f"STRUCTURAL_{record['stable_candidate_id']}",
                    "source_channel": "CLUSTER_BACKFLOW",
                    "target_position_id": record["target_existing_role_id"],
                    "target_position_name": record["target_existing_role_name"],
                    **common,
                    "change_action": "ADD_OR_STRENGTHEN_ABILITY_BUNDLE",
                    "structural_change_status": "HUMAN_CONFIRMED",
                }
            )
        elif decision == "DIRECTION_OR_VARIANT":
            direction_archive.append(
                {
                    "archive_id": f"DIRECTION_{record['stable_candidate_id']}",
                    "target_position_id": record["target_existing_role_id"],
                    "target_position_name": record["target_existing_role_name"],
                    **common,
                    "archive_status": "MERGED_AS_DIRECTION_OR_VARIANT",
                    "ability_update_created": False,
                }
            )
        elif decision == "DEFER":
            unknown_dimensions = [
                key
                for key, value in record["governance_dimensions"].items()
                if value == "UNKNOWN"
            ]
            deferred_pool.append(
                {
                    "observation_id": f"DEFERRED_{record['stable_candidate_id']}",
                    "nearest_existing_role_id": record["target_existing_role_id"],
                    "nearest_existing_role_name": record["target_existing_role_name"],
                    **common,
                    "observation_status": "DEFERRED",
                    "next_evidence_requirements": unknown_dimensions
                    or ["MORE_CROSS_COMPANY_BOUNDARY_EVIDENCE"],
                }
            )
        else:
            rejected_archive.append(
                {
                    "archive_id": f"REJECTED_{record['stable_candidate_id']}",
                    **common,
                    "archive_status": "REJECTED",
                }
            )

    temporal_by_role: dict[str, list[Mapping[str, Any]]] = defaultdict(list)
    for change in temporal_rows:
        temporal_by_role[str(change["standard_job_id"])].append(change)
    evidence_by_change: dict[str, list[str]] = defaultdict(list)
    for evidence in evidence_rows:
        evidence_by_change[str(evidence["change_id"])].append(
            str(evidence["evidence_id"])
        )

    structural_by_role: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for change in structural_changes:
        structural_by_role[change["target_position_id"]].append(change)

    bundles: list[dict[str, Any]] = []
    for role_id, role_structural in sorted(structural_by_role.items()):
        role_temporal = temporal_by_role.get(role_id, [])
        actionable = [
            row
            for row in role_temporal
            if row["competition_change_action"] != "无变更"
        ]
        temporal_refs = [
            evidence_id
            for row in actionable
            for evidence_id in evidence_by_change.get(row["change_id"], [])
        ]
        structural_refs = [
            ref
            for row in role_structural
            for ref in row["semantic_evidence"]
        ]
        skills = sorted(
            {
                *(
                    skill
                    for row in role_structural
                    for skill in row["candidate_skills"]
                ),
                *(row["item_name"] for row in actionable if row["item_type"] == "技能"),
            }
        )
        target_years = sorted(
            {int(row["target_year"]) for row in role_temporal if row.get("target_year")}
        )
        bundles.append(
            {
                "update_id": f"ABILITY_UPDATE_{role_id}_2025",
                "target_position_id": role_id,
                "target_position_name": role_structural[0]["target_position_name"],
                "target_year": target_years[-1] if target_years else 2025,
                "source_channels": ["ROLE_TEMPORAL_MONITOR", "CLUSTER_BACKFLOW"],
                "related_change_ids": [row["change_id"] for row in actionable],
                "related_candidate_ids": [
                    row["stable_candidate_id"] for row in role_structural
                ],
                "skills": skills,
                "temporal_metrics": {
                    "profile_item_count": len(role_temporal),
                    "actionable_change_count": len(actionable),
                    "stable_core_count": sum(
                        row["change_type"] == "持续核心" for row in role_temporal
                    ),
                    "changes": [
                        {
                            "change_id": row["change_id"],
                            "item_type": row["item_type"],
                            "item_name": row["item_name"],
                            "change_type": row["change_type"],
                            "baseline_frequency": row["baseline_frequency"],
                            "current_frequency": row["current_frequency"],
                            "confidence": row["confidence"],
                        }
                        for row in actionable
                    ],
                },
                "cluster_metrics": {
                    "structural_change_count": len(role_structural),
                    "governance_dimensions": [
                        row["governance_dimensions"] for row in role_structural
                    ],
                    "responsibility_patterns": sorted(
                        {
                            pattern
                            for row in role_structural
                            for pattern in row["responsibility_patterns"]
                        }
                    ),
                    "business_outputs": sorted(
                        {
                            output
                            for row in role_structural
                            for output in row["business_outputs"]
                        }
                    ),
                },
                "semantic_evidence": [
                    *structural_refs,
                    *(
                        {
                            "source": "ROLE_TEMPORAL_MONITOR",
                            "evidence_id": evidence_id,
                        }
                        for evidence_id in temporal_refs
                    ),
                ],
                "quality_flags": sorted(
                    {
                        flag
                        for row in role_structural
                        for flag in row["quality_flags"]
                    }
                ),
                "structural_review_status": "HUMAN_CONFIRMED",
                "review_status": "HUMAN_PENDING",
                "review_reason": (
                    "Structural candidate decisions are human-confirmed; the merged "
                    "AbilityUpdateBundle remains pending domain/evidence review."
                ),
                "formal_dictionary_write": False,
                "formal_graph_write": False,
            }
        )

    return {
        "new_position_candidate_assets": new_assets,
        "structural_ability_changes": structural_changes,
        "ability_update_bundles": bundles,
        "direction_variant_archive": direction_archive,
        "deferred_observation_pool": deferred_pool,
        "rejected_archive": rejected_archive,
    }


def validate_phase7(
    reviewed: Mapping[str, Any],
    artifacts: Mapping[str, Any],
    frozen_before: Mapping[str, Any],
    frozen_after: Mapping[str, Any],
) -> dict[str, Any]:
    routes = [
        *artifacts["new_position_candidate_assets"],
        *artifacts["structural_ability_changes"],
        *artifacts["direction_variant_archive"],
        *artifacts["deferred_observation_pool"],
        *artifacts["rejected_archive"],
    ]
    routed_ids = [row["stable_candidate_id"] for row in routes]
    expected_ids = [row["stable_candidate_id"] for row in reviewed["records"]]
    checks = {
        "reviewed_governance_artifact_valid": reviewed["artifact_status"]
        == "HUMAN_REVIEW_VALIDATED",
        "exactly_9_reviewed_candidates": len(expected_ids) == 9,
        "every_candidate_routed_once": sorted(routed_ids) == sorted(expected_ids)
        and len(routed_ids) == len(set(routed_ids)),
        "new_position_candidate_count_is_1": len(
            artifacts["new_position_candidate_assets"]
        )
        == 1,
        "aidd_is_the_only_new_position_candidate": [
            row["stable_candidate_id"]
            for row in artifacts["new_position_candidate_assets"]
        ]
        == ["CAND_2023_D7080B349414"],
        "structural_ability_change_count_is_3": len(
            artifacts["structural_ability_changes"]
        )
        == 3,
        "ability_update_bundle_count_is_2": len(
            artifacts["ability_update_bundles"]
        )
        == 2,
        "direction_variant_archive_count_is_3": len(
            artifacts["direction_variant_archive"]
        )
        == 3,
        "deferred_observation_count_is_2": len(
            artifacts["deferred_observation_pool"]
        )
        == 2,
        "no_rejected_candidate": not artifacts["rejected_archive"],
        "all_structural_changes_human_confirmed": all(
            row["structural_change_status"] == "HUMAN_CONFIRMED"
            for row in artifacts["structural_ability_changes"]
        ),
        "all_ability_bundles_pending_human_review": all(
            row["review_status"] == "HUMAN_PENDING"
            for row in artifacts["ability_update_bundles"]
        ),
        "no_formal_dictionary_or_graph_write": all(
            not row["formal_dictionary_write"] and not row["formal_graph_write"]
            for row in [
                *routes,
                *artifacts["ability_update_bundles"],
            ]
        ),
        "frozen_hashes_preserved": frozen_before == frozen_after,
    }
    return {
        "schema_version": "phase7_validation_report_v1",
        "status": "PASS" if all(checks.values()) else "FAIL",
        "checks": checks,
        "route_counts": {
            "new_position_candidate_assets": len(
                artifacts["new_position_candidate_assets"]
            ),
            "structural_ability_changes": len(
                artifacts["structural_ability_changes"]
            ),
            "ability_update_bundles": len(artifacts["ability_update_bundles"]),
            "direction_variant_archive": len(
                artifacts["direction_variant_archive"]
            ),
            "deferred_observation_pool": len(
                artifacts["deferred_observation_pool"]
            ),
            "rejected_archive": len(artifacts["rejected_archive"]),
        },
        "frozen_assets_before": frozen_before,
        "frozen_assets_after": frozen_after,
        "formal_position_dictionary_write": False,
        "formal_skill_dictionary_write": False,
        "formal_graph_write": False,
        "external_api_calls": 0,
        "llm_calls": 0,
        "cost_cny": 0.0,
    }
