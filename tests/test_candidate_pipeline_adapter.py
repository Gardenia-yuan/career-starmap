from src.discovery.phase5_5_existing_role_semantic import (
    DeterministicSemanticEmbedder,
    aggregate_profile,
    build_existing_role_semantic_trace,
    collapse_duplicate_units,
    compare_profiles,
    diversity_sample,
    recall_action_spans,
    semantic_cache_key,
    semantic_task,
    validate_semantic_result,
)
from src.discovery.phase5_semantic_enrichment import (
    build_candidate_semantic_trace,
    extract_semantic_payload,
)
from src.integration.candidate_pipeline_adapter import CandidatePipelineAdapter
from src.integration.knowledge_graph_adapter import ability_changes_to_graph_payload


def test_adapter_keeps_generated_candidate_pending_until_review() -> None:
    adapter = CandidatePipelineAdapter()
    candidate = {"candidate_id": "candidate_a", "name": "智能体编排工程师"}
    evidence = [{"evidence_id": "ev_a", "company": "A", "text": "负责智能体编排"}]

    result = adapter.govern(candidate, evidence)

    assert result["candidate_id"] == "candidate_a"
    assert result["review_status"] in {"待人工审核", "pending"}
    assert result["evidence_ids"] == ["ev_a"]
    assert result.get("published") is not True


def test_adapter_emits_candidate_ability_changes() -> None:
    adapter = CandidatePipelineAdapter()

    changes = adapter.ability_updates([
        {
            "standard_job_name": "算法工程师",
            "item_name": "Agent",
            "change_type": "增强",
            "evidence_ids": ["ev_a"],
        }
    ])

    assert changes[0]["review_status"] in {"待人工审核", "pending"}
    assert changes[0]["published"] is False
    assert changes[0]["evidence_ids"] == ["ev_a"]


def test_adapter_extends_existing_governance_metadata() -> None:
    adapter = CandidatePipelineAdapter()
    candidate = {
        "candidate_id": "candidate_a",
        "governance": {"source_ref": "earlier", "decision_trace": {"stage": "prior"}},
    }

    result = adapter.govern(candidate, [{"evidence_id": "ev_a"}])

    assert result["governance"]["source_ref"] == "earlier"
    assert result["governance"]["decision_trace"] == {"stage": "prior"}
    assert result["governance"]["semantic_decision_trace"]["evidence_ids"] == ["ev_a"]


def test_ability_change_graph_retains_evidence_ids() -> None:
    payload = ability_changes_to_graph_payload([
        {
            "change_id": "change_a",
            "standard_job_id": "job_a",
            "standard_job_name": "算法工程师",
            "item_type": "技能",
            "item_id": "skill_a",
            "item_name": "Agent",
            "change_type": "增强",
            "evidence_ids": ["ev_a"],
            "representative_jd_ids": ["jd_a"],
            "review_status": "待人工审核",
        }
    ])

    properties = payload["relationships"][0]["properties"]
    assert properties["evidence_ids"] == ["jd_a"]
    assert properties["change_evidence_ids"] == ["ev_a"]


def test_ability_graph_honors_unpublished_gate_over_approved_semantic_status() -> None:
    governed = CandidatePipelineAdapter().ability_updates([{
        "change_id": "change_a",
        "standard_job_id": "job_a",
        "standard_job_name": "算法工程师",
        "item_type": "技能",
        "item_id": "skill_a",
        "item_name": "Agent",
        "change_type": "增强",
        "review_status": "approved",
        "representative_jd_ids": ["jd_a"],
        "evidence_ids": ["ev_a"],
    }])[0]

    relationship = ability_changes_to_graph_payload([governed])["relationships"][0]
    assert governed["review_status"] == "approved"
    assert governed["publication_review_status"] == "待人工审核"
    assert governed["published"] is False
    assert relationship["type"] == "CANDIDATE_ABILITY_ENHANCED"
    assert relationship["properties"]["review_status"] == "approved"
    assert relationship["properties"]["publication_review_status"] == "待人工审核"
    assert relationship["properties"]["published"] is False


