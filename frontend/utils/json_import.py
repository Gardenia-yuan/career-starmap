"""Helpers for importing previously exported frontend JSON results."""

from __future__ import annotations

import json
from typing import Any, BinaryIO


def parse_json_bytes(content: bytes) -> dict[str, Any]:
    """Decode one exported result and require a JSON object at the root."""
    if not content:
        raise ValueError("JSON 文件为空")
    try:
        value = json.loads(content.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ValueError("JSON 文件格式无效或不是 UTF-8 编码") from exc
    if not isinstance(value, dict):
        raise ValueError("JSON 根节点必须是对象")
    return value


def load_uploaded_json(uploaded_file: BinaryIO) -> dict[str, Any]:
    """Read a Streamlit UploadedFile without coupling this helper to Streamlit."""
    return parse_json_bytes(uploaded_file.getvalue())


def require_path(payload: dict[str, Any], *path: str) -> Any:
    """Return a nested result field or raise a user-facing validation error."""
    value: Any = payload
    for key in path:
        if not isinstance(value, dict) or key not in value:
            raise ValueError(f"JSON 缺少字段：{'.'.join(path)}")
        value = value[key]
    return value


__all__ = ["load_uploaded_json", "parse_json_bytes", "require_path"]
