"""Persistent, resume-scoped cache for Streamlit workflow results."""

from __future__ import annotations

from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
import re
from typing import Any


_CACHE_ROOT = Path(__file__).resolve().parents[2] / "data" / "resume_cache"
_UNSAFE_FILENAME_CHARS = re.compile(r"[^A-Za-z0-9._-]+")


def resume_cache_id(content: bytes) -> str:
    """Return a content-derived ID so renamed identical resumes share a cache."""
    return sha256(content).hexdigest()


def payload_digest(payload: Any) -> str:
    return sha256(_canonical_json(payload).encode("utf-8")).hexdigest()


def register_resume_source(content: bytes, filename: str) -> str:
    """Persist the original upload once and return its cache identifier."""
    cache_id = resume_cache_id(content)
    directory = _resume_directory(cache_id)
    directory.mkdir(parents=True, exist_ok=True)

    suffix = Path(filename).suffix.lower()
    if not suffix or len(suffix) > 12:
        suffix = ".bin"
    source_path = directory / f"resume_original{suffix}"
    if not source_path.exists():
        source_path.write_bytes(content)

    metadata_path = directory / "metadata.json"
    if not metadata_path.exists():
        _write_json(
            metadata_path,
            {
                "resume_cache_id": cache_id,
                "source_filename": filename,
                "stored_source_filename": source_path.name,
                "source_bytes": len(content),
                "created_at": _utc_now(),
            },
        )
    return cache_id


def has_resume_cache(cache_id: str) -> bool:
    return (_resume_directory(cache_id) / "metadata.json").exists()


def load_parsed_resume(cache_id: str) -> dict[str, Any] | None:
    return _read_json(_resume_directory(cache_id) / "parsed_resume.json")


def save_parsed_resume(cache_id: str, resume: dict[str, Any]) -> None:
    _write_json(_resume_directory(cache_id) / "parsed_resume.json", resume)


def load_stage_result(
    cache_id: str | None,
    stage: str,
    context: dict[str, Any],
) -> dict[str, Any] | None:
    """Load a stage result only when its generation context is identical."""
    if not cache_id:
        return None
    payload = _read_json(_stage_path(cache_id, stage, context))
    if not isinstance(payload, dict) or payload.get("context") != context:
        return None
    result = payload.get("result")
    return result if isinstance(result, dict) else None


def save_stage_result(
    cache_id: str | None,
    stage: str,
    context: dict[str, Any],
    result: dict[str, Any],
) -> None:
    if not cache_id:
        return
    path = _stage_path(cache_id, stage, context)
    _write_json(
        path,
        {
            "context": context,
            "generated_at": _utc_now(),
            "result": result,
        },
    )


def cache_choice_widget_key(cache_id: str, stage: str, context: dict[str, Any]) -> str:
    return f"resume_cache_{stage}_{cache_id[:12]}_{payload_digest(context)[:12]}"


def _resume_directory(cache_id: str) -> Path:
    if not re.fullmatch(r"[0-9a-f]{64}", cache_id):
        raise ValueError("无效的简历缓存标识")
    return _CACHE_ROOT / cache_id


def _stage_path(cache_id: str, stage: str, context: dict[str, Any]) -> Path:
    normalized_stage = _UNSAFE_FILENAME_CHARS.sub("_", stage).strip("._")
    if not normalized_stage:
        raise ValueError("无效的缓存阶段名称")
    return _resume_directory(cache_id) / normalized_stage / f"{payload_digest(context)}.json"


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def _read_json(path: Path) -> dict[str, Any] | None:
    if not path.exists():
        return None
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _write_json(path: Path, payload: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path = path.with_suffix(f"{path.suffix}.tmp")
    temporary_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    temporary_path.replace(path)


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


__all__ = [
    "cache_choice_widget_key",
    "has_resume_cache",
    "load_parsed_resume",
    "load_stage_result",
    "payload_digest",
    "register_resume_source",
    "resume_cache_id",
    "save_parsed_resume",
    "save_stage_result",
]
