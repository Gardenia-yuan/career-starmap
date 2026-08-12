"""Append-only SQLite storage for candidate review, not production memory."""

from __future__ import annotations

import json
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..evidence.bundle_builder import canonical_hash
from ..schemas import (
    CandidateVersion,
    DatasetRole,
    HumanCorrection,
    HumanReviewItem,
    ReviewAction,
    ReviewStatus,
)


FINAL_STATUSES = {ReviewStatus.APPROVED, ReviewStatus.EDITED, ReviewStatus.REJECTED}


@dataclass(frozen=True)
class ReviewRecord:
    item: HumanReviewItem
    status: ReviewStatus
    updated_at: datetime


@dataclass(frozen=True)
class MemoryReviewMaterial:
    item: HumanReviewItem
    correction: HumanCorrection


class ReviewStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        path.parent.mkdir(parents=True, exist_ok=True)
        self.connection = sqlite3.connect(path, timeout=30, isolation_level=None)
        self.connection.row_factory = sqlite3.Row
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.execute("PRAGMA foreign_keys=ON")
        self._create_schema()

    def _create_schema(self) -> None:
        self.connection.executescript("""
        CREATE TABLE IF NOT EXISTS review_items (
            review_id TEXT PRIMARY KEY,
            thread_id TEXT NOT NULL UNIQUE,
            subject_id TEXT NOT NULL,
            dataset_role TEXT NOT NULL,
            item_hash TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            status TEXT NOT NULL,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS review_events (
            event_id INTEGER PRIMARY KEY AUTOINCREMENT,
            review_id TEXT NOT NULL REFERENCES review_items(review_id),
            event_type TEXT NOT NULL,
            payload_hash TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS human_corrections (
            correction_id TEXT PRIMARY KEY,
            review_id TEXT NOT NULL REFERENCES review_items(review_id),
            correction_hash TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS candidate_versions (
            version_id TEXT PRIMARY KEY,
            review_id TEXT NOT NULL REFERENCES review_items(review_id),
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE TABLE IF NOT EXISTS agent_trajectories (
            review_id TEXT NOT NULL REFERENCES review_items(review_id),
            agent_role TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            PRIMARY KEY (review_id, agent_role)
        );
        CREATE TABLE IF NOT EXISTS tool_calls (
            review_id TEXT NOT NULL REFERENCES review_items(review_id),
            call_id TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            PRIMARY KEY (review_id, call_id)
        );
        CREATE TABLE IF NOT EXISTS claim_evidence_matrix (
            review_id TEXT NOT NULL REFERENCES review_items(review_id),
            claim_id TEXT NOT NULL,
            payload_json TEXT NOT NULL,
            PRIMARY KEY (review_id, claim_id)
        );
        """)

    @staticmethod
    def _json(value: Any) -> str:
        if hasattr(value, "model_dump"):
            value = value.model_dump(mode="json")
        return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))

    def enqueue(self, item: HumanReviewItem) -> ReviewRecord:
        payload = item.model_dump(mode="json")
        item_hash = canonical_hash(payload)
        now = datetime.now(timezone.utc).isoformat()
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            existing = self.connection.execute(
                "SELECT item_hash FROM review_items WHERE review_id=?", (item.review_id,)
            ).fetchone()
            if existing:
                if existing["item_hash"] != item_hash:
                    raise ValueError("REVIEW_ID_PAYLOAD_CONFLICT")
                self.connection.execute("COMMIT")
                return self.get(item.review_id)
            self.connection.execute(
                """INSERT INTO review_items
                (review_id,thread_id,subject_id,dataset_role,item_hash,payload_json,status,created_at,updated_at)
                VALUES (?,?,?,?,?,?,?,?,?)""",
                (
                    item.review_id,
                    item.thread_id,
                    item.subject_id,
                    item.dataset_role.value,
                    item_hash,
                    self._json(payload),
                    ReviewStatus.PENDING.value,
                    item.created_at.isoformat(),
                    now,
                ),
            )
            self.connection.execute(
                "INSERT INTO review_events(review_id,event_type,payload_hash,payload_json,created_at) VALUES (?,?,?,?,?)",
                (item.review_id, "ENQUEUED", item_hash, self._json(payload), now),
            )
            for trajectory in item.agent_trajectories:
                self.connection.execute(
                    "INSERT INTO agent_trajectories(review_id,agent_role,payload_json) VALUES (?,?,?)",
                    (item.review_id, trajectory.agent_role.value, self._json(trajectory)),
                )
                for action in trajectory.actions:
                    if action.tool_call is None:
                        continue
                    self.connection.execute(
                        "INSERT OR IGNORE INTO tool_calls(review_id,call_id,payload_json) VALUES (?,?,?)",
                        (item.review_id, action.tool_call.call_id, self._json(action.tool_call)),
                    )
            for link in item.audit_report.links:
                self.connection.execute(
                    "INSERT INTO claim_evidence_matrix(review_id,claim_id,payload_json) VALUES (?,?,?)",
                    (item.review_id, link.claim_id, self._json(link)),
                )
            self.connection.execute("COMMIT")
        except Exception:
            self.connection.execute("ROLLBACK")
            raise
        return self.get(item.review_id)

    def get(self, review_id: str) -> ReviewRecord:
        row = self.connection.execute(
            "SELECT payload_json,status,updated_at FROM review_items WHERE review_id=?",
            (review_id,),
        ).fetchone()
        if row is None:
            raise KeyError("REVIEW_NOT_FOUND")
        return ReviewRecord(
            item=HumanReviewItem.model_validate_json(row["payload_json"]),
            status=ReviewStatus(row["status"]),
            updated_at=datetime.fromisoformat(row["updated_at"]),
        )

    def list_pending(self) -> list[ReviewRecord]:
        rows = self.connection.execute(
            "SELECT review_id FROM review_items WHERE status IN (?,?) ORDER BY created_at,review_id",
            (ReviewStatus.PENDING.value, ReviewStatus.NEEDS_EVIDENCE.value),
        ).fetchall()
        return [self.get(row["review_id"]) for row in rows]

    def list_memory_material(self) -> list[MemoryReviewMaterial]:
        rows = self.connection.execute(
            """SELECT r.payload_json AS review_json, c.payload_json AS correction_json
            FROM human_corrections c
            JOIN review_items r ON r.review_id=c.review_id
            WHERE json_extract(c.payload_json,'$.approved_for_memory')=1
            ORDER BY c.created_at,c.correction_id"""
        ).fetchall()
        return [
            MemoryReviewMaterial(
                item=HumanReviewItem.model_validate_json(row["review_json"]),
                correction=HumanCorrection.model_validate_json(row["correction_json"]),
            )
            for row in rows
        ]

    def submit_correction(self, correction: HumanCorrection) -> CandidateVersion | None:
        payload = correction.model_dump(mode="json")
        correction_hash = canonical_hash(payload)
        now = datetime.now(timezone.utc)
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            review = self.connection.execute(
                "SELECT * FROM review_items WHERE review_id=?", (correction.review_id,)
            ).fetchone()
            if review is None:
                raise KeyError("REVIEW_NOT_FOUND")
            existing = self.connection.execute(
                "SELECT correction_hash FROM human_corrections WHERE correction_id=?",
                (correction.correction_id,),
            ).fetchone()
            if existing:
                if existing["correction_hash"] != correction_hash:
                    raise ValueError("CORRECTION_ID_PAYLOAD_CONFLICT")
                version_row = self.connection.execute(
                    "SELECT payload_json FROM candidate_versions WHERE review_id=? ORDER BY created_at DESC LIMIT 1",
                    (correction.review_id,),
                ).fetchone()
                self.connection.execute("COMMIT")
                return CandidateVersion.model_validate_json(version_row["payload_json"]) if version_row else None
            status = ReviewStatus(review["status"])
            if status in FINAL_STATUSES:
                raise ValueError("REVIEW_ALREADY_FINALIZED")
            if correction.approved_for_memory and DatasetRole(review["dataset_role"]) is DatasetRole.SYNTHETIC:
                raise ValueError("SYNTHETIC_REVIEW_CANNOT_ENTER_MEMORY")
            self.connection.execute(
                "INSERT INTO human_corrections(correction_id,review_id,correction_hash,payload_json,created_at) VALUES (?,?,?,?,?)",
                (
                    correction.correction_id,
                    correction.review_id,
                    correction_hash,
                    self._json(payload),
                    correction.reviewed_at.isoformat(),
                ),
            )
            status_by_action = {
                ReviewAction.APPROVE: ReviewStatus.APPROVED,
                ReviewAction.REJECT: ReviewStatus.REJECTED,
                ReviewAction.EDIT: ReviewStatus.EDITED,
                ReviewAction.REQUEST_MORE_EVIDENCE: ReviewStatus.NEEDS_EVIDENCE,
            }
            new_status = status_by_action[correction.action]
            self.connection.execute(
                "UPDATE review_items SET status=?,updated_at=? WHERE review_id=?",
                (new_status.value, now.isoformat(), correction.review_id),
            )
            self.connection.execute(
                "INSERT INTO review_events(review_id,event_type,payload_hash,payload_json,created_at) VALUES (?,?,?,?,?)",
                (
                    correction.review_id,
                    correction.action.value,
                    correction_hash,
                    self._json(payload),
                    now.isoformat(),
                ),
            )
            version = None
            if correction.action in {ReviewAction.APPROVE, ReviewAction.EDIT}:
                item = HumanReviewItem.model_validate_json(review["payload_json"])
                decision = correction.corrected_decision or item.decision.decision
                target_id = (
                    correction.target_position_id
                    if correction.action is ReviewAction.EDIT
                    else item.decision.target_position_id
                )
                target_name = (
                    correction.target_position_name
                    if correction.action is ReviewAction.EDIT
                    else item.decision.target_position_name
                )
                candidate_fields = {**item.candidate_snapshot, **correction.field_edits}
                version_payload = {
                    "review_id": correction.review_id,
                    "subject_id": item.subject_id,
                    "decision": decision.value,
                    "target_position_id": target_id,
                    "target_position_name": target_name,
                    "candidate_fields": candidate_fields,
                    "created_at": correction.reviewed_at.isoformat(),
                    "created_by": correction.reviewer_id,
                    "formal_publication_allowed": False,
                    "registry_write_allowed": False,
                }
                version_id = "CV_" + canonical_hash(version_payload)[:24].upper()
                version = CandidateVersion(
                    version_id=version_id,
                    parent_version_id=None,
                    **{
                        **version_payload,
                        "decision": decision,
                        "created_at": correction.reviewed_at,
                    },
                )
                self.connection.execute(
                    "INSERT INTO candidate_versions(version_id,review_id,payload_json,created_at) VALUES (?,?,?,?)",
                    (version.version_id, correction.review_id, self._json(version), now.isoformat()),
                )
            self.connection.execute("COMMIT")
            return version
        except Exception:
            self.connection.execute("ROLLBACK")
            raise

    def close(self) -> None:
        self.connection.close()

    def __enter__(self) -> "ReviewStore":
        return self

    def __exit__(self, exc_type, exc, traceback) -> None:
        self.close()
