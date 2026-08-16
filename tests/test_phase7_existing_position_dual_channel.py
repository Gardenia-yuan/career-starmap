from __future__ import annotations

from pathlib import Path

import pytest

from src.agent_governance.phase7_existing_position_dual_channel import (
    build_phase7_artifacts,
    build_reviewed_governance_artifact,
    validate_phase7,
)


def _record(candidate_id: str, decision: str, role_id: str = "", role_name: str = "") -> dict:
    return {
        "stable_candidate_id": candidate_id,
        "candidate_display_name": "Python+模型能力簇（待审核命名）",
        "system_governance_recommendation": decision,
        "human_review_action": "CONFIRM",
        "final_governance_decision": decision,
        "candidate_lifecycle_status": "APPROVED",
        "target_existing_role_id": role_id,
        "target_existing_role_name": role_name,
        "human_review_note": "fixture",
        "human_confidence": "HIGH",
        "reviewer_id": "reviewer",
        "reviewed_at": "2026-08-16T10:00:00+08:00",
        "discovery_rank": 1,
        "discovery_score": 0.8,
        "independent_support": 2,
        "representative_jd_count": 2,
        "representative_company_count": 2,
        "quality_flags": ["SOURCE_CONCENTRATED"],
        "governance_dimensions": {
            "existing_role_coverage": "MEDIUM",
            "duty_closure_difference": "HIGH",
            "output_difference": "MEDIUM",
            "cross_company_boundary_repeat": "HIGH",
        },
        "candidate_skills": ["Python", "模型"],
        "responsibility_patterns": ["开发模型"],
        "business_outputs": ["模型服务"],
        "scenarios": ["研发"],
        "evidence_ids": [f"EV_{candidate_id}"],
    }


@pytest.fixture
def reviewed() -> dict:
    records = [
        _record("CAND_2023_D7080B349414", "PROPOSE_NEW_POSITION", "POS_ALT", "算法工程师"),
        _record("CAND_UPDATE_ALG", "UPDATE_EXISTING_POSITION", "POS_ALG", "算法工程师"),
        _record("CAND_UPDATE_OPS_A", "UPDATE_EXISTING_POSITION", "POS_OPS", "运维工程师"),
        _record("CAND_UPDATE_OPS_B", "UPDATE_EXISTING_POSITION", "POS_OPS", "运维工程师"),
        *[_record(f"CAND_DIRECTION_{index}", "DIRECTION_OR_VARIANT", "POS_ALG", "算法工程师") for index in range(3)],
        *[_record(f"CAND_DEFER_{index}", "DEFER", "POS_ALG", "算法工程师") for index in range(2)],
    ]
    return {"artifact_status": "HUMAN_REVIEW_VALIDATED", "records": records}


@pytest.fixture
def temporal_changes() -> list[dict]:
    return [
        {
            "change_id": "CHANGE_ALG",
            "standard_job_id": "POS_ALG",
            "target_year": 2025,
            "item_type": "技能",
            "item_name": "大模型",
            "change_type": "增强",
            "competition_change_action": "更新",
            "baseline_frequency": 0.1,
            "current_frequency": 0.4,
            "confidence": "HIGH",
        },
        {
            "change_id": "CHANGE_OPS_STABLE",
            "standard_job_id": "POS_OPS",
            "target_year": 2025,
            "item_type": "技能",
            "item_name": "Docker",
            "change_type": "持续核心",
            "competition_change_action": "无变更",
            "baseline_frequency": 0.6,
            "current_frequency": 0.6,
            "confidence": "HIGH",
        },
    ]


def test_reviewed_artifact_requires_validated_human_boundary() -> None:
    with pytest.raises(ValueError, match="HUMAN_REVIEW_VALIDATION_NOT_PASSED"):
        build_reviewed_governance_artifact(
            {"status": "FAIL", "phase7_enabled": False},
            {"queue_rows": []},
            Path("review.xlsx"),
        )