def test_ability_graph_keeps_legacy_approved_behavior_without_publication_fields() -> None:
    relationship = ability_changes_to_graph_payload([{
        "change_id": "change_a",
        "standard_job_id": "job_a",
        "standard_job_name": "算法工程师",
        "item_type": "技能",
        "item_id": "skill_a",
        "item_name": "Agent",
        "change_type": "增强",
        "review_status": "approved",
    }])["relationships"][0]

    assert relationship["type"] == "ABILITY_ENHANCED"


def test_candidate_evidence_ids_exclude_null_and_blank_values() -> None:
    adapter = CandidatePipelineAdapter()

    result = adapter.govern(
        {"candidate_id": "candidate_a", "evidence_ids": [None, "", "ev_a"]},
        [{"evidence_id": None}, {"evidence_id": ""}, {"evidence_id": "ev_a"}],
    )

    assert result["evidence_ids"] == ["ev_a"]


def test_candidate_evidence_ids_are_limited_to_discovery_records() -> None:
    adapter = CandidatePipelineAdapter()

    result = adapter.govern(
        {
            "candidate_id": "candidate_a",
            "evidence_ids": ["fabricated_ev", "real_ev"],
        },
        [
            {"evidence_id": "real_ev", "text": "真实发现证据"},
            {"evidence_id": " another_real_ev ", "text": "另一条真实证据"},
        ],
    )

    assert result["evidence_ids"] == ["another_real_ev", "real_ev"]
    assert "fabricated_ev" not in result["evidence_ids"]


def test_ability_evidence_ids_exclude_null_and_blank_values() -> None:
    adapter = CandidatePipelineAdapter()

    result = adapter.ability_updates([
        {
            "standard_job_name": "算法工程师",
            "item_name": "Agent",
            "change_type": "增强",
            "evidence_ids": [None, "", "ev_a"],
        }
    ])

    assert result[0]["evidence_ids"] == ["ev_a"]
    assert result[0]["governance"]["semantic_decision_trace"]["evidence_ids"] == ["ev_a"]


def test_ability_trace_does_not_claim_a_backend_without_semantic_text() -> None:
    adapter = CandidatePipelineAdapter()

    result = adapter.ability_updates([
        {
            "standard_job_name": "算法工程师",
            "item_name": "Agent",
            "change_type": "增强",
            "evidence_ids": ["ev_a"],
        }
    ])[0]["governance"]["semantic_decision_trace"]

    assert result["execution_mode"] == "metadata_only_no_semantic_input"
    assert result["semantic_backend"] == "none"
    assert result["semantic_similarity_used_for_recall_only"] is False
    assert result["all_claims_evidence_bound"] is False


def test_phase5_id_only_trace_reports_metadata_only_execution() -> None:
    trace = build_candidate_semantic_trace(
        {"candidate_id": "candidate_a"},
        [{
            "evidence_id": "ev_a",
            "jd_id": "jd_a",
            "duplicate_cluster_id": "dup_a",
        }],
    )

    assert trace["pipeline_execution"]["executed_stages"] == [
        "collapse_duplicate_units",
        "select_supporting_jds",
    ]
    assert trace["execution_mode"] == "metadata_only_no_semantic_input"
    assert trace["validated_record_count"] == 0
    assert trace["exact_raw_span_validation"] is False
    assert trace["all_claims_evidence_bound"] is False


def test_phase5_extracts_exact_raw_spans_and_keeps_requirements_out_of_duties() -> None:
    text = (
        "岗位职责：负责设计药物研发算法模型并交付候选分子。"
        "任职要求：熟悉Python并具备三年经验。"
    )
    payload = extract_semantic_payload(
        {
            "jd_id": "jd_a",
            "jd_text": text,
            "normalized_skills": [
                {"skill_id": "skill_python", "standard_name": "Python", "raw_skill": "Python"}
            ],
        },
        [{"skill_id": "skill_python", "skill_name": "Python"}],
    )

    assert payload["responsibilities"]
    assert payload["scenarios"]
    assert payload["business_outputs"]
    assert payload["skill_contexts"][0]["context_type"] == "REQUIREMENT_CONTEXT"
    assert all("熟悉Python" not in item["claim"] for item in payload["responsibilities"])
    for item in payload["evidence"]:
        span = item["evidence_span"]
        assert text[span["start"]:span["end"]] == item["evidence_text"]


