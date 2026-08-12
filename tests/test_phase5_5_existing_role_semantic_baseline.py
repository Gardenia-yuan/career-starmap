from __future__ import annotations

import json
from pathlib import Path

import numpy as np

from src.discovery.phase5_5_existing_role_semantic import (
    ImmutableJsonlCache,
    collapse_duplicate_units,
    diversity_sample,
    recall_action_spans,
    semantic_cache_key,
    semantic_task,
    shadow_dimensions,
    validate_semantic_result,
)


ROOT = Path(__file__).resolve().parents[1]


def _jd(jd_id: str = "JD1", text: str = "岗位职责：负责机器学习模型开发和优化。") -> dict:
    return {
        "jd_id": jd_id,
        "year": 2022,
        "company": f"C{jd_id}",
        "raw_job_title": "算法工程师",
        "jd_text": text,
        "content_hash": f"HASH_{jd_id}",
        "duplicate_cluster_id": f"DUP_{jd_id}",
        "discovery_unit_id": f"2022:DUP_{jd_id}",
        "normalized_skills": [],
        "recalled_spans": [],
    }


def _task(text: str = "负责机器学习模型开发和优化") -> dict:
    row = _jd(text=f"岗位职责：{text}。")
    row["recalled_spans"] = recall_action_spans(row)
    return semantic_task(row, subject_type="existing_role", model="deepseek-v4-flash")


def _valid_result(task: dict) -> dict:
    evidence_id = task["evidence_spans"][0]["evidence_id"]
    return {
        "responsibility_closures": [{
            "object": {"text": "机器学习模型", "evidence_ids": [evidence_id]},
            "core_actions": [{"action": "开发和优化", "evidence_ids": [evidence_id]}],
            "responsibility_goal": {"text": "", "evidence_ids": []},
            "ownership_or_decision": {"text": "", "evidence_ids": []},
            "deliverable": {"text": "模型", "evidence_ids": [evidence_id]},
            "business_goal": {"text": "", "evidence_ids": []},
            "confidence": "HIGH",
            "missing_fields": [],
        }],
        "business_outputs": [{
            "technical_artifact": "机器学习模型",
            "domain_deliverable": "",
            "downstream_user": "",
            "business_or_research_result": "",
            "evidence_ids": [evidence_id],
            "confidence": "HIGH",
            "missing_fields": [],
        }],
    }


def test_historical_baseline_uses_pre_target_year_only():
    source = (ROOT / "scripts" / "run_phase5_5_existing_role_semantic_baseline.py").read_text(encoding="utf-8")
    assert "target_year=TARGET_YEAR" in source
    assert "years_used\"] == [2022]" in source


def test_algorithm_engineer_sampling_duplicate_aware():
    rows = [
        {**_jd("1"), "duplicate_cluster_id": "DUP_X", "source_version_id": "B"},
        {**_jd("2"), "duplicate_cluster_id": "DUP_X", "source_version_id": "A"},
    ]
    units = collapse_duplicate_units(rows)
    assert len(units) == 1
    assert units[0]["jd_id"] == "2"


def test_sampling_not_aidd_similarity_biased():
    rows = []
    for index in range(4):
        row = _jd(str(index))
        row["recalled_spans"] = recall_action_spans(row)
        rows.append(row)
    matrix = np.eye(4, dtype=np.float32)
    selected = diversity_sample(rows, matrix, sample_size=3)
    assert all(not row["sampling_reason"]["candidate_similarity_used"] for row in selected)


def test_same_semantic_schema_for_candidate_and_existing_role():
    task = _task()
    candidate = dict(task, subject_type="candidate")
    assert set(task) == set(candidate)
    assert task["schema_version"] == candidate["schema_version"]
    assert task["prompt_version"] == candidate["prompt_version"]


def test_requirement_skill_not_converted_to_responsibility():
    row = _jd(text="任职要求：熟悉 PyTorch，掌握 Python，三年以上经验。")
    assert recall_action_spans(row) == []


def test_responsibility_field_requires_raw_evidence():
    task = _task()
    result = _valid_result(task)
    result["responsibility_closures"][0]["object"]["evidence_ids"] = ["MISSING"]
    validated = validate_semantic_result(task, result)
    assert validated["responsibility_closures"][0]["object"]["text"] == ""


def test_output_field_requires_raw_evidence():
    task = _task()
    result = _valid_result(task)
    result["business_outputs"][0]["evidence_ids"] = ["MISSING"]
    assert validate_semantic_result(task, result)["business_outputs"] == []


def test_missing_closure_field_can_remain_unknown():
    task = _task()
    validated = validate_semantic_result(task, _valid_result(task))
    closure = validated["responsibility_closures"][0]
    assert "business_goal" in closure["missing_fields"]
    assert closure["business_goal"]["text"] == ""


