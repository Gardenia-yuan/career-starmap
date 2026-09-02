from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

import pytest


pytestmark = pytest.mark.delivery_artifact


ROOT = Path(__file__).resolve().parents[1]
P8 = ROOT / "outputs/p8_competition_evidence_v1"
AIDD = "CAND_2023_D7080B349414"


def load_json(name: str):
    return json.loads((P8 / name).read_text(encoding="utf-8"))


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def test_all_six_experiments_are_formally_closed():
    summary = load_json("experiment_summary.json")
    assert summary["status"] == "EXPERIMENTS_A_TO_F_CLOSED"
    assert len(summary["experiments"]) == 6
    assert all(row["status"] == "CLOSED" for row in summary["experiments"])


def test_candidate_index_uses_stable_candidate_id_as_primary_key():
    rows = load_json("experiment_candidate_index.json")
    ids = [row["stable_candidate_id"] for row in rows]
    assert len(rows) == 219
    assert len(ids) == len(set(ids))
    assert all(value.startswith("CAND_2023_") for value in ids)
    assert AIDD in ids


def test_current_p8_aidd_assets_use_stable_id_and_keep_legacy_only_as_lineage():
    mapping = load_json("candidate_stable_id_map.json")
    case = load_json("p8_case_data_aidd.json")
    assert mapping["primary_key"] == "stable_candidate_id"
    assert mapping["aidd"]["stable_candidate_id"] == AIDD
    assert mapping["aidd"]["legacy_ids_are_lineage_only"] is True
    assert case["stable_candidate_id"] == AIDD
    assert case["legacy_candidate_id_usage"] == "LINEAGE_ONLY"
    assert case["publication_status"] == "NOT_PUBLISHED"


def test_aidd_strict_replay_excludes_future_years():
    replay = load_json("experiment_E_aidd_replay.json")
    assert replay["baseline_year"] == 2022
    assert replay["target_year"] == 2023
    future = replay["future_year_use"]
    assert future["candidate_generation"] is False
    assert future["ranking"] is False
    assert future["idf"] is False
    assert future["existing_role_decision"] is False
    assert future["future_validation_postponed"] is True
    assert replay["company_whitelist"] is False
    assert replay["skill_whitelist"] is False
    assert replay["aidd_specific_threshold"] is False


def test_ability_bundle_review_is_disclosed_without_fabricated_human_approval():
    status = load_json("p7_ability_bundle_review_status.json")
    assert status["p7_closure_status"] == "P7_CLOSED"
    assert status["bundle_review_disclosure"] == "HUMAN_PENDING"
    assert len(status["records"]) == 2
    assert all(row["review_outcome"] == "HUMAN_PENDING" for row in status["records"])
    assert all(row["reviewer_id"] is None and row["reviewed_at"] is None for row in status["records"])
    assert all(row["formal_dictionary_write"] is False for row in status["records"])


def test_section_46_traceability_is_complete_without_partial_or_missing_rows():
    with (P8 / "v3_test_traceability_matrix.csv").open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == 21
    assert {row["coverage_status"] for row in rows} <= {"DIRECT", "EQUIVALENT"}
    assert len({row["spec_test_name"] for row in rows}) == 21


def test_experiment_a_is_an_actual_raw_vs_duplicate_aware_run():
    result = load_json("experiment_A_duplicate.json")
    assert result["raw"]["target_statistical_unit_count"] == result["raw"]["target_raw_jd_count"]
    assert result["duplicate_aware"]["target_statistical_unit_count"] < result["duplicate_aware"]["target_raw_jd_count"]
    assert result["duplicate_aware"]["duplicates_removed_from_statistics"] > 0
    assert result["aidd"]["stable_candidate_id"] == AIDD


def test_agent_value_counts_are_derived_from_nine_reviewed_candidates():
    result = load_json("experiment_F_agent_value.json")
    assert result["sample_size"] == 9
    assert result["naive_new_position_count"] == 9
    assert result["final_new_position_count"] == 1
    assert result["update_existing_position_count"] == 3
    assert result["direction_or_variant_count"] == 3
    assert result["defer_count"] == 2
    assert result["reject_count"] == 0
    assert result["human_confirm_count"] == 9


def test_p8_manifest_reproduces_frozen_hashes_and_zero_cost_boundary():
    manifest = load_json("p8_manifest.json")
    assert manifest["overall_status"] == "P8_INPUT_READY"
    assert manifest["frozen_hash_changes"] == {}
    assert manifest["frozen_hashes_before"] == manifest["frozen_hashes_after"]
    for path, expected in manifest["frozen_hashes_after"].items():
        assert sha256(Path(path)) == expected
    assert manifest["formal_position_dictionary_write"] is False
    assert manifest["formal_skill_dictionary_write"] is False
    assert manifest["formal_graph_write"] is False
    assert manifest["external_api_calls"] == manifest["external_llm_calls"] == 0
    assert manifest["input_tokens"] == manifest["output_tokens"] == 0
    assert manifest["cost_cny"] == 0
    assert manifest["restricted_evaluation_content_read"] is False


def test_p8_manifest_output_hashes_are_reproducible():
    manifest = load_json("p8_manifest.json")
    assert "p8_pre_visualization_validation.md" in manifest["output_hashes"]
    for filename, expected in manifest["output_hashes"].items():
        assert sha256(P8 / filename) == expected


def test_chart_governance_distribution_matches_frozen_human_review():
    chart = load_json("p8_chart_data.json")["figure_6_governance_distribution"]
    assert chart == {"NEW": 1, "UPDATE": 3, "DIRECTION": 3, "DEFER": 2, "REJECT": 0}