def test_phase5_trace_reports_claim_binding_from_extraction_not_id_presence() -> None:
    no_claims = build_candidate_semantic_trace(
        {"candidate_id": "candidate_a"},
        [{"evidence_id": " ev_a ", "text": "仅有岗位背景说明"}, {"evidence_id": "  "}],
    )
    with_claim = build_candidate_semantic_trace(
        {"candidate_id": "candidate_a"},
        [{"evidence_id": "ev_b", "text": "负责开发算法模型"}],
    )

    assert no_claims["evidence_ids"] == ["ev_a"]
    assert no_claims["claim_count"] == 0
    assert no_claims["all_claims_evidence_bound"] is False
    assert with_claim["claim_count"] > 0
    assert with_claim["all_claims_evidence_bound"] is True
    assert with_claim["duty_evidence_ids"] == ["ev_b"]
    assert with_claim["offline_deterministic"] is True


def test_phase5_trace_aggregates_repeated_patterns_across_evidence() -> None:
    trace = build_candidate_semantic_trace(
        {"candidate_id": "candidate_a"},
        [
            {"evidence_id": "ev_a", "jd_id": "jd_a", "text": "负责开发算法模型"},
            {"evidence_id": "ev_b", "jd_id": "jd_b", "text": "负责构建算法模型"},
        ],
    )

    patterns = trace["cross_evidence_patterns"]["repeated_responsibilities"]
    assert patterns[0]["pattern_name"] == "AI或算法模型研发与优化"
    assert patterns[0]["independent_evidence_count"] == 2
    assert patterns[0]["evidence_ids"] == ["ev_a", "ev_b"]


def test_phase5_trace_collapses_duplicate_clusters_before_sampling_and_extraction() -> None:
    trace = build_candidate_semantic_trace(
        {"candidate_id": "candidate_a"},
        [
            {
                "evidence_id": "ev_a",
                "jd_id": "jd_a",
                "duplicate_cluster_id": "dup_a",
                "company": "A",
                "text": "负责开发算法模型",
            },
            {
                "evidence_id": "ev_b",
                "jd_id": "jd_b",
                "duplicate_cluster_id": "dup_a",
                "company": "B",
                "text": "负责构建算法模型",
            },
            {
                "evidence_id": "ev_c",
                "jd_id": "jd_c",
                "duplicate_cluster_id": "dup_c",
                "company": "C",
                "text": "负责优化算法模型",
            },
        ],
    )

    pipeline = trace["pipeline_execution"]
    assert pipeline["input_record_count"] == 3
    assert pipeline["independent_duplicate_unit_count"] == 2
    assert pipeline["selected_representative_count"] == 2
    pattern = trace["cross_evidence_patterns"]["repeated_responsibilities"][0]
    assert pattern["independent_jd_count"] == 2
    assert pattern["evidence_ids"] == ["ev_a", "ev_c"]