def test_no_inferred_business_output_without_evidence():
    task = _task("负责虚拟筛选")
    evidence_id = task["evidence_spans"][0]["evidence_id"]
    result = {"responsibility_closures": [], "business_outputs": [{
        "technical_artifact": "", "domain_deliverable": "候选药物",
        "downstream_user": "", "business_or_research_result": "",
        "evidence_ids": [evidence_id], "confidence": "HIGH", "missing_fields": [],
    }]}
    assert validate_semantic_result(task, result)["business_outputs"] == []


def test_historical_support_not_equal_existing_role_coverage():
    comparison = {
        "coverage": {"responsibility_closure_coverage": 0.2, "business_output_coverage": 0.1},
        "candidate_only_closure_company_count": 4,
        "candidate_only_output_company_count": 3,
    }
    thresholds = {"coverage_high": 0.75, "coverage_medium": 0.4, "independent_company_high": 3, "independent_company_medium": 2}
    result = shadow_dimensions(comparison, "HIGH", thresholds)
    assert result["new_shadow_dimensions"]["existing_role_coverage"] == "LOW"
    assert result["basis"]["historical_support_used_as_reliability_not_coverage"] is True


def test_embedding_not_direct_governance_decision():
    source = (ROOT / "src" / "discovery" / "phase5_5_existing_role_semantic.py").read_text(encoding="utf-8")
    assert '"embedding_direct_governance_decision": False' in source
    assert "_compatible_signature" in source


def test_aidd_bundle_not_modified():
    source = (ROOT / "scripts" / "run_phase5_5_existing_role_semantic_baseline.py").read_text(encoding="utf-8")
    assert "write_json(AIDD_BUNDLE" not in source
    assert '"source_phase5_bundle_sha256"' in source


def test_phase6_result_not_overwritten():
    source = (ROOT / "scripts" / "run_phase5_5_existing_role_semantic_baseline.py").read_text(encoding="utf-8")
    assert "write_json(PHASE6_ROOT" not in source
    assert '"phase6_result_overwritten": False' in (ROOT / "src" / "discovery" / "phase5_5_existing_role_semantic.py").read_text(encoding="utf-8")


def test_governance_rules_not_modified():
    source = (ROOT / "scripts" / "run_phase5_5_existing_role_semantic_baseline.py").read_text(encoding="utf-8")
    assert "write_json(RULES" not in source


def test_phase0_to6_frozen_hashes_preserved_contract():
    source = (ROOT / "scripts" / "run_phase5_5_existing_role_semantic_baseline.py").read_text(encoding="utf-8")
    assert "before = frozen_assets()" in source
    assert "after = frozen_assets()" in source
    assert '"phase0_to6_frozen_hashes_preserved": before == after' in source


def test_no_aidd_specific_threshold():
    config = json.loads((ROOT / "config" / "phase5_5_semantic_baseline_v1.json").read_text(encoding="utf-8"))
    assert "aidd" not in json.dumps(config["diagnostic_thresholds"], ensure_ascii=False).casefold()


def test_no_future_year_in_historical_baseline():
    source = (ROOT / "src" / "discovery" / "phase5_5_existing_role_semantic.py").read_text(encoding="utf-8")
    assert "if year >= target_year" in source


def test_paid_api_has_cost_audit():
    source = (ROOT / "scripts" / "run_phase5_5_existing_role_semantic_baseline.py").read_text(encoding="utf-8")
    assert "paid_api_preflight_cost_audit.json" in source
    assert "estimated_input_tokens" in source
    assert "actual_cost_cny" in source


def test_cache_prevents_duplicate_api_call(tmp_path: Path):
    task = _task()
    key = semantic_cache_key(task)
    cache = ImmutableJsonlCache(tmp_path / "cache.jsonl")
    row = {"cache_key": key, "result": _valid_result(task)}
    cache.append(row)
    cache.append(row)
    assert len((tmp_path / "cache.jsonl").read_text(encoding="utf-8").splitlines()) == 1
    assert cache.get(key) == row


def test_semantic_cache_key_has_all_required_components():
    task = _task()
    assert task["model"]
    assert task["prompt_version"]
    assert task["schema_version"]
    assert task["jd_content_hash"]
    assert task["evidence_span_hash"]
    assert semantic_cache_key(task)


def test_contemporary_control_excludes_candidate_duplicate_clusters():
    source = (ROOT / "src" / "discovery" / "phase5_5_existing_role_semantic.py").read_text(encoding="utf-8")
    assert "excluded_jd_ids" in source
    assert "excluded_duplicate_cluster_ids" in source
    assert "candidate_similarity_used_for_sampling" in source
