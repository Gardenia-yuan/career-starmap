"""API-free graph proving parallel stance branches and an explicit join."""

from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph

from ..evidence.scope_builder import evidence_scope_hash
from ..schemas import EvidenceScope, GovernanceBundle


class MockGovernanceState(TypedDict, total=False):
    subject_id: str
    bundle_hash: str
    evidence_scope_hash: str
    novelty_output: dict[str, Any]
    falsifier_output: dict[str, Any]
    joined_output: dict[str, Any]
    audit_output: dict[str, Any]
    events: Annotated[list[str], operator.add]
    api_called: bool


def _novelty_node(state: MockGovernanceState) -> MockGovernanceState:
    return {
        "novelty_output": {
            "stance": "NOVELTY",
            "subject_id": state["subject_id"],
            "decision": "DEFER_INSUFFICIENT_EVIDENCE",
        },
        "events": ["novelty_completed"],
    }


def _falsifier_node(state: MockGovernanceState) -> MockGovernanceState:
    return {
        "falsifier_output": {
            "stance": "EXISTING_POSITION_FALSIFIER",
            "subject_id": state["subject_id"],
            "decision": "DEFER_INSUFFICIENT_EVIDENCE",
        },
        "events": ["falsifier_completed"],
    }


def _fan_in_node(state: MockGovernanceState) -> MockGovernanceState:
    if "novelty_output" not in state or "falsifier_output" not in state:
        raise RuntimeError("FAN_IN_REQUIRES_BOTH_STANCE_BRANCHES")
    return {
        "joined_output": {
            "novelty": state["novelty_output"],
            "falsifier": state["falsifier_output"],
            "fan_in_complete": True,
        },
        "events": ["fan_in_completed"],
    }


def _evidence_auditor_node(state: MockGovernanceState) -> MockGovernanceState:
    joined = state.get("joined_output") or {}
    if not joined.get("fan_in_complete"):
        raise RuntimeError("AUDITOR_REQUIRES_FAN_IN")
    return {
        "audit_output": {
            "status": "NOT_AUDITED",
            "reason": "mock_mode_has_no_model_entailment",
            "observed_stances": ["NOVELTY", "EXISTING_POSITION_FALSIFIER"],
        },
        "events": ["evidence_auditor_completed"],
        "api_called": False,
    }


def build_mock_governance_graph():
    builder = StateGraph(MockGovernanceState)
    builder.add_node("novelty_advocate", _novelty_node)
    builder.add_node("existing_position_falsifier", _falsifier_node)
    builder.add_node("fan_in", _fan_in_node)
    builder.add_node("evidence_auditor", _evidence_auditor_node)
    builder.add_edge(START, "novelty_advocate")
    builder.add_edge(START, "existing_position_falsifier")
    builder.add_edge(["novelty_advocate", "existing_position_falsifier"], "fan_in")
    builder.add_edge("fan_in", "evidence_auditor")
    builder.add_edge("evidence_auditor", END)
    return builder.compile()


def run_mock_governance_graph(
    bundle: GovernanceBundle, scope: EvidenceScope
) -> MockGovernanceState:
    if bundle.subject_id != scope.subject_id:
        raise ValueError("GovernanceBundle and EvidenceScope subjects differ")
    graph = build_mock_governance_graph()
    return graph.invoke({
        "subject_id": bundle.subject_id,
        "bundle_hash": bundle.bundle_hash,
        "evidence_scope_hash": evidence_scope_hash(scope),
        "events": [],
        "api_called": False,
    })

