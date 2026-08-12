"""Deterministic, scope-aware cache for read-only governance tools."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Mapping

from ..evidence.bundle_builder import canonical_hash
from ..schemas import DatasetRole, ToolCall, ToolObservation, ToolStatus


class ToolCache:
    """A small JSONL cache whose keys include every isolation boundary."""

    def __init__(self, path: Path | None = None) -> None:
        self.path = path
        self._rows: dict[str, ToolObservation] = {}
        if path is not None and path.is_file():
            with path.open("r", encoding="utf-8-sig") as handle:
                for line in handle:
                    if not line.strip():
                        continue
                    value = json.loads(line)
                    self._rows[str(value["cache_key"])] = ToolObservation.model_validate(
                        value["observation"]
                    )

    @staticmethod
    def make_key(call: ToolCall, dataset_role: DatasetRole) -> str:
        return canonical_hash({
            "tool_name": call.tool_name,
            "tool_version": call.tool_version,
            "subject_id": call.subject_id,
            "bundle_hash": call.bundle_hash,
            "evidence_scope_hash": call.evidence_scope_hash,
            "arguments": call.arguments,
            "dataset_role": dataset_role.value,
            "workflow_version": call.workflow_version,
            "schema_version": call.schema_version,
        })

    def get(self, cache_key: str, call: ToolCall) -> ToolObservation | None:
        cached = self._rows.get(cache_key)
        if cached is None:
            return None
        return cached.model_copy(update={
            "call_id": call.call_id,
            "tool_name": call.tool_name,
            "cache_hit": True,
        })

    def put(self, cache_key: str, observation: ToolObservation) -> None:
        if observation.status not in {
            ToolStatus.OK,
            ToolStatus.NOT_FOUND,
            ToolStatus.UNAVAILABLE,
        }:
            return
        stored = observation.model_copy(update={"cache_hit": False})
        self._rows[cache_key] = stored
        if self.path is None:
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        row: Mapping[str, Any] = {
            "cache_key": cache_key,
            "observation": stored.model_dump(mode="json"),
        }
        with self.path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")