def test_phase5_5_ports_duplicate_recall_sampling_and_structural_comparison() -> None:
    duplicates = collapse_duplicate_units([
        {"year": 2024, "jd_id": "jd_b", "duplicate_cluster_id": "dup_a", "source_version_id": "2"},
        {"year": 2024, "jd_id": "jd_a", "duplicate_cluster_id": "dup_a", "source_version_id": "1"},
    ])
    assert len(duplicates) == 1
    assert duplicates[0]["jd_id"] == "jd_a"
    assert duplicates[0]["duplicate_member_jd_ids"] == ["jd_a", "jd_b"]

    jd = {
        "jd_id": "jd_a",
        "company": "A",
        "raw_job_title": "算法工程师",
        "jd_text": "岗位职责：负责开发推荐算法模型。任职要求：熟悉Python。",
    }
    spans = recall_action_spans(jd)
    assert len(spans) == 1
    assert "负责开发推荐算法模型" in spans[0]["raw_span"]
    assert "熟悉Python" not in spans[0]["raw_span"]

    embedder = DeterministicSemanticEmbedder()
    sampled = diversity_sample(
        [
            {**jd, "recalled_spans": spans},
            {**jd, "jd_id": "jd_b", "company": "B", "recalled_spans": spans},
        ],
        embedder.encode(["推荐算法模型", "数据平台"], "sampling")[0],
        sample_size=2,
    )
    assert {item["jd_id"] for item in sampled} == {"jd_a", "jd_b"}

    task = {
        "jd_id": "jd_a",
        "evidence_spans": [{"evidence_id": "ev_a", "raw_span": "负责开发推荐算法模型"}],
    }
    extraction = validate_semantic_result(task, {
        "responsibility_closures": [{
            "object": {"text": "推荐算法模型", "evidence_ids": ["ev_a"]},
            "core_actions": [{"action": "开发", "evidence_ids": ["ev_a"]}],
            "deliverable": {"text": "算法模型", "evidence_ids": ["ev_a"]},
        }],
        "business_outputs": [{
            "technical_artifact": "算法模型",
            "evidence_ids": ["ev_a"],
        }],
    })
    candidate_profile = aggregate_profile(
        subject={"subject_id": "candidate_a", "candidate_name": "推荐算法候选"},
        selected_jds=[jd],
        extractions=[extraction],
        embedder=embedder,
        semantic_cluster_threshold=0.5,
    )
    role_profile = aggregate_profile(
        subject={"subject_id": "role_a", "standard_job_name": "算法工程师"},
        selected_jds=[jd],
        extractions=[extraction],
        embedder=embedder,
        semantic_cluster_threshold=0.5,
    )
    comparison = compare_profiles(candidate_profile, role_profile, embedder)

    assert candidate_profile["responsibility_closures"]
    assert comparison["shared_responsibility_closures"]
    assert comparison["method"]["embedding_direct_governance_decision"] is False


def test_phase5_5_empty_extraction_does_not_claim_evidence_binding() -> None:
    result = validate_semantic_result(
        {"jd_id": "jd_a", "evidence_spans": [{"evidence_id": "ev_a", "raw_span": "背景"}]},
        {"responsibility_closures": [], "business_outputs": []},
    )

    assert result["validation"]["all_claims_evidence_bound"] is False


def test_phase5_5_semantic_task_is_bounded_to_recalled_evidence() -> None:
    row = {
        "jd_id": "jd_a",
        "raw_job_title": "算法工程师",
        "content_hash": "content-a",
        "recalled_spans": [
            {"evidence_id": " ev_a ", "raw_span": "负责开发算法模型"},
            {"evidence_id": "  ", "raw_span": "ignored"},
        ],
    }
    task = semantic_task(row, subject_type="existing_role", model="local-test")

    assert task["evidence_spans"] == [
        {"evidence_id": "ev_a", "raw_span": "负责开发算法模型"}
    ]
    assert semantic_cache_key(task) == semantic_cache_key({**task, "task_id": "different"})


def test_phase5_5_production_trace_executes_full_duplicate_semantic_pipeline() -> None:
    trace = build_existing_role_semantic_trace(
        {"change_id": "change_a", "standard_job_name": "算法工程师"},
        [
            {
                "evidence_id": "ev_a",
                "jd_id": "jd_a",
                "year": 2025,
                "duplicate_cluster_id": "dup_a",
                "company": "A",
                "text": "岗位职责：负责开发推荐算法模型。",
            },
            {
                "evidence_id": "ev_b",
                "jd_id": "jd_b",
                "year": 2025,
                "duplicate_cluster_id": "dup_a",
                "company": "B",
                "text": "岗位职责：负责开发推荐算法模型。",
            },
            {
                "evidence_id": "ev_c",
                "jd_id": "jd_c",
                "year": 2025,
                "duplicate_cluster_id": "dup_c",
                "company": "C",
                "text": "岗位职责：负责优化推荐算法模型。",
            },
        ],
    )

    pipeline = trace["pipeline_execution"]
    assert pipeline["steps"] == [
        "collapse_duplicate_units",
        "attach_recalled_spans",
        "diversity_sample",
        "validate_semantic_result",
        "aggregate_profile",
        "compare_profiles",
    ]
    assert pipeline["input_record_count"] == 3
    assert pipeline["independent_duplicate_unit_count"] == 2
    assert pipeline["sampled_unit_count"] == 2
    assert trace["semantic_validation"]["claim_count"] > 0
    assert trace["profile_aggregation"]["responsibility_pattern_count"] > 0
    assert trace["structural_comparison"]["mode"] == "self_consistency_diagnostic_not_governance"
    assert trace["structural_comparison"]["shared_responsibility_pattern_count"] > 0
    assert trace["all_claims_evidence_bound"] is True


