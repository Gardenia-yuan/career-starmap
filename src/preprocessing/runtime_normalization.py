"""Small runtime-safe helpers shared by Source Hub normalization.

Batch conversion commands live under :mod:`tools.dictionary_maintenance`.
This module keeps only the deterministic primitives required by the online
cleaning bridge, so production code does not import project tooling.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any


def text(value: Any) -> str:
    if value is None:
        return ""
    normalized = str(value).strip()
    return "" if normalized.lower() == "nan" else normalized


def load_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def normalized_key(value: str) -> str:
    return re.sub(r"[\s\-_/（）()【】\[\]·]+", "", value.lower())


class PositionMatcher:
    """Deterministic exact/substring matcher for the production position map."""

    def __init__(self, data: dict[str, Any]) -> None:
        standards = data.get("position_standard", {})
        self.exact: dict[str, str] = {}
        aliases: list[tuple[str, str]] = []
        for standard, values in standards.items():
            for alias in [standard, *list(values)]:
                key = normalized_key(str(alias))
                if key:
                    self.exact.setdefault(key, standard)
                    aliases.append((key, standard))
        self.aliases = sorted(set(aliases), key=lambda item: (-len(item[0]), item[0]))

    def match(self, raw_title: str, supplied_standard: str) -> dict[str, Any]:
        for source in (supplied_standard, raw_title):
            key = normalized_key(source)
            if key in self.exact:
                return {
                    "name": self.exact[key],
                    "confidence": 0.96,
                    "pending": False,
                    "method": "dictionary_exact",
                }
        for source in (supplied_standard, raw_title):
            key = normalized_key(source)
            for alias, standard in self.aliases:
                if len(alias) >= 3 and alias in key:
                    return {
                        "name": standard,
                        "confidence": 0.82,
                        "pending": False,
                        "method": "dictionary_substring",
                    }
        return {
            "name": supplied_standard or raw_title or "待归一化岗位",
            "confidence": 0.62,
            "pending": True,
            "method": "source_fallback",
        }


def short_patterns(
    item: dict[str, Any],
    id_field: str,
) -> tuple[str, str, list[str]]:
    item_id = text(item.get(id_field))
    name = text(item.get("standard_name"))
    patterns = []
    for value in [name, *list(item.get("aliases") or [])]:
        value = text(value)
        if 2 <= len(value) <= 40:
            patterns.append(value)
    return item_id, name, sorted(set(patterns), key=lambda value: (-len(value), value))


__all__ = ["PositionMatcher", "load_json", "short_patterns", "text"]
