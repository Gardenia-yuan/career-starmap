"""Strict, backend-safe decoding for uploaded resume JSON."""

from __future__ import annotations

import json
from typing import Any


def parse_json_bytes(payload: bytes) -> dict[str, Any]:
    """Decode a UTF-8 JSON object, accepting a single UTF-8 BOM."""

    if not payload or not payload.strip():
        raise ValueError("JSON 文件为空")
    try:
        value = json.loads(payload.decode("utf-8-sig"))
    except UnicodeDecodeError as exc:
        raise ValueError("JSON 文件必须使用 UTF-8 编码") from exc
    except json.JSONDecodeError as exc:
        raise ValueError("JSON 文件格式无效") from exc
    if not isinstance(value, dict):
        raise ValueError("JSON 根节点必须是对象")
    return value


__all__ = ["parse_json_bytes"]
