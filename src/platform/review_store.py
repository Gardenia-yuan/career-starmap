"""Versioned human review workflow for job definitions and ability changes."""

from __future__ import annotations

import json
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Mapping


ITEM_TYPES = {"job_definition", "ability_change"}
STATUSES = {"draft", "pending", "approved", "rejected"}


class ReviewConflict(RuntimeError):
    pass


class ReviewNotFound(KeyError):
    pass


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class ReviewStore:
    def __init__(self, database_path: str | Path) -> None:
        self.database_path = Path(database_path)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path)
        connection.row_factory = sqlite3.Row
        return connection

    @contextmanager
    def _connection(self) -> Iterator[sqlite3.Connection]:
        connection = self._connect()
        try:
            with connection:
                yield connection
        finally:
            connection.close()

    def _initialize(self) -> None:
        with self._connection() as connection:
            connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS review_items (
                    item_id TEXT PRIMARY KEY,
                    item_type TEXT NOT NULL,
                    status TEXT NOT NULL,
                    version INTEGER NOT NULL,
                    payload_json TEXT NOT NULL,
                    reviewer_note TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS review_audit (
                    audit_id INTEGER PRIMARY KEY AUTOINCREMENT,
                    item_id TEXT NOT NULL,
                    from_status TEXT,
                    to_status TEXT NOT NULL,
                    from_version INTEGER,
                    to_version INTEGER NOT NULL,
                    reviewer_note TEXT NOT NULL,
                    payload_json TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_review_items_type_status
                    ON review_items(item_type, status);
                CREATE INDEX IF NOT EXISTS idx_review_audit_item
                    ON review_audit(item_id, audit_id);
                """
            )

    @staticmethod
    def _row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "item_id": row["item_id"],
            "item_type": row["item_type"],
            "status": row["status"],
            "version": row["version"],
            "payload": json.loads(row["payload_json"]),
            "reviewer_note": row["reviewer_note"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def create(
        self,
        *,
        item_type: str,
        payload: Mapping[str, Any],
        status: str = "pending",
        reviewer_note: str = "",
    ) -> dict[str, Any]:
        if item_type not in ITEM_TYPES:
            raise ValueError(f"unsupported review item_type: {item_type}")
        if status not in STATUSES:
            raise ValueError(f"unsupported review status: {status}")
        item_id = f"review_{uuid.uuid4().hex}"
        timestamp = _now()
        serialized = json.dumps(dict(payload), ensure_ascii=False, sort_keys=True)
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO review_items
                    (item_id, item_type, status, version, payload_json,
                     reviewer_note, created_at, updated_at)
                VALUES (?, ?, ?, 1, ?, ?, ?, ?)
                """,
                (item_id, item_type, status, serialized, reviewer_note, timestamp, timestamp),
            )
            connection.execute(
                """
                INSERT INTO review_audit
                    (item_id, from_status, to_status, from_version, to_version,
                     reviewer_note, payload_json, created_at)
                VALUES (?, NULL, ?, NULL, 1, ?, ?, ?)
                """,
                (item_id, status, reviewer_note, serialized, timestamp),
            )
        return self.get(item_id)

    def get(self, item_id: str) -> dict[str, Any]:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM review_items WHERE item_id = ?", (item_id,)
            ).fetchone()
        if row is None:
            raise ReviewNotFound(item_id)
        return self._row(row)

    def list(
        self,
        *,
        item_type: str | None = None,
        status: str | None = None,
        limit: int = 100,
    ) -> list[dict[str, Any]]:
        if item_type is not None and item_type not in ITEM_TYPES:
            raise ValueError(f"unsupported review item_type: {item_type}")
        if status is not None and status not in STATUSES:
            raise ValueError(f"unsupported review status: {status}")
        clauses: list[str] = []
        parameters: list[Any] = []
        if item_type:
            clauses.append("item_type = ?")
            parameters.append(item_type)
        if status:
            clauses.append("status = ?")
            parameters.append(status)
        where = " WHERE " + " AND ".join(clauses) if clauses else ""
        parameters.append(max(1, min(int(limit), 500)))
        with self._connection() as connection:
            rows = connection.execute(
                f"SELECT * FROM review_items{where} ORDER BY updated_at DESC LIMIT ?",
                parameters,
            ).fetchall()
        return [self._row(row) for row in rows]

    def revise(
        self,
        item_id: str,
        *,
        expected_version: int,
        status: str,
        reviewer_note: str,
        payload_patch: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        if status not in STATUSES:
            raise ValueError(f"unsupported review status: {status}")
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            row = connection.execute(
                "SELECT * FROM review_items WHERE item_id = ?", (item_id,)
            ).fetchone()
            if row is None:
                raise ReviewNotFound(item_id)
            if int(row["version"]) != int(expected_version):
                raise ReviewConflict(
                    f"version conflict: expected={expected_version} actual={row['version']}"
                )
            payload = json.loads(row["payload_json"])
            if payload_patch:
                payload.update(dict(payload_patch))
            serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True)
            new_version = int(row["version"]) + 1
            timestamp = _now()
            connection.execute(
                """
                UPDATE review_items
                SET status = ?, version = ?, payload_json = ?, reviewer_note = ?, updated_at = ?
                WHERE item_id = ?
                """,
                (status, new_version, serialized, reviewer_note, timestamp, item_id),
            )
            connection.execute(
                """
                INSERT INTO review_audit
                    (item_id, from_status, to_status, from_version, to_version,
                     reviewer_note, payload_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    item_id,
                    row["status"],
                    status,
                    row["version"],
                    new_version,
                    reviewer_note,
                    serialized,
                    timestamp,
                ),
            )
        return self.get(item_id)

    def audit(self, item_id: str) -> list[dict[str, Any]]:
        self.get(item_id)
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT * FROM review_audit WHERE item_id = ? ORDER BY audit_id",
                (item_id,),
            ).fetchall()
        return [
            {
                "audit_id": row["audit_id"],
                "item_id": row["item_id"],
                "from_status": row["from_status"],
                "to_status": row["to_status"],
                "from_version": row["from_version"],
                "to_version": row["to_version"],
                "reviewer_note": row["reviewer_note"],
                "payload": json.loads(row["payload_json"]),
                "created_at": row["created_at"],
            }
            for row in rows
        ]
