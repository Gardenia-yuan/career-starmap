#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""统一解析项目中的版本化字典路径。

业务代码不应再直接引用 ``2026/dictionaries2026`` 或某次 ``outputs`` 运行目录。
正式版本、候选版本和历史版本全部由 ``data/dictionaries/registry.json`` 登记。
"""

from __future__ import annotations

import json
import hashlib
from pathlib import Path
from typing import Dict


ROOT = Path(__file__).resolve().parents[2]
DICTIONARY_ROOT = ROOT / "data" / "dictionaries"
REGISTRY_PATH = DICTIONARY_ROOT / "registry.json"
KINDS = ("position", "skill", "responsibility", "scenario")


def artifact_sha256(path: Path, mode: str = "raw") -> str:
    """Calculate a reproducible artifact digest.

    Git may check text files out with CRLF or LF depending on the platform.  A
    registry that hashes checkout-specific bytes therefore fails even when the
    JSON content is unchanged.  ``text_lf_v1`` makes line endings canonical
    before hashing while retaining the old raw-byte mode for older registries.
    """

    payload = path.read_bytes()
    if mode == "text_lf_v1":
        payload = payload.replace(b"\r\n", b"\n").replace(b"\r", b"\n")
    elif mode != "raw":
        raise ValueError(f"未知制品哈希模式：{mode}")
    return hashlib.sha256(payload).hexdigest()


def load_registry(path: Path = REGISTRY_PATH) -> dict:
    if not path.exists():
        raise FileNotFoundError(
            f"统一字典登记不存在：{path}。请先运行 scripts/migrate_dictionary_layout.py --execute"
        )
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data.get("versions"), dict) or not isinstance(data.get("aliases"), dict):
        raise ValueError(f"字典登记格式非法：{path}")
    return data


def resolve_version(version_or_alias: str = "production", registry_path: Path = REGISTRY_PATH) -> str:
    registry = load_registry(registry_path)
    value = str(version_or_alias or "production")
    version = str(registry.get("aliases", {}).get(value, value))
    if version not in registry["versions"]:
        raise KeyError(f"未知字典版本或别名：{value}")
    return version


def dictionary_paths(
    version_or_alias: str = "production",
    registry_path: Path = REGISTRY_PATH,
) -> Dict[str, Path]:
    registry = load_registry(registry_path)
    version = resolve_version(version_or_alias, registry_path)
    entry = registry["versions"][version]
    hash_mode = str(registry.get("hash_mode") or "raw")
    files = entry.get("files") or {}
    result: Dict[str, Path] = {}
    root_resolved = ROOT.resolve()
    for kind in KINDS:
        if kind not in files:
            raise ValueError(f"字典版本 {version} 缺少 {kind} 登记")
        path = (ROOT / str(files[kind]["path"])).resolve()
        if path != root_resolved and root_resolved not in path.parents:
            raise ValueError(f"字典路径越出项目根目录：{path}")
        result[kind] = path
    missing = [str(path) for path in result.values() if not path.exists()]
    if missing:
        raise FileNotFoundError("字典版本文件不完整：\n" + "\n".join(missing))
    mismatched = []
    for kind, path in result.items():
        expected = str(files[kind].get("sha256") or "")
        actual = artifact_sha256(path, hash_mode)
        if expected and actual != expected:
            mismatched.append(f"{kind}: expected={expected}, actual={actual}, path={path}")
    if mismatched:
        raise ValueError("字典文件哈希与registry不一致：\n" + "\n".join(mismatched))
    return result


def dictionary_dir(
    version_or_alias: str = "production",
    registry_path: Path = REGISTRY_PATH,
) -> Path:
    registry = load_registry(registry_path)
    version = resolve_version(version_or_alias, registry_path)
    entry = registry["versions"][version]
    paths = dictionary_paths(version_or_alias, registry_path)
    parents = {path.parent for path in paths.values()}
    if entry.get("layout") == "split_components":
        source_root = (ROOT / str(entry.get("source_run") or "")).resolve()
        root_resolved = ROOT.resolve()
        if source_root != root_resolved and root_resolved not in source_root.parents:
            raise ValueError(f"字典版本根目录越出项目：{source_root}")
        if any(path != source_root and source_root not in path.parents for path in paths.values()):
            raise ValueError(f"拆分字典组件不在版本根目录内：{version}")
        return source_root
    if len(parents) != 1:
        raise ValueError(f"字典版本不在同一目录：{version_or_alias}")
    return parents.pop()
