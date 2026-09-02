"""Persistent, idempotent storage for automatic Source Hub cleaning results."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

TERMINAL_INGESTION_STATUSES = {"processed", "rejected", "dead_letter", "ignored"}
MAX_NORMALIZED_RECORD_BYTES = 5_000_000


def _now() -> str:
    return datetime.now(UTC).isoformat()


def _json_payload(value: Mapping[str, Any]) -> str:
    serialized = json.dumps(dict(value), ensure_ascii=False, sort_keys=True)
    if len(serialized.encode("utf-8")) > MAX_NORMALIZED_RECORD_BYTES:
        raise ValueError("normalized JD record exceeds 5000000 bytes")
    return serialized


class NormalizedJDStore:
    """SQLite store shared by the platform API and one cleaning consumer."""

    def __init__(self, database_path: str | Path) -> None:
        self.database_path = Path(database_path)
        self.database_path.parent.mkdir(parents=True, exist_ok=True)
        self._initialize()

    def _connect(self) -> sqlite3.Connection:
        connection = sqlite3.connect(self.database_path, timeout=30)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA busy_timeout = 30000")
        connection.execute("PRAGMA journal_mode = WAL")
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
                CREATE TABLE IF NOT EXISTS normalized_jds (
                    raw_job_version_id TEXT PRIMARY KEY,
                    raw_job_id TEXT NOT NULL,
                    normalized_jd_id TEXT NOT NULL,
                    source_name TEXT,
                    source_record_hash TEXT,
                    record_json TEXT NOT NULL,
                    processed_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_normalized_jds_native_id
                    ON normalized_jds(normalized_jd_id);
                CREATE INDEX IF NOT EXISTS idx_normalized_jds_source
                    ON normalized_jds(source_name, processed_at);

                CREATE TABLE IF NOT EXISTS ingestion_events (
                    outbox_event_id TEXT PRIMARY KEY,
                    redis_message_id TEXT,
                    raw_job_version_id TEXT,
                    raw_job_id TEXT,
                    source_name TEXT,
                    status TEXT NOT NULL,
                    attempt_count INTEGER NOT NULL DEFAULT 0,
                    normalized_jd_id TEXT,
                    error_message TEXT,
                    created_at TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                );
                CREATE INDEX IF NOT EXISTS idx_ingestion_events_status
                    ON ingestion_events(status, updated_at);

                CREATE TABLE IF NOT EXISTS consumer_heartbeat (
                    consumer_name TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL,
                    last_message_id TEXT,
                    last_error TEXT
                );
                """
            )

    def event(self, outbox_event_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT * FROM ingestion_events WHERE outbox_event_id = ?",
                (outbox_event_id,),
            ).fetchone()
        return dict(row) if row is not None else None

    def is_terminal(self, outbox_event_id: str) -> bool:
        event = self.event(outbox_event_id)
        return bool(event and event["status"] in TERMINAL_INGESTION_STATUSES)

    def record_success(
        self,
        *,
        outbox_event_id: str,
        redis_message_id: str,
        raw_job_version_id: str,
        raw_job_id: str,
        source_name: str | None,
        record: Mapping[str, Any],
    ) -> None:
        timestamp = _now()
        serialized = _json_payload(record)
        normalized_jd_id = str(
            record.get("jd_id") or record.get("normalized_jd_id") or ""
        )
        if not normalized_jd_id:
            raise ValueError("normalized JD record is missing jd_id")
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            connection.execute(
                """
                INSERT INTO normalized_jds (
                    raw_job_version_id, raw_job_id, normalized_jd_id, source_name,
                    source_record_hash, record_json, processed_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(raw_job_version_id) DO UPDATE SET
                    raw_job_id = excluded.raw_job_id,
                    normalized_jd_id = excluded.normalized_jd_id,
                    source_name = excluded.source_name,
                    source_record_hash = excluded.source_record_hash,
                    record_json = excluded.record_json,
                    updated_at = excluded.updated_at
                """,
                (
                    raw_job_version_id,
                    raw_job_id,
                    normalized_jd_id,
                    source_name,
                    record.get("source_record_hash"),
                    serialized,
                    timestamp,
                    timestamp,
                ),
            )
            self._upsert_event(
                connection,
                outbox_event_id=outbox_event_id,
                redis_message_id=redis_message_id,
                raw_job_version_id=raw_job_version_id,
                raw_job_id=raw_job_id,
                source_name=source_name,
                status="processed",
                normalized_jd_id=normalized_jd_id,
                error_message=None,
                increment_attempt=False,
                timestamp=timestamp,
            )

    def upsert_normalized(
        self,
        *,
        raw_job_version_id: str,
        raw_job_id: str,
        source_name: str | None,
        record: Mapping[str, Any],
    ) -> dict[str, bool]:
        """Import a normalized record without inventing an ingestion event."""
        if not raw_job_version_id.strip() or not raw_job_id.strip():
            raise ValueError("normalized JD import requires persisted source lineage")
        timestamp = _now()
        serialized = _json_payload(record)
        normalized_jd_id = str(
            record.get("jd_id") or record.get("normalized_jd_id") or ""
        ).strip()
        if not normalized_jd_id:
            raise ValueError("normalized JD record is missing jd_id")
        with self._connection() as connection:
            connection.execute("BEGIN IMMEDIATE")
            existing = connection.execute(
                """
                SELECT record_json FROM normalized_jds
                WHERE raw_job_version_id = ?
                """,
                (raw_job_version_id,),
            ).fetchone()
            created = existing is None
            changed = created or str(existing["record_json"]) != serialized
            connection.execute(
                """
                INSERT INTO normalized_jds (
                    raw_job_version_id, raw_job_id, normalized_jd_id, source_name,
                    source_record_hash, record_json, processed_at, updated_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(raw_job_version_id) DO UPDATE SET
                    raw_job_id = excluded.raw_job_id,
                    normalized_jd_id = excluded.normalized_jd_id,
                    source_name = excluded.source_name,
                    source_record_hash = excluded.source_record_hash,
                    record_json = excluded.record_json,
                    updated_at = excluded.updated_at
                """,
                (
                    raw_job_version_id,
                    raw_job_id,
                    normalized_jd_id,
                    source_name,
                    record.get("source_record_hash"),
                    serialized,
                    timestamp,
                    timestamp,
                ),
            )
        return {"created": created, "changed": changed}

    def record_terminal(
        self,
        *,
        outbox_event_id: str,
        redis_message_id: str,
        raw_job_version_id: str | None,
        raw_job_id: str | None,
        source_name: str | None,
        status: str,
        reason: str | None = None,
    ) -> None:
        if status not in {"rejected", "dead_letter", "ignored"}:
            raise ValueError(f"invalid terminal ingestion status: {status}")
        timestamp = _now()
        with self._connection() as connection:
            self._upsert_event(
                connection,
                outbox_event_id=outbox_event_id,
                redis_message_id=redis_message_id,
                raw_job_version_id=raw_job_version_id,
                raw_job_id=raw_job_id,
                source_name=source_name,
                status=status,
                normalized_jd_id=None,
                error_message=(reason or "")[:2000] or None,
                increment_attempt=False,
                timestamp=timestamp,
            )

    def record_failure(
        self,
        *,
        outbox_event_id: str,
        redis_message_id: str,
        raw_job_version_id: str | None,
        raw_job_id: str | None,
        source_name: str | None,
        error_message: str,
    ) -> int:
        timestamp = _now()
        with self._connection() as connection:
            self._upsert_event(
                connection,
                outbox_event_id=outbox_event_id,
                redis_message_id=redis_message_id,
                raw_job_version_id=raw_job_version_id,
                raw_job_id=raw_job_id,
                source_name=source_name,
                status="retrying",
                normalized_jd_id=None,
                error_message=error_message[:2000],
                increment_attempt=True,
                timestamp=timestamp,
            )
            row = connection.execute(
                "SELECT attempt_count FROM ingestion_events WHERE outbox_event_id = ?",
                (outbox_event_id,),
            ).fetchone()
        return int(row["attempt_count"] if row else 1)

    @staticmethod
    def _upsert_event(
        connection: sqlite3.Connection,
        *,
        outbox_event_id: str,
        redis_message_id: str,
        raw_job_version_id: str | None,
        raw_job_id: str | None,
        source_name: str | None,
        status: str,
        normalized_jd_id: str | None,
        error_message: str | None,
        increment_attempt: bool,
        timestamp: str,
    ) -> None:
        attempt = 1 if increment_attempt else 0
        connection.execute(
            """
            INSERT INTO ingestion_events (
                outbox_event_id, redis_message_id, raw_job_version_id, raw_job_id,
                source_name, status, attempt_count, normalized_jd_id,
                error_message, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(outbox_event_id) DO UPDATE SET
                redis_message_id = excluded.redis_message_id,
                raw_job_version_id = COALESCE(
                    excluded.raw_job_version_id, raw_job_version_id
                ),
                raw_job_id = COALESCE(excluded.raw_job_id, raw_job_id),
                source_name = COALESCE(excluded.source_name, source_name),
                status = excluded.status,
                attempt_count = ingestion_events.attempt_count + ?,
                normalized_jd_id = COALESCE(
                    excluded.normalized_jd_id, normalized_jd_id
                ),
                error_message = excluded.error_message,
                updated_at = excluded.updated_at
            """,
            (
                outbox_event_id,
                redis_message_id,
                raw_job_version_id,
                raw_job_id,
                source_name,
                status,
                attempt,
                normalized_jd_id,
                error_message,
                timestamp,
                timestamp,
                attempt,
            ),
        )

    def heartbeat(
        self,
        consumer_name: str,
        *,
        status: str,
        last_message_id: str | None = None,
        last_error: str | None = None,
    ) -> None:
        with self._connection() as connection:
            connection.execute(
                """
                INSERT INTO consumer_heartbeat (
                    consumer_name, status, last_seen_at, last_message_id, last_error
                ) VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(consumer_name) DO UPDATE SET
                    status = excluded.status,
                    last_seen_at = excluded.last_seen_at,
                    last_message_id = COALESCE(
                        excluded.last_message_id, last_message_id
                    ),
                    last_error = excluded.last_error
                """,
                (
                    consumer_name,
                    status,
                    _now(),
                    last_message_id,
                    (last_error or "")[:2000] or None,
                ),
            )

    def get_normalized(self, raw_job_version_id: str) -> dict[str, Any] | None:
        with self._connection() as connection:
            row = connection.execute(
                "SELECT record_json FROM normalized_jds WHERE raw_job_version_id = ?",
                (raw_job_version_id,),
            ).fetchone()
        return json.loads(row["record_json"]) if row is not None else None

    def list_normalized(
        self,
        *,
        offset: int = 0,
        limit: int = 50,
        source_name: str | None = None,
    ) -> dict[str, Any]:
        safe_offset = max(0, int(offset))
        safe_limit = max(1, min(int(limit), 500))
        clause = " WHERE source_name = ?" if source_name else ""
        parameters: list[Any] = [source_name] if source_name else []
        with self._connection() as connection:
            total = int(
                connection.execute(
                    f"SELECT COUNT(*) FROM normalized_jds{clause}", parameters
                ).fetchone()[0]
            )
            rows = connection.execute(
                f"""
                SELECT raw_job_version_id, raw_job_id, normalized_jd_id,
                       source_name, processed_at, updated_at, record_json
                FROM normalized_jds{clause}
                ORDER BY updated_at DESC LIMIT ? OFFSET ?
                """,
                [*parameters, safe_limit, safe_offset],
            ).fetchall()
        return {
            "items": [
                {
                    "raw_job_version_id": row["raw_job_version_id"],
                    "raw_job_id": row["raw_job_id"],
                    "normalized_jd_id": row["normalized_jd_id"],
                    "source_name": row["source_name"],
                    "processed_at": row["processed_at"],
                    "updated_at": row["updated_at"],
                    "record": json.loads(row["record_json"]),
                }
                for row in rows
            ],
            "offset": safe_offset,
            "limit": safe_limit,
            "total": total,
        }

    def list_all_records(self, *, page_size: int = 500) -> list[dict[str, Any]]:
        """Return every normalized JD from one paged, read-consistent snapshot."""
        safe_page_size = max(1, min(int(page_size), 500))
        offset = 0
        records: list[dict[str, Any]] = []
        with self._connection() as connection:
            connection.execute("BEGIN")
            total = int(
                connection.execute("SELECT COUNT(*) FROM normalized_jds").fetchone()[0]
            )
            while offset < total:
                rows = connection.execute(
                    """
                    SELECT record_json FROM normalized_jds
                    ORDER BY raw_job_version_id ASC LIMIT ? OFFSET ?
                    """,
                    (safe_page_size, offset),
                ).fetchall()
                if not rows:
                    break
                records.extend(json.loads(row["record_json"]) for row in rows)
                offset += len(rows)
        return records

    def list_events(
        self,
        *,
        offset: int = 0,
        limit: int = 50,
        problem_only: bool = False,
    ) -> dict[str, Any]:
        safe_offset = max(0, int(offset))
        safe_limit = max(1, min(int(limit), 500))
        clause = (
            " WHERE status IN ('retrying', 'dead_letter', 'rejected')"
            if problem_only
            else ""
        )
        with self._connection() as connection:
            total = int(
                connection.execute(
                    f"SELECT COUNT(*) FROM ingestion_events{clause}"
                ).fetchone()[0]
            )
            rows = connection.execute(
                f"""
                SELECT outbox_event_id, redis_message_id, raw_job_version_id,
                       raw_job_id, source_name, status, attempt_count,
                       normalized_jd_id, error_message, created_at, updated_at
                FROM ingestion_events{clause}
                ORDER BY updated_at DESC LIMIT ? OFFSET ?
                """,
                (safe_limit, safe_offset),
            ).fetchall()
        return {
            "items": [dict(row) for row in rows],
            "offset": safe_offset,
            "limit": safe_limit,
            "total": total,
        }

    def stats(self) -> dict[str, Any]:
        with self._connection() as connection:
            normalized = int(
                connection.execute("SELECT COUNT(*) FROM normalized_jds").fetchone()[0]
            )
            status_rows = connection.execute(
                "SELECT status, COUNT(*) AS count FROM ingestion_events GROUP BY status"
            ).fetchall()
            source_rows = connection.execute(
                """
                SELECT source_name, COUNT(*) AS count
                FROM normalized_jds
                GROUP BY source_name
                """
            ).fetchall()
            heartbeat_rows = connection.execute(
                "SELECT * FROM consumer_heartbeat ORDER BY consumer_name"
            ).fetchall()
        return {
            "normalized_jds": normalized,
            "events_by_status": {
                str(row["status"]): int(row["count"]) for row in status_rows
            },
            "records_by_source": {
                str(row["source_name"] or "unknown"): int(row["count"])
                for row in source_rows
            },
            "consumers": [dict(row) for row in heartbeat_rows],
        }
