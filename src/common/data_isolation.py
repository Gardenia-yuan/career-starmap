#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""开发语料与最终测试数据的统一硬隔离。"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any, Dict, Iterable, List


FORBIDDEN_SOURCE_MARKERS = ("300", "blind", "holdout", "盲测", "newtest")


def resolved_text(path: Path) -> str:
    return str(path.expanduser().resolve(strict=False)).casefold()


def assert_allowed_path(path: Path, purpose: str = "开发或字典更新") -> Path:
    """路径任意位置包含受限标记就拒绝，不只检查文件名或分隔符。"""
    resolved = path.expanduser().resolve(strict=False)
    lowered = str(resolved).casefold()
    marker = next(
        (value for value in FORBIDDEN_SOURCE_MARKERS if value.casefold() in lowered),
        None,
    )
    if marker:
        raise ValueError(f"拒绝将最终测试/盲测路径用于{purpose}（命中 {marker}）：{resolved}")
    return resolved


def assert_allowed_paths(paths: Iterable[Path], purpose: str = "开发或字典更新") -> List[Path]:
    return [assert_allowed_path(path, purpose) for path in paths]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def source_manifest(paths: Iterable[Path], purpose: str) -> Dict[str, Any]:
    allowed = assert_allowed_paths(paths, purpose)
    return {
        "purpose": purpose,
        "forbidden_markers": list(FORBIDDEN_SOURCE_MARKERS),
        "sources": [
            {
                "path": str(path),
                "size_bytes": path.stat().st_size,
                "sha256": sha256(path),
            }
            for path in allowed
        ],
    }
