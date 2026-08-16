from __future__ import annotations

import csv
import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

import pytest

from src.agent_governance.phase6_2_human_review import (
    ACTION_OPTIONS,
    CONFIDENCE_OPTIONS,
    DECISION_OPTIONS,
    HUMAN_FIELDS,
    build_review_package_data,
    freeze_assets,
    write_csv_queue,
)
from src.agent_governance.schemas import (
    GovernanceDecision,
    HumanCorrection,
    ReviewAction,
)


STABLE_ID = "CAND_2023_ABCDEF123456"


def _write_json(path: Path, value: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def _review_fixture(root: Path) -> None:
    summary = {
        "stable_candidate_id": STABLE_ID,
        "sample_group": "main_case",
        "frozen_candidate_rank": 1,
        "discovery_score": 0.81,
        "selected_jd_count": 2,
        "independent_company_count": 2,
        "quality_flags": ["SOURCE_CONCENTRATED"],
    }
    bundle = {
        "stable_candidate_id": STABLE_ID,
        "tentative_name": "Python+模型能力簇（待审核命名）",
        "discovery_snapshot": {
            "frozen_candidate_rank": 1,
            "discovery_score": 0.81,
            "independent_support": 2,
        },
        "candidate_skills": [{"skill_name": "Python"}],
        "selected_supporting_jds": [
            {
                "jd_id": "JD1",
                "company": "企业甲",
                "raw_job_title": "算法工程师",
                "duplicate_cluster_id": "D1",
            }
        ],
        "cross_jd_patterns": {
            "repeated_responsibilities": [
                {"pattern_name": "开发模型", "evidence_ids": ["E1"], "independent_jd_count": 2}
            ],
            "repeated_outputs": [],
            "repeated_scenarios": [],
        },
        "evidence": [
            {
                "evidence_id": "E1",
                "jd_id": "JD1",
                "company": "企业甲",
                "raw_job_title": "算法工程师",
                "evidence_type": "RESPONSIBILITY",
                "evidence_text": "负责开发模型",
                "source_name": "source-a",
            }
        ],
    }
    v1 = {
        "existing_position_falsifier": {
            "strongest_existing_role_alternative": {
                "standard_job_id": "POS1",
                "standard_job_name": "算法工程师",
            }
        },
        "evidence_audit": {"supported_count": 1, "partial_count": 0, "unsupported_count": 0},
        "novelty_advocate": {"strongest_argument": "支持"},
    }
    v2 = {
        "stable_candidate_id": STABLE_ID,
        "input_dimensions": {
            "existing_role_coverage": "MEDIUM",
            "duty_closure_difference": "HIGH",
            "output_difference": "MEDIUM",
            "cross_company_boundary_repeat": "HIGH",
        },
        "decision": "PROPOSE_NEW_POSITION",
        "selected_rule": "PROPOSE_NEW_POSITION",
        "precedence_reason": "generic rule",
        "rule_evaluations": [],
    }
    _write_json(root / "outputs/phase5_candidate_semantic_enrichment_v1/candidate_phase5_summary.json", [summary])
    _write_json(root / f"outputs/phase5_candidate_semantic_enrichment_v1/candidates/{STABLE_ID}.json", bundle)
    _write_json(root / f"outputs/phase6_candidate_agent_governance_v1/candidates/{STABLE_ID}.json", v1)
    _write_json(root / "outputs/phase6_1_governance_rule_recalibration_v2/candidate_shadow_results.json", [v2])
    _write_json(
        root / "outputs/phase5_5_existing_role_semantic_baseline_v1/AIDD_semantic_boundary_profile_v1.json",
        {"responsibility_closures": [], "business_outputs": [], "sampling": {"selected_company_count": 2}},
    )
    _write_json(
        root / "outputs/phase5_5_existing_role_semantic_baseline_v1/aidd_vs_algorithm_engineer_semantic_comparison.json",
        {"coverage": {"responsibility_closure_coverage": 0.2, "business_output_coverage": 0.1, "skill_coverage": 0.5}},
    )
    _write_json(
        root / "outputs/phase5_5_existing_role_semantic_baseline_v1/algorithm_engineer_historical_jd_statistics.json",
        {"independent_jd_count": 2},
    )


@pytest.fixture
def review_data(tmp_path: Path) -> dict:
    _review_fixture(tmp_path)
    return build_review_package_data(tmp_path)


def test_review_queue_uses_stable_candidate_id(review_data: dict) -> None:
    ids = [row["stable_candidate_id"] for row in review_data["queue_rows"]]
    assert ids == [STABLE_ID]
    assert re.fullmatch(r"CAND_2023_[0-9A-F]{12}", ids[0])


def test_human_fields_are_initially_empty(review_data: dict) -> None:
    assert all(review_data["queue_rows"][0][field] == "" for field in HUMAN_FIELDS)
    assert all(value == "" for value in review_data["main_case"]["human_fields"].values())


def test_review_options_are_bounded(review_data: dict) -> None:
    assert review_data["validation_options"] == {
        "human_review_action": list(ACTION_OPTIONS),
        "human_final_decision": list(DECISION_OPTIONS),
        "human_confidence": list(CONFIDENCE_OPTIONS),
    }


def test_key_evidence_ids_are_resolvable(review_data: dict) -> None:
    indexed = {row["evidence_id"] for row in review_data["evidence_rows"]}
    referenced = set(review_data["queue_rows"][0]["key_evidence_ids"].split("|"))
    assert referenced == {"E1"}
    assert referenced <= indexed


def test_queue_csv_preserves_stable_id_and_blank_human_fields(
    tmp_path: Path, review_data: dict
) -> None:
    path = tmp_path / "review.csv"
    write_csv_queue(path, review_data["queue_rows"])
    with path.open(encoding="utf-8-sig", newline="") as handle:
        row = next(csv.DictReader(handle))
    assert row["stable_candidate_id"] == STABLE_ID
    assert all(row[field] == "" for field in HUMAN_FIELDS)


def test_freeze_assets_detects_no_mutation(tmp_path: Path) -> None:
    frozen = tmp_path / "frozen.json"
    frozen.write_text('{"candidate":"CAND_A"}', encoding="utf-8")
    before = freeze_assets(tmp_path, {"candidate": "frozen.json"})
    after = freeze_assets(tmp_path, {"candidate": "frozen.json"})
    assert before == after
    assert before["candidate"]["sha256"] == hashlib.sha256(frozen.read_bytes()).hexdigest()


def test_review_edit_to_existing_position_requires_target() -> None:
    with pytest.raises(ValueError, match="目标岗位"):
        HumanCorrection(
            correction_id="CORR1",
            review_id="REV1",
            action=ReviewAction.EDIT,
            corrected_decision=GovernanceDecision.EXISTING_POSITION,
            rationale="应并入已有岗位",
            reviewer_id="reviewer",
            reviewed_at=datetime.now(timezone.utc),
        )


def test_approve_cannot_smuggle_field_edits() -> None:
    with pytest.raises(ValueError, match="APPROVE不得夹带修正内容"):
        HumanCorrection(
            correction_id="CORR1",
            review_id="REV1",
            action=ReviewAction.APPROVE,
            field_edits={"candidate_name": "changed"},
            rationale="approve",
            reviewer_id="reviewer",
            reviewed_at=datetime.now(timezone.utc),
        )
