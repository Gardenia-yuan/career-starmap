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

    assert payload["relationships"][0]["properties"]["evidence_ids"] == ["ev_a"]
