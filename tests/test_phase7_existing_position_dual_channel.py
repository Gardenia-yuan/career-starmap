from __future__ import annotations

import hashlib
import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
REVIEWED_DIR = ROOT / "outputs/phase6_3_reviewed_governance_v1"
PHASE7_DIR = ROOT / "outputs/phase7_existing_position_dual_channel_v1"
TEMPORAL_DIR = ROOT / "outputs/historical_pre_p8/full_run_zero_llm_20220807/job_ability_evolution_2025_complete"


def load_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def file_hash(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_reviewed_governance_artifact_contains_nine_human_validated_records():
    reviewed = load_json(REVIEWED_DIR / "reviewed_governance_artifact.json")
    assert reviewed["artifact_status"] == "HUMAN_REVIEW_VALIDATED"
    assert reviewed["candidate_count"] == 9
    assert len(reviewed["records"]) == 9
    assert all(row["human_review_action"] == "CONFIRM" for row in reviewed["records"])
    assert all(row["human_confidence"] == "HIGH" for row in reviewed["records"])
    assert all(row["reviewer_id"] == "USER_MANUAL_SECOND_REVIEW" for row in reviewed["records"])


def test_reviewed_decision_and_lifecycle_distributions_are_frozen():
    reviewed = load_json(REVIEWED_DIR / "reviewed_governance_artifact.json")
    assert reviewed["decision_distribution"] == {
        "PROPOSE_NEW_POSITION": 1,
        "DIRECTION_OR_VARIANT": 3,
        "UPDATE_EXISTING_POSITION": 3,
        "DEFER": 2,
    }
    assert reviewed["lifecycle_distribution"] == {
        "APPROVED": 4,
        "MERGED": 3,
        "DEFERRED": 2,
    }


def test_aidd_is_the_only_new_position_candidate_asset():
    assets = load_json(PHASE7_DIR / "new_position_candidate_assets.json")
    assert len(assets) == 1
    asset = assets[0]
    assert asset["stable_candidate_id"] == "CAND_2023_D7080B349414"
    assert asset["asset_type"] == "NEW_POSITION_CANDIDATE"
    assert asset["candidate_status"] == "HUMAN_APPROVED_NEW_POSITION_CANDIDATE"
    assert asset["publication_status"] == "NOT_PUBLISHED"
    assert asset["name_status"] == "PENDING_FORMAL_NAMING"
    assert asset["strongest_existing_role_alternative"] == {
        "position_id": "POS_002512EA11",
        "position_name": "算法工程师",
    }


def test_aidd_asset_preserves_duty_output_scenario_and_quality_evidence():
    asset = load_json(PHASE7_DIR / "new_position_candidate_assets.json")[0]
    assert len(asset["responsibility_patterns"]) == 4
    assert len(asset["business_outputs"]) == 5
    assert len(asset["scenarios"]) == 3
    assert len(asset["semantic_evidence"]) == 11
    assert "SOURCE_CONCENTRATED" in asset["quality_flags"]
    assert asset["governance_dimensions"] == {
        "existing_role_coverage": "MEDIUM",
        "duty_closure_difference": "HIGH",
        "output_difference": "MEDIUM",
        "cross_company_boundary_repeat": "HIGH",
    }


def test_three_structural_changes_route_to_two_existing_positions():
    changes = load_json(PHASE7_DIR / "structural_ability_changes.json")
    assert len(changes) == 3
    assert {row["stable_candidate_id"] for row in changes} == {
        "CAND_2023_2476302E071A",
        "CAND_2023_0C97BC960D5F",
        "CAND_2023_533E2486D888",
    }
    by_role = {}
    for row in changes:
        by_role.setdefault(row["target_position_name"], []).append(row)
        assert row["source_channel"] == "CLUSTER_BACKFLOW"
        assert row["structural_change_status"] == "HUMAN_CONFIRMED"
    assert len(by_role["算法工程师"]) == 1
    assert len(by_role["运维工程师"]) == 2


def test_ability_update_bundles_merge_both_required_channels():
    bundles = load_json(PHASE7_DIR / "ability_update_bundles.json")
    assert len(bundles) == 2
    assert {row["target_position_name"] for row in bundles} == {"算法工程师", "运维工程师"}
    assert all(
        row["source_channels"] == ["ROLE_TEMPORAL_MONITOR", "CLUSTER_BACKFLOW"]
        for row in bundles
    )
    assert all(row["review_status"] == "HUMAN_PENDING" for row in bundles)
    assert all(row["structural_review_status"] == "HUMAN_CONFIRMED" for row in bundles)


def test_algorithm_bundle_keeps_temporal_change_separate_from_cluster_backflow():
    bundles = load_json(PHASE7_DIR / "ability_update_bundles.json")
    algorithm = next(row for row in bundles if row["target_position_name"] == "算法工程师")
    assert algorithm["related_candidate_ids"] == ["CAND_2023_2476302E071A"]
    assert len(algorithm["related_change_ids"]) == 1
    assert algorithm["temporal_metrics"]["actionable_change_count"] == 1
    assert algorithm["temporal_metrics"]["changes"][0]["item_name"] == "大模型"
    assert {"Stable Diffusion", "Midjourney", "AI绘画"} <= set(algorithm["skills"])


def test_operations_bundle_preserves_stable_temporal_context_without_fabricating_change():
    bundles = load_json(PHASE7_DIR / "ability_update_bundles.json")
    operations = next(row for row in bundles if row["target_position_name"] == "运维工程师")
    assert operations["related_change_ids"] == []
    assert operations["temporal_metrics"]["actionable_change_count"] == 0
    assert operations["temporal_metrics"]["stable_core_count"] == 2
    assert set(operations["related_candidate_ids"]) == {
        "CAND_2023_0C97BC960D5F",
        "CAND_2023_533E2486D888",
    }
    assert {"Docker", "容器技术", "Go", "DevOps", "CI/CD", "Jenkins"} <= set(
        operations["skills"]
    )


def test_direction_and_deferred_routes_have_expected_counts_and_statuses():
    directions = load_json(PHASE7_DIR / "direction_variant_archive.json")
    deferred = load_json(PHASE7_DIR / "deferred_observation_pool.json")
    assert len(directions) == 3
    assert all(row["archive_status"] == "MERGED_AS_DIRECTION_OR_VARIANT" for row in directions)
    assert all(row["ability_update_created"] is False for row in directions)
    assert len(deferred) == 2
    assert all(row["observation_status"] == "DEFERRED" for row in deferred)
    assert all(row["next_evidence_requirements"] for row in deferred)


def test_all_phase7_evidence_references_are_resolvable():
    candidate_evidence = {
        row["evidence_id"]
        for row in load_json(
            ROOT / "outputs/phase6_2_human_review_queue_v1/phase6_2_evidence_index.json"
        )
    }
    temporal_evidence = {
        row["evidence_id"] for row in load_json(TEMPORAL_DIR / "JD证据表.json")
    }
    for filename in (
        "new_position_candidate_assets.json",
        "structural_ability_changes.json",
        "direction_variant_archive.json",
        "deferred_observation_pool.json",
        "ability_update_bundles.json",
    ):
        for row in load_json(PHASE7_DIR / filename):
            for ref in row["semantic_evidence"]:
                expected = candidate_evidence if ref["source"] == "CANDIDATE_SEMANTIC_EVIDENCE" else temporal_evidence
                assert ref["evidence_id"] in expected


def test_phase7_validation_passes_and_frozen_assets_are_unchanged():
    report = load_json(PHASE7_DIR / "phase7_validation_report.json")
    assert report["status"] == "PASS"
    assert all(report["checks"].values())
    assert report["frozen_assets_before"] == report["frozen_assets_after"]


def test_phase7_manifest_hashes_are_reproducible():
    manifest = load_json(PHASE7_DIR / "phase7_manifest.json")
    assert manifest["status"] == "PASS"
    for filename, expected in manifest["output_hashes"].items():
        assert file_hash(PHASE7_DIR / filename) == expected


def test_no_formal_dictionary_graph_model_or_api_write():
    reviewed = load_json(REVIEWED_DIR / "reviewed_governance_artifact.json")
    report = load_json(PHASE7_DIR / "phase7_validation_report.json")
    assert reviewed["formal_position_dictionary_write_allowed"] is False
    assert reviewed["formal_skill_dictionary_write_allowed"] is False
    assert reviewed["formal_graph_write_allowed"] is False
    assert report["formal_position_dictionary_write"] is False
    assert report["formal_skill_dictionary_write"] is False
    assert report["formal_graph_write"] is False
    assert report["external_api_calls"] == report["llm_calls"] == 0
    assert report["cost_cny"] == 0