def test_reviewed_artifact_retains_stable_ids_and_disables_formal_writes() -> None:
    queue = {
        "queue_rows": [
            {
                "stable_candidate_id": "CAND_A",
                "candidate_display_name": "Python+模型能力簇（待审核命名）",
                "discovery_rank": 1,
                "discovery_score": 0.8,
                "independent_support": 2,
                "representative_jd_count": 2,
                "representative_company_count": 2,
                "quality_flags": "SOURCE_CONCENTRATED",
                "existing_role_coverage": "HIGH",
                "duty_closure_difference": "MEDIUM",
                "output_difference": "MEDIUM",
                "cross_company_boundary_repeat": "HIGH",
                "key_responsibility_patterns": "开发模型",
                "key_business_outputs": "模型服务",
                "key_scenarios": "研发",
                "key_evidence_ids": "E1",
            }
        ]
    }
    report = {
        "status": "PASS",
        "phase7_enabled": True,
        "workbook_sha256": "a" * 64,
        "review_rows": [
            {
                "stable_candidate_id": "CAND_A",
                "resolved_human_decision": "UPDATE_EXISTING_POSITION",
                "system_governance_recommendation": "UPDATE_EXISTING_POSITION",
                "human_review_action": "CONFIRM",
                "human_target_existing_role_id": "POS_ALG",
                "human_target_existing_role_name": "算法工程师",
                "human_review_note": "confirmed",
                "human_confidence": "HIGH",
                "reviewer_id": "reviewer",
                "reviewed_at": "2026-08-16T10:00:00+08:00",
            }
        ],
    }
    artifact = build_reviewed_governance_artifact(report, queue, Path("review.xlsx"))
    assert artifact["records"][0]["stable_candidate_id"] == "CAND_A"
    assert artifact["formal_position_dictionary_write_allowed"] is False
    assert artifact["formal_skill_dictionary_write_allowed"] is False
    assert artifact["formal_graph_write_allowed"] is False


def test_new_position_asset_remains_unpublished(reviewed: dict) -> None:
    artifacts = build_phase7_artifacts(reviewed, [], [])
    asset = artifacts["new_position_candidate_assets"][0]
    assert asset["stable_candidate_id"] == "CAND_2023_D7080B349414"
    assert asset["candidate_status"] == "HUMAN_APPROVED_NEW_POSITION_CANDIDATE"
    assert asset["publication_status"] == "NOT_PUBLISHED"
    assert asset["formal_dictionary_write"] is False
    assert asset["formal_graph_write"] is False


def test_ability_update_bundles_merge_both_channels(
    reviewed: dict, temporal_changes: list[dict]
) -> None:
    artifacts = build_phase7_artifacts(
        reviewed,
        temporal_changes,
        [{"change_id": "CHANGE_ALG", "evidence_id": "TEMP_EV_1"}],
    )
    bundles = artifacts["ability_update_bundles"]
    assert {row["target_position_name"] for row in bundles} == {"算法工程师", "运维工程师"}
    assert all(row["source_channels"] == ["ROLE_TEMPORAL_MONITOR", "CLUSTER_BACKFLOW"] for row in bundles)
    assert all(row["review_status"] == "HUMAN_PENDING" for row in bundles)
    assert all(row["structural_review_status"] == "HUMAN_CONFIRMED" for row in bundles)


def test_temporal_change_stays_separate_from_cluster_backflow(
    reviewed: dict, temporal_changes: list[dict]
) -> None:
    artifacts = build_phase7_artifacts(
        reviewed,
        temporal_changes,
        [{"change_id": "CHANGE_ALG", "evidence_id": "TEMP_EV_1"}],
    )
    algorithm = next(
        row for row in artifacts["ability_update_bundles"] if row["target_position_id"] == "POS_ALG"
    )
    assert algorithm["related_candidate_ids"] == ["CAND_UPDATE_ALG"]
    assert algorithm["related_change_ids"] == ["CHANGE_ALG"]
    assert algorithm["temporal_metrics"]["changes"][0]["item_name"] == "大模型"
    assert {ref["source"] for ref in algorithm["semantic_evidence"]} == {
        "CANDIDATE_SEMANTIC_EVIDENCE",
        "ROLE_TEMPORAL_MONITOR",
    }


def test_stable_temporal_context_does_not_fabricate_change(
    reviewed: dict, temporal_changes: list[dict]
) -> None:
    artifacts = build_phase7_artifacts(reviewed, temporal_changes, [])
    operations = next(
        row for row in artifacts["ability_update_bundles"] if row["target_position_id"] == "POS_OPS"
    )
    assert operations["related_change_ids"] == []
    assert operations["temporal_metrics"]["actionable_change_count"] == 0
    assert operations["temporal_metrics"]["stable_core_count"] == 1
    assert set(operations["related_candidate_ids"]) == {"CAND_UPDATE_OPS_A", "CAND_UPDATE_OPS_B"}


def test_phase7_validation_enforces_routes_and_no_formal_writes(
    reviewed: dict, temporal_changes: list[dict]
) -> None:
    artifacts = build_phase7_artifacts(reviewed, temporal_changes, [])
    frozen = {"phase6": {"sha256": "a" * 64}}
    report = validate_phase7(reviewed, artifacts, frozen, dict(frozen))
    assert report["status"] == "PASS"
    assert all(report["checks"].values())
    assert report["formal_position_dictionary_write"] is False
    assert report["formal_skill_dictionary_write"] is False
    assert report["formal_graph_write"] is False
    assert report["external_api_calls"] == report["llm_calls"] == 0
