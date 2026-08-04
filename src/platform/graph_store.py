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
                    created_at TEXT NOT NULL,
                    UNIQUE(review_item_id, review_version)
                );
                CREATE INDEX IF NOT EXISTS idx_graph_publications_created
                    ON graph_publications(created_at DESC);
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
            "created_at": row["created_at"],
        }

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
            connection.execute(
                """
                INSERT INTO graph_publications
                    (publication_id, review_item_id, review_version, payload_json,
                     remote_status, remote_detail_json, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    publication_id,
                    review_item_id,
                    int(review_version),
                    serialized,
                    remote_status,
                    remote_serialized,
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
