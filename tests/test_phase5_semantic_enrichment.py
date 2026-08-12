from __future__ import annotations

import copy
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from discovery.phase5_semantic_enrichment import (
    SemanticTaskCache,
    build_discovery_snapshot,
    extract_semantic_payload,
    frozen_candidate_index,
    select_supporting_jds,
    validate_candidate_bundle,
    validate_semantic_extraction_payload,
)


def frozen_rows():
    candidate = {
        "candidate_id": "CAND_AUTO_1",
        "stable_candidate_id": "CAND_2023_ABC",
        "source_cluster_id": "CLUSTER_1",
        "target_window": 2023,
        "overall_score": 0.8123,
        "score_version": "unified_v2",
        "unified_v2": {"demand": 0.7},
        "quality_flags": ["SOURCE_CONCENTRATED"],
        "window_support": {"support_jd_count": 3},
        "score_diagnostics": {"effective_company_support": 3.0},
    }
    cluster = {"cluster_id": "CLUSTER_1", "support_jd_ids": ["J1", "J2", "J3"]}
    return candidate, cluster


def test_phase5_uses_frozen_candidate():
    candidate, cluster = frozen_rows()
    index = frozen_candidate_index([candidate], [cluster])
    assert index["CAND_2023_ABC"]["candidate"] == candidate
    assert index["CAND_2023_ABC"]["frozen_rank"] == 1


def sample_selection_inputs():
    metadata = {
        "J1": {"company": "A", "raw_job_title": "算法", "unique_skill_ids": ["S1"]},
        "J2": {"company": "A", "raw_job_title": "算法", "unique_skill_ids": ["S1"]},
        "J3": {"company": "B", "raw_job_title": "研究", "unique_skill_ids": ["S2"]},
        "J4": {"company": "C", "raw_job_title": "开发", "unique_skill_ids": ["S3"]},
    }
    duplicates = {
        "J1": {"duplicate_cluster_id": "D1", "counts_as_independent_support": True},
        "J2": {"duplicate_cluster_id": "D1", "counts_as_independent_support": True},
        "J3": {"duplicate_cluster_id": "D2", "counts_as_independent_support": True},
        "J4": {"duplicate_cluster_id": "D3", "counts_as_independent_support": True},
    }
    return metadata, duplicates


def test_supporting_jd_selection_duplicate_aware():
    metadata, duplicates = sample_selection_inputs()
    selected = select_supporting_jds(list(metadata), metadata, duplicates, ["S1", "S2"], 4)
    clusters = [item["duplicate_cluster_id"] for item in selected]
    assert len(clusters) == len(set(clusters)) == 3


def test_supporting_jds_cross_company_when_available():
    metadata, duplicates = sample_selection_inputs()
    selected = select_supporting_jds(list(metadata), metadata, duplicates, ["S1", "S2"], 3)
    assert {item["company"] for item in selected} == {"A", "B", "C"}


def valid_payload():
    return {
        "responsibilities": [{"claim": "开发模型", "evidence_ids": ["E1"]}],
        "scenarios": [{"claim": "服务药物研发", "evidence_ids": ["E2"]}],
        "business_outputs": [{"claim": "开发模型", "evidence_ids": ["E3"]}],
        "skill_contexts": [{"context": "熟悉Python", "evidence_ids": ["E4"]}],
        "evidence": [
            {"evidence_id": "E1", "evidence_type": "RESPONSIBILITY", "evidence_text": "开发模型", "evidence_span": {"start": 0, "end": 4}},
            {"evidence_id": "E2", "evidence_type": "SCENARIO", "evidence_text": "服务药物研发", "evidence_span": {"start": 5, "end": 11}},
            {"evidence_id": "E3", "evidence_type": "BUSINESS_OUTPUT", "evidence_text": "开发模型", "evidence_span": {"start": 0, "end": 4}},
            {"evidence_id": "E4", "evidence_type": "SKILL_CONTEXT", "evidence_text": "熟悉Python", "evidence_span": {"start": 12, "end": 20}},
        ],
    }


RAW = "开发模型 服务药物研发 熟悉Python"


def test_responsibility_claim_requires_evidence():
    payload = valid_payload()
    payload["responsibilities"][0]["evidence_ids"] = []
    with pytest.raises(ValueError, match="requires evidence_ids"):
        validate_semantic_extraction_payload(payload, RAW)


def test_business_output_claim_requires_evidence():
    payload = valid_payload()
    payload["business_outputs"][0]["evidence_ids"] = []
    with pytest.raises(ValueError, match="requires evidence_ids"):
        validate_semantic_extraction_payload(payload, RAW)


