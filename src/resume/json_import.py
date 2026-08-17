"""Strict, backend-safe decoding for uploaded resume JSON."""

from __future__ import annotations

import json
import math
from collections.abc import Mapping
from typing import Any


def _reject_json_constant(value: str) -> None:
    raise ValueError(f"JSON 不支持非有限数值：{value}")


def _validate_json_value(
    value: Any,
    *,
    active_containers: set[int],
    depth: int,
) -> None:
    if depth > 200:
        raise ValueError("JSON 嵌套层级过深")
    if value is None or isinstance(value, (bool, int)):
        return
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError("JSON 不支持 NaN 或 Infinity")
        return
    if isinstance(value, str):
        try:
            value.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise ValueError("JSON 包含无效 Unicode，无法编码为 UTF-8") from exc
        return
    if isinstance(value, Mapping):
        container_id = id(value)
        if container_id in active_containers:
            raise ValueError("JSON 不支持循环引用")
        active_containers.add(container_id)
        try:
            for key, item in value.items():
                if not isinstance(key, str):
                    raise ValueError("JSON 对象键必须是字符串")
                _validate_json_value(
                    key,
                    active_containers=active_containers,
                    depth=depth + 1,
                )
                _validate_json_value(
                    item,
                    active_containers=active_containers,
                    depth=depth + 1,
                )
        finally:
            active_containers.remove(container_id)
        return
    if isinstance(value, list):
        container_id = id(value)
        if container_id in active_containers:
            raise ValueError("JSON 不支持循环引用")
        active_containers.add(container_id)
        try:
            for item in value:
                _validate_json_value(
                    item,
                    active_containers=active_containers,
                    depth=depth + 1,
                )
        finally:
            active_containers.remove(container_id)
        return
    raise ValueError(f"JSON 包含不支持的值类型：{type(value).__name__}")


def validate_json_object(payload: Mapping[str, Any]) -> None:
    """Reject values that cannot be represented by strict UTF-8 JSON."""

    if not isinstance(payload, Mapping):
        raise ValueError("JSON 根节点必须是对象")
    _validate_json_value(payload, active_containers=set(), depth=0)


def parse_json_bytes(payload: bytes) -> dict[str, Any]:
    """Decode a UTF-8 JSON object, accepting a single UTF-8 BOM."""

    if not payload or not payload.strip():
        raise ValueError("JSON 文件为空")
    try:
        value = json.loads(
            payload.decode("utf-8-sig"),
            parse_constant=_reject_json_constant,
        )
    except UnicodeDecodeError as exc:
        raise ValueError("JSON 文件必须使用 UTF-8 编码") from exc
    except (json.JSONDecodeError, RecursionError) as exc:
        raise ValueError("JSON 文件格式无效") from exc
    if not isinstance(value, dict):
        raise ValueError("JSON 根节点必须是对象")
    validate_json_object(value)
    return value


__all__ = ["parse_json_bytes", "validate_json_object"]
