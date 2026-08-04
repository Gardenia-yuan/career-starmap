"""SQLite persistence for completed seven-layer workflow runs."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from pathlib import Path
from typing import Any


class PipelineRunNotFound(KeyError):
    pass


class PipelineRunStore:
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
                CREATE TABLE IF NOT EXISTS pipeline_runs (
                    run_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    data_scope TEXT NOT NULL,
                    source_count INTEGER NOT NULL,
                    normalized_count INTEGER NOT NULL,
                    result_json TEXT NOT NULL,
                    started_at TEXT NOT NULL,
                    completed_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_pipeline_runs_completed
                    ON pipeline_runs(completed_at DESC);
                """
            )

    @staticmethod
    def _decode(row: sqlite3.Row, *, include_result: bool) -> dict[str, Any]:
        value = {
            "run_id": row["run_id"],
            "status": row["status"],
            "data_scope": row["data_scope"],
            "source_count": row["source_count"],
            "normalized_count": row["normalized_count"],
            "started_at": row["started_at"],
            "completed_at": row["completed_at"],
        }
        if include_result:
            value["result"] = json.loads(row["result_json"])
        return value

    def save(self, result: Mapping[str, Any]) -> dict[str, Any]:
        run_id = str(result.get("run_id") or "").strip()
        if not run_id:
            raise ValueError("pipeline result requires run_id")
        serialized = json.dumps(dict(result), ensure_ascii=False, sort_keys=True)
        source_count = len((result.get("source") or {}).get("records") or [])
        normalized_count = len((result.get("extraction") or {}).get("records") or [])
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO pipeline_runs
                    (run_id, status, data_scope, source_count, normalized_count,
                     result_json, started_at, completed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(run_id) DO UPDATE SET
                    status=excluded.status,
                    result_json=excluded.result_json,
                    completed_at=excluded.completed_at
                """,
                (
                    run_id,
                    str(result.get("status") or "completed"),
                    str(result.get("data_scope") or "unknown"),
                    source_count,
                    normalized_count,
                    serialized,
                    str(result.get("started_at") or ""),
                    str(result.get("completed_at") or ""),
                ),
            )
        return self.get(run_id, include_result=False)

    def get(self, run_id: str, *, include_result: bool = True) -> dict[str, Any]:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM pipeline_runs WHERE run_id = ?", (run_id,)
            ).fetchone()
        if row is None:
            raise PipelineRunNotFound(run_id)
        return self._decode(row, include_result=include_result)

    def list(self, *, limit: int = 20) -> list[dict[str, Any]]:
        with self._connection() as connection:
            rows = connection.execute(
                "SELECT * FROM pipeline_runs ORDER BY completed_at DESC LIMIT ?",
                (max(1, min(int(limit), 100)),),
            ).fetchall()
        return [self._decode(row, include_result=False) for row in rows]

    def stats(self) -> dict[str, Any]:
        with self._connection() as connection:
            row = connection.execute(
                """
                SELECT COUNT(*) AS total,
                       COALESCE(SUM(source_count), 0) AS source_count,
                       COALESCE(SUM(normalized_count), 0) AS normalized_count,
                       MAX(completed_at) AS latest_completed_at
                FROM pipeline_runs
                """
            ).fetchone()
        return {
            "total_runs": int(row["total"]),
            "source_records_processed": int(row["source_count"]),
            "normalized_records_processed": int(row["normalized_count"]),
            "latest_completed_at": row["latest_completed_at"],
        }