def test_scenario_claim_requires_evidence():
    payload = valid_payload()
    payload["scenarios"][0]["evidence_ids"] = []
    with pytest.raises(ValueError, match="requires evidence_ids"):
        validate_semantic_extraction_payload(payload, RAW)


def test_skill_evidence_not_used_as_duty_evidence():
    payload = valid_payload()
    payload["responsibilities"][0]["evidence_ids"] = ["E4"]
    with pytest.raises(ValueError, match="cannot use SKILL_CONTEXT"):
        validate_semantic_extraction_payload(payload, RAW)


def test_phase5_does_not_modify_discovery_score():
    candidate, _ = frozen_rows()
    before = copy.deepcopy(candidate)
    snapshot = build_discovery_snapshot(candidate, 1, "hash")
    assert candidate == before
    assert snapshot["discovery_score"] == 0.8123


def test_phase5_does_not_modify_candidate_rank():
    candidate, cluster = frozen_rows()
    other = {**candidate, "stable_candidate_id": "CAND_2023_OTHER", "source_cluster_id": "CLUSTER_2"}
    other_cluster = {**cluster, "cluster_id": "CLUSTER_2"}
    index = frozen_candidate_index([other, candidate], [cluster, other_cluster])
    assert index["CAND_2023_ABC"]["frozen_rank"] == 2


def minimal_bundle():
    return {
        "stable_candidate_id": "CAND_2023_ABC",
        "evidence": [],
        "responsibilities": [],
        "scenarios": [],
        "business_outputs": [],
        "skill_contexts": [],
        "formal_dictionary_write": False,
        "governance_decision": None,
    }


def test_phase5_no_formal_dictionary_write():
    bundle = minimal_bundle()
    bundle["formal_dictionary_write"] = True
    with pytest.raises(ValueError, match="formal dictionary"):
        validate_candidate_bundle(bundle)


def test_phase5_no_governance_decision():
    bundle = minimal_bundle()
    bundle["governance_decision"] = "PROPOSE_NEW_POSITION"
    with pytest.raises(ValueError, match="governance decision"):
        validate_candidate_bundle(bundle)


def test_phase5_llm_schema_validation():
    validate_semantic_extraction_payload(valid_payload(), RAW)
    broken = valid_payload()
    broken["evidence"][0]["evidence_span"]["end"] = 3
    with pytest.raises(ValueError, match="exact raw-JD span"):
        validate_semantic_extraction_payload(broken, RAW)


def test_phase5_cache_prevents_duplicate_api_call(tmp_path: Path):
    cache = SemanticTaskCache(tmp_path / "cache.json")
    calls = 0

    def runner():
        nonlocal calls
        calls += 1
        return {"ok": True}

    first, first_hit = cache.get_or_run("same-task", runner)
    second, second_hit = cache.get_or_run("same-task", runner)
    assert first == second == {"ok": True}
    assert not first_hit and second_hit and calls == 1


def test_phase5_cache_value_is_immutable_to_bundle_assembly(tmp_path: Path):
    cache = SemanticTaskCache(tmp_path / "cache.json")
    first, _ = cache.get_or_run("task", lambda: {"items": []})
    first["items"].append("candidate-level-field")
    second, hit = cache.get_or_run("task", lambda: {"unexpected": True})
    assert hit and second == {"items": []}


def test_local_extractor_does_not_turn_requirement_skill_into_duty():
    jd = {
        "jd_id": "JX",
        "jd_text": "任职要求：熟悉Python和机器学习模型，有三年开发经验。",
        "normalized_skills": [{"skill_id": "S1", "standard_name": "Python", "raw_skill": "Python"}],
    }
    payload = extract_semantic_payload(jd, [{"skill_id": "S1", "skill_name": "Python"}])
    assert payload["responsibilities"] == []
    assert payload["skill_contexts"][0]["context_type"] == "REQUIREMENT_CONTEXT"


def test_local_extractor_rejects_headerless_requirement_as_duty():
    jd = {
        "jd_id": "JY",
        "jd_text": "职责描述：参与平台开发；2. 熟悉分子对接和模型设计，有项目经验。",
        "normalized_skills": [],
    }
    payload = extract_semantic_payload(jd, [])
    claims = [item["claim"] for item in payload["responsibilities"]]
    assert claims == ["职责描述：参与平台开发"]


def test_business_output_requires_explicit_result_noun():
    jd = {
        "jd_id": "JZ",
        "jd_text": "岗位职责：参与虚拟筛选、分子生成和小分子优化。",
        "normalized_skills": [],
    }
    payload = extract_semantic_payload(jd, [])
    assert all(item["output_name"] != "筛选结果" for item in payload["business_outputs"])
