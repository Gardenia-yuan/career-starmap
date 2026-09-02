"""Auditable local graph publication store with idempotent merge semantics."""

from __future__ import annotations

import json
import sqlite3
import uuid
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.integration.knowledge_graph_adapter import merge_graph_payloads


class GraphPublicationStore:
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
                CREATE TABLE IF NOT EXISTS graph_publications (
                    publication_id TEXT PRIMARY KEY,
                    review_item_id TEXT NOT NULL,
                    review_version INTEGER NOT NULL,
                    payload_json TEXT NOT NULL,
                    remote_status TEXT NOT NULL,
                    remote_detail_json TEXT NOT NULL,
                    attempt_count INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL DEFAULT '',
                    UNIQUE(review_item_id, review_version)
                );
                CREATE INDEX IF NOT EXISTS idx_graph_publications_created
                    ON graph_publications(created_at DESC);
                """
            )
            columns = {
                str(row["name"])
                for row in connection.execute(
                    "PRAGMA table_info(graph_publications)"
                ).fetchall()
            }
            if "attempt_count" not in columns:
                connection.execute(
                    "ALTER TABLE graph_publications "
                    "ADD COLUMN attempt_count INTEGER NOT NULL DEFAULT 0"
                )
            if "updated_at" not in columns:
                connection.execute(
                    "ALTER TABLE graph_publications "
                    "ADD COLUMN updated_at TEXT NOT NULL DEFAULT ''"
                )
            connection.execute(
                """
                UPDATE graph_publications
                SET attempt_count = 1
                WHERE attempt_count = 0 AND remote_status IN ('imported', 'failed')
                """
            )
            connection.execute(
                """
                UPDATE graph_publications
                SET updated_at = created_at
                WHERE updated_at = ''
                """
            )

    @staticmethod
    def _validate_payload(payload: Mapping[str, Any]) -> dict[str, Any]:
        if str(payload.get("schema_version") or "") != "1.0":
            raise ValueError("graph payload schema_version must be 1.0")
        nodes = payload.get("nodes")
        relationships = payload.get("relationships")
        if not isinstance(nodes, list) or not isinstance(relationships, list):
            raise ValueError("graph payload requires nodes and relationships lists")
        if len(nodes) > 20_000 or len(relationships) > 50_000:
            raise ValueError("graph payload exceeds local publication limit")
        return dict(payload)

    @staticmethod
    def _row(row: sqlite3.Row) -> dict[str, Any]:
        return {
            "publication_id": row["publication_id"],
            "review_item_id": row["review_item_id"],
            "review_version": row["review_version"],
            "graph_payload": json.loads(row["payload_json"]),
            "remote_status": row["remote_status"],
            "remote_detail": json.loads(row["remote_detail_json"]),
            "attempt_count": row["attempt_count"],
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
        }

    def reserve(
        self,
        *,
        review_item_id: str,
        review_version: int,
        graph_payload: Mapping[str, Any],
        remote_enabled: bool,
    ) -> dict[str, Any]:
        """Atomically reserve one remote attempt before any remote side effect."""
        payload = self._validate_payload(graph_payload)
        serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                """
                SELECT * FROM graph_publications
                WHERE review_item_id = ? AND review_version = ?
                """,
                (review_item_id, int(review_version)),
            ).fetchone()
            created = False
            remote_reserved = False
            if existing is None:
                publication_id = f"publication_{uuid.uuid4().hex}"
                timestamp = datetime.now(UTC).isoformat()
                remote_status = "pending" if remote_enabled else "not_configured"
                attempt_count = 1 if remote_enabled else 0
                detail = {"state": "reserved"} if remote_enabled else {}
                connection.execute(
                    """
                    INSERT INTO graph_publications
                        (publication_id, review_item_id, review_version, payload_json,
                         remote_status, remote_detail_json, attempt_count,
                         created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        publication_id,
                        review_item_id,
                        int(review_version),
                        serialized,
                        remote_status,
                        json.dumps(detail, ensure_ascii=False, sort_keys=True),
                        attempt_count,
                        timestamp,
                        timestamp,
                    ),
                )
                created = True
                remote_reserved = remote_enabled
            else:
                publication_id = str(existing["publication_id"])
                if str(existing["payload_json"]) != serialized:
                    raise ValueError(
                        "publication payload changed without a new review version"
                    )
                if remote_enabled and existing["remote_status"] in {
                    "failed",
                    "not_configured",
                }:
                    timestamp = datetime.now(UTC).isoformat()
                    connection.execute(
                        """
                        UPDATE graph_publications
                        SET remote_status = 'pending',
                            remote_detail_json = ?,
                            attempt_count = attempt_count + 1,
                            updated_at = ?
                        WHERE publication_id = ?
                        """,
                        (
                            json.dumps(
                                {"state": "reserved"},
                                ensure_ascii=False,
                                sort_keys=True,
                            ),
                            timestamp,
                            publication_id,
                        ),
                    )
                    remote_reserved = True
            row = connection.execute(
                "SELECT * FROM graph_publications WHERE publication_id = ?",
                (publication_id,),
            ).fetchone()
        value = self._row(row)
        value["created"] = created
        value["remote_reserved"] = remote_reserved
        return value

    def complete_remote(
        self,
        *,
        publication_id: str,
        remote_status: str,
        remote_detail: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        if remote_status not in {"imported", "failed"}:
            raise ValueError(f"unsupported remote publication status: {remote_status}")
        remote_serialized = json.dumps(
            dict(remote_detail or {}), ensure_ascii=False, sort_keys=True
        )
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """
                UPDATE graph_publications
                SET remote_status = ?, remote_detail_json = ?, updated_at = ?
                WHERE publication_id = ? AND remote_status = 'pending'
                """,
                (
                    remote_status,
                    remote_serialized,
                    datetime.now(UTC).isoformat(),
                    publication_id,
                ),
            )
            row = connection.execute(
                "SELECT * FROM graph_publications WHERE publication_id = ?",
                (publication_id,),
            ).fetchone()
        if row is None:
            raise KeyError(publication_id)
        value = self._row(row)
        value["created"] = False
        value["remote_reserved"] = False
        return value

    def reserve_direct(
        self,
        *,
        source_record_id: str,
        graph_payload: Mapping[str, Any],
        remote_enabled: bool,
    ) -> dict[str, Any]:
        """Upsert one mutable source snapshot without changing review publications."""
        payload = self._validate_payload(graph_payload)
        serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        review_item_id = f"normalized-jd:{source_record_id}"
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                """
                SELECT * FROM graph_publications
                WHERE review_item_id = ? AND review_version = 1
                """,
                (review_item_id,),
            ).fetchone()
            if existing is None:
                publication_id = f"publication_{uuid.uuid4().hex}"
                timestamp = datetime.now(UTC).isoformat()
                remote_status = "pending" if remote_enabled else "not_configured"
                remote_reserved = remote_enabled
                connection.execute(
                    """
                    INSERT INTO graph_publications
                        (publication_id, review_item_id, review_version, payload_json,
                         remote_status, remote_detail_json, attempt_count,
                         created_at, updated_at)
                    VALUES (?, ?, 1, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        publication_id,
                        review_item_id,
                        serialized,
                        remote_status,
                        json.dumps(
                            {"state": "reserved"} if remote_enabled else {},
                            ensure_ascii=False,
                            sort_keys=True,
                        ),
                        1 if remote_enabled else 0,
                        timestamp,
                        timestamp,
                    ),
                )
                created = True
                payload_updated = False
            else:
                publication_id = str(existing["publication_id"])
                changed = str(existing["payload_json"]) != serialized
                if changed and existing["remote_status"] == "pending":
                    raise ValueError("direct graph snapshot update is already pending")
                retry_remote = remote_enabled and existing["remote_status"] in {
                    "failed",
                    "not_configured",
                }
                remote_reserved = bool(changed and remote_enabled) or retry_remote
                remote_status = (
                    "pending"
                    if remote_reserved
                    else "not_configured"
                    if changed
                    else str(existing["remote_status"])
                )
                timestamp = datetime.now(UTC).isoformat()
                if changed or remote_reserved:
                    connection.execute(
                        """
                        UPDATE graph_publications
                        SET payload_json = ?, remote_status = ?,
                            remote_detail_json = ?,
                            attempt_count = attempt_count + ?, updated_at = ?
                        WHERE publication_id = ?
                        """,
                        (
                            serialized,
                            remote_status,
                            json.dumps(
                                {"state": "reserved"} if remote_reserved else {},
                                ensure_ascii=False,
                                sort_keys=True,
                            ),
                            1 if remote_reserved else 0,
                            timestamp,
                            publication_id,
                        ),
                    )
                created = False
                payload_updated = changed
            row = connection.execute(
                "SELECT * FROM graph_publications WHERE publication_id = ?",
                (publication_id,),
            ).fetchone()
        value = self._row(row)
        value["created"] = created
        value["payload_updated"] = payload_updated
        value["remote_reserved"] = remote_reserved
        return value

    def get(self, *, review_item_id: str, review_version: int) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute(
                """
                SELECT * FROM graph_publications
                WHERE review_item_id = ? AND review_version = ?
                """,
                (review_item_id, int(review_version)),
            ).fetchone()
        if row is None:
            return None
        value = self._row(row)
        value["created"] = False
        value["remote_reserved"] = False
        return value

    def publish(
        self,
        *,
        review_item_id: str,
        review_version: int,
        graph_payload: Mapping[str, Any],
        remote_status: str = "not_configured",
        remote_detail: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        payload = self._validate_payload(graph_payload)
        serialized = json.dumps(payload, ensure_ascii=False, sort_keys=True)
        remote_serialized = json.dumps(
            dict(remote_detail or {}), ensure_ascii=False, sort_keys=True
        )
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                """
                SELECT * FROM graph_publications
                WHERE review_item_id = ? AND review_version = ?
                """,
                (review_item_id, int(review_version)),
            ).fetchone()
            if existing is not None:
                value = self._row(existing)
                value["created"] = False
                return value
            publication_id = f"publication_{uuid.uuid4().hex}"
            created_at = datetime.now(UTC).isoformat()
            attempt_count = 1 if remote_status in {"imported", "failed"} else 0
            connection.execute(
                """
                INSERT INTO graph_publications
                    (publication_id, review_item_id, review_version, payload_json,
                     remote_status, remote_detail_json, attempt_count,
                     created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    publication_id,
                    review_item_id,
                    int(review_version),
                    serialized,
                    remote_status,
                    remote_serialized,
                    attempt_count,
                    created_at,
                    created_at,
                ),
            )
            row = connection.execute(
                "SELECT * FROM graph_publications WHERE publication_id = ?",
                (publication_id,),
            ).fetchone()
        value = self._row(row)
        value["created"] = True
        return value

    def merged_graph(self) -> dict[str, Any]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT payload_json FROM graph_publications ORDER BY created_at"
            ).fetchall()
        payload = merge_graph_payloads(
            json.loads(row["payload_json"]) for row in rows
        )
        payload["publication_count"] = len(rows)
        return payload

    def list(self, *, limit: int = 50) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT * FROM graph_publications ORDER BY created_at DESC LIMIT ?",
                (max(1, min(int(limit), 200)),),
            ).fetchall()
        return [self._row(row) for row in rows]

    def stats(self) -> dict[str, Any]:
        graph = self.merged_graph()
        return {
            "publication_count": graph["publication_count"],
            "node_count": len(graph["nodes"]),
            "relationship_count": len(graph["relationships"]),
        }
