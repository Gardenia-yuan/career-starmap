"""LangGraph interrupt/resume workflow backed by SQLite checkpoints."""

from __future__ import annotations

import json
import operator
import sqlite3
from pathlib import Path
from typing import Annotated, Any, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

try:
    from langgraph.checkpoint.sqlite import SqliteSaver
except ModuleNotFoundError as exc:
    if exc.name != "langgraph.checkpoint.sqlite":
        raise
    SqliteSaver = None  # type: ignore[assignment,misc]

from ..schemas import HumanCorrection, HumanReviewItem
from .store import ReviewStore


class ReviewWorkflowState(TypedDict, total=False):
    review_item: dict[str, Any]
    human_correction: dict[str, Any]
    candidate_version: dict[str, Any] | None
    review_status: str
    events: Annotated[list[str], operator.add]


def make_review_thread_id(review_id: str, bundle_hash: str, workflow_version: str) -> str:
    return f"review:{review_id}:{bundle_hash[:12]}:{workflow_version}"


class HumanReviewWorkflow:
    def __init__(self, database_path: Path) -> None:
        if SqliteSaver is None:
            raise RuntimeError(
                "HumanReviewWorkflow requires langgraph-checkpoint-sqlite; "
                "install the declared project dependency before starting review workflows"
            )
        database_path.parent.mkdir(parents=True, exist_ok=True)
        self.store = ReviewStore(database_path)
        self.checkpoint_connection = sqlite3.connect(
            database_path, timeout=30, check_same_thread=False
        )
        self.checkpointer = SqliteSaver(self.checkpoint_connection)
        self.graph = self._build_graph()

    def _build_graph(self):
        def enqueue_node(state: ReviewWorkflowState) -> ReviewWorkflowState:
            item = HumanReviewItem.model_validate_json(
                json.dumps(state["review_item"], ensure_ascii=False)
            )
            self.store.enqueue(item)
            return {"review_status": "PENDING", "events": ["review_enqueued"]}

        def human_review_node(state: ReviewWorkflowState) -> ReviewWorkflowState:
            item = HumanReviewItem.model_validate_json(
                json.dumps(state["review_item"], ensure_ascii=False)
            )
            response = interrupt({
                "review_id": item.review_id,
                "subject_id": item.subject_id,
                "decision": item.decision.model_dump(mode="json"),
                "conflict": item.conflict.model_dump(mode="json"),
                "formal_publication_allowed": False,
            })
            return {"human_correction": dict(response), "events": ["human_review_resumed"]}

        def apply_correction_node(state: ReviewWorkflowState) -> ReviewWorkflowState:
            correction = HumanCorrection.model_validate_json(
                json.dumps(state["human_correction"], ensure_ascii=False)
            )
            version = self.store.submit_correction(correction)
            status = self.store.get(correction.review_id).status.value
            return {
                "candidate_version": version.model_dump(mode="json") if version else None,
                "review_status": status,
                "events": ["human_correction_applied"],
            }

        builder = StateGraph(ReviewWorkflowState)
        builder.add_node("enqueue_review", enqueue_node)
        builder.add_node("human_review", human_review_node)
        builder.add_node("apply_correction", apply_correction_node)
        builder.add_edge(START, "enqueue_review")
        builder.add_edge("enqueue_review", "human_review")
        builder.add_edge("human_review", "apply_correction")
        builder.add_edge("apply_correction", END)
        return builder.compile(checkpointer=self.checkpointer)

    @staticmethod
    def _config(thread_id: str) -> dict[str, Any]:
        return {"configurable": {"thread_id": thread_id}}

    def start(self, item: HumanReviewItem) -> dict[str, Any]:
        expected = make_review_thread_id(
            item.review_id, item.bundle_hash, item.workflow_version
        )
        if item.thread_id != expected:
            raise ValueError("UNSTABLE_OR_MISMATCHED_REVIEW_THREAD_ID")
        return self.graph.invoke(
            {
                "review_item": item.model_dump(mode="json"),
                "events": [],
            },
            config=self._config(item.thread_id),
        )

    def resume(self, thread_id: str, correction: HumanCorrection) -> dict[str, Any]:
        snapshot = self.graph.get_state(self._config(thread_id))
        review_payload = snapshot.values.get("review_item") if snapshot.values else None
        if not isinstance(review_payload, dict):
            raise KeyError("REVIEW_CHECKPOINT_NOT_FOUND")
        if review_payload.get("review_id") != correction.review_id:
            raise ValueError("CORRECTION_REVIEW_THREAD_MISMATCH")
        return self.graph.invoke(
            Command(resume=correction.model_dump(mode="json")),
            config=self._config(thread_id),
        )

    def close(self) -> None:
        self.checkpoint_connection.close()
        self.store.close()

    def __enter__(self) -> "HumanReviewWorkflow":
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()