def test_phase5_5_production_trace_rejects_invalid_semantic_span_references() -> None:
    trace = build_existing_role_semantic_trace(
        {"change_id": "change_a", "standard_job_name": "算法工程师"},
        [{
            "evidence_id": "ev_a",
            "jd_id": "jd_a",
            "duplicate_cluster_id": "dup_a",
            "text": "岗位职责：负责开发推荐算法模型。",
            "semantic_result": {
                "responsibility_closures": [{
                    "object": {"text": "推荐算法", "evidence_ids": ["invalid_span"]},
                    "core_actions": [
                        {"action": "开发", "evidence_ids": ["invalid_span"]}
                    ],
                }],
                "business_outputs": [],
            },
        }],
    )

    assert trace["semantic_validation"]["claim_count"] == 0
    assert trace["semantic_validation"]["dropped_or_unsupported_item_count"] == 1
    assert trace["profile_aggregation"]["responsibility_pattern_count"] == 0
    assert trace["all_claims_evidence_bound"] is False


def test_adapter_preserves_upstream_semantic_review_states() -> None:
    adapter = CandidatePipelineAdapter()

    candidate = adapter.govern(
        {"candidate_id": "CAND_AUTO_002", "review_status": "等待LLM语义判定"},
        [{"evidence_id": "ev_a"}],
    )
    change = adapter.ability_updates([{
        "change_id": "change_a",
        "review_status": "不完整年度，仅供观察",
        "evidence_ids": ["ev_b"],
    }])[0]

    assert candidate["review_status"] == "等待LLM语义判定"
    assert candidate["publication_review_status"] == "待人工审核"
    assert change["review_status"] == "不完整年度，仅供观察"
    assert change["publication_review_status"] == "待人工审核"
    assert candidate["published"] is False
    assert change["published"] is False


def test_adapter_preserves_all_inherited_source_traces_additively() -> None:
    adapter = CandidatePipelineAdapter()
    inherited_trace = {"algorithm": "upstream", "decision": "defer"}
    upstream_semantic = {"algorithm": "phase5_5_source", "evidence_ids": ["ev_a"]}
    result = adapter.ability_updates([{
        "change_id": "change_a",
        "evidence_ids": ["ev_a"],
        "semantic_enrichment": upstream_semantic,
        "governance": {
            "semantic_source_ref": "older-ref",
            "semantic_decision_trace": inherited_trace,
            "source_decision_traces": [{"algorithm": "earliest"}],
        },
    }])[0]

    assert result["governance"]["semantic_source_ref"] == "older-ref"
    assert result["governance"]["semantic_decision_trace"] == inherited_trace
    assert result["governance"]["source_decision_traces"][0] == {"algorithm": "earliest"}
    assert upstream_semantic in result["governance"]["source_decision_traces"]
    assert result["governance"]["adapter_decisions"][0]["published"] is False


def test_whitespace_only_evidence_ids_are_rejected_everywhere() -> None:
    adapter = CandidatePipelineAdapter()
    candidate = adapter.govern(
        {"candidate_id": "candidate_a", "evidence_ids": ["  ", " ev_a "]},
        [
            {"evidence_id": "\t"},
            {"evidence_id": " ev_a "},
            {"evidence_id": " ev_b "},
        ],
    )
    change = adapter.ability_updates([{
        "change_id": "change_a", "evidence_ids": ["\n", " ev_c "]
    }])[0]
    semantic = build_existing_role_semantic_trace(
        {"change_id": "change_a"},
        [{"evidence_id": " "}, {"evidence_id": " ev_d "}],
    )

    assert candidate["evidence_ids"] == ["ev_a", "ev_b"]
    assert change["evidence_ids"] == ["ev_c"]
    assert semantic["evidence_ids"] == ["ev_d"]
