"""Stable cross-module lineage without replacing any module's native IDs."""

from __future__ import annotations

import hashlib
from dataclasses import asdict, dataclass, replace
from typing import Any, Mapping


def _value(source: Any, key: str) -> Any:
    if isinstance(source, Mapping):
        return source.get(key)
    return getattr(source, key, None)


def stable_lineage_id(prefix: str, *parts: Any) -> str:
    material = "|".join(str(part or "").strip() for part in parts)
    digest = hashlib.sha256(material.encode("utf-8")).hexdigest()[:20]
    return f"{prefix}_{digest}"


@dataclass(frozen=True)
class LineageCrosswalk:
    """Crosswalk carried beside records while native module IDs stay intact."""

    schema_version: str = "1.0"
    raw_job_id: str | None = None
    raw_job_version_id: str | None = None
    source_identity_hash: str | None = None
    source_content_hash: str | None = None
    normalized_jd_id: str | None = None
    evidence_id: str | None = None
    graph_job_key: str | None = None

    @classmethod
    def from_source_hub(
        cls,
        candidate: Any,
        persisted: Any | None = None,
    ) -> "LineageCrosswalk":
        identity_hash = _value(candidate, "identity_hash")
        content_hash = _value(candidate, "content_hash")
        raw_job_id = _value(persisted, "raw_job_id") if persisted is not None else None
        version_id = _value(persisted, "version_id") if persisted is not None else None
        if raw_job_id is None:
            raw_job_id = stable_lineage_id("raw", identity_hash)
        if version_id is None:
            version_id = stable_lineage_id("rawv", raw_job_id, content_hash)
        return cls(
            raw_job_id=str(raw_job_id),
            raw_job_version_id=str(version_id),
            source_identity_hash=str(identity_hash or "") or None,
            source_content_hash=str(content_hash or "") or None,
        )

    def attach_normalized(self, record: Mapping[str, Any]) -> "LineageCrosswalk":
        normalized_id = str(record.get("jd_id") or record.get("normalized_jd_id") or "")
        if not normalized_id:
            normalized_id = stable_lineage_id(
                "jd",
                self.raw_job_version_id,
                record.get("year"),
                record.get("company"),
                record.get("raw_job_title"),
            )
        evidence_id = str(record.get("evidence_id") or normalized_id)
        graph_key = str(record.get("job_key") or f"job:{normalized_id}")
        return replace(
            self,
            normalized_jd_id=normalized_id,
            evidence_id=evidence_id,
            graph_job_key=graph_key,
        )

    @classmethod
    def from_normalized(cls, record: Mapping[str, Any]) -> "LineageCrosswalk":
        native = record.get("lineage")
        if isinstance(native, Mapping):
            allowed = {field.name for field in cls.__dataclass_fields__.values()}
            base = cls(**{key: value for key, value in native.items() if key in allowed})
        else:
            base = cls(
                source_identity_hash=str(record.get("source_record_hash") or "") or None,
                source_content_hash=str(record.get("source_record_hash") or "") or None,
            )
        return base.attach_normalized(record)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)
