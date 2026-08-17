"""Request-scoped evidence checks for structured resume skills.

The report intentionally contains counts, skill names and a one-way source
digest only. It never returns source text or source spans.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from collections.abc import Mapping
from functools import lru_cache
from typing import Any

from src.common.dictionary_paths import dictionary_paths


def _normalized(value: str) -> str:
    display = unicodedata.normalize("NFKC", value or "").casefold()
    return re.sub(r"[\s\W_]+", "", display, flags=re.UNICODE)


def _alias_key(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value or "").casefold().split())


def _skill_name(value: Any) -> str:
    if isinstance(value, str):
        name = value.strip()
    elif isinstance(value, Mapping):
        raw_name = value.get("name", value.get("skill"))
        name = raw_name.strip() if isinstance(raw_name, str) else ""
    else:
        name = ""
    if not name:
        raise ValueError("简历技能必须是非空字符串或包含 name 的对象")
    return name


def _profile_mapping(profile: Any) -> Mapping[str, Any]:
    if isinstance(profile, Mapping):
        return profile
    to_dict = getattr(profile, "to_dict", None)
    if callable(to_dict):
        value = to_dict()
        if isinstance(value, Mapping):
            return value
    raise TypeError("profile must be a mapping or expose to_dict()")


@lru_cache(maxsize=1)
def _skill_catalog() -> tuple[dict[str, Any], dict[str, Any]]:
    skill_data = json.loads(
        dictionary_paths("production")["skill"].read_text(encoding="utf-8")
    )
    return skill_data.get("skills", {}), skill_data.get("skill_synonyms", {})


@lru_cache(maxsize=1)
def _alias_catalog() -> dict[str, str]:
    definitions, synonym_catalog = _skill_catalog()
    aliases: dict[str, str] = {}
    for canonical, values in synonym_catalog.items():
        if canonical not in definitions or not definitions[canonical].get(
            "direct_match_enabled", True
        ):
            continue
        for value in values:
            if isinstance(value, str) and value.strip():
                aliases.setdefault(_alias_key(value), canonical)
    for canonical, definition in definitions.items():
        if not isinstance(canonical, str) or not definition.get(
            "direct_match_enabled", True
        ):
            continue
        aliases.setdefault(_alias_key(canonical), canonical)
    return aliases


def _canonical_skill_name(skill_name: str) -> str:
    return _alias_catalog().get(_alias_key(skill_name), skill_name.strip())


@lru_cache(maxsize=512)
def _skill_aliases(skill_name: str) -> tuple[str, ...]:
    definitions, synonym_catalog = _skill_catalog()
    canonical = _canonical_skill_name(skill_name)
    synonyms = synonym_catalog.get(canonical, [])
    return tuple(
        dict.fromkeys(
            value.strip()
            for value in (canonical, *synonyms)
            if isinstance(value, str) and value.strip()
        )
    )


def _contains_alias(source_text: str, alias: str) -> bool:
    source = unicodedata.normalize("NFKC", source_text).casefold()
    candidate = unicodedata.normalize("NFKC", alias).strip().casefold()
    if re.fullmatch(r"[a-z0-9+.#/& -]+", candidate):
        return bool(
            re.search(
                rf"(?<![a-z0-9]){re.escape(candidate)}(?![a-z0-9])",
                source,
            )
        )
    normalized_alias = _normalized(candidate)
    return bool(normalized_alias and normalized_alias in _normalized(source))


def _is_supported(source_text: str, skill_name: str) -> bool:
    return any(
        _contains_alias(source_text, alias) for alias in _skill_aliases(skill_name)
    )


def _source_skill_inventory(source_text: str) -> set[str]:
    definitions, _ = _skill_catalog()
    return {
        _canonical_skill_name(canonical)
        for canonical, definition in definitions.items()
        if definition.get("direct_match_enabled", True)
        and _is_supported(source_text, canonical)
    }


def evaluate_resume_source(profile: Any, raw_text: str) -> dict[str, Any]:
    """Count extracted skills supported by the request-scoped source text."""

    if not isinstance(raw_text, str) or not raw_text.strip():
        raise ValueError("raw_text is required for source alignment evaluation")
    try:
        source_bytes = raw_text.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError("raw_text contains invalid Unicode") from exc
    payload = _profile_mapping(profile)
    raw_skills = payload.get("skills", [])
    if not isinstance(raw_skills, list):
        raise ValueError("简历 skills 必须是数组")

    supported: list[str] = []
    unsupported: list[str] = []
    predicted_skills: set[str] = set()
    for value in raw_skills:
        name = _skill_name(value)
        canonical = _canonical_skill_name(name)
        predicted_skills.add(canonical)
        target = supported if _is_supported(raw_text, canonical) else unsupported
        target.append(name)

    source_skills = _source_skill_inventory(raw_text)
    omitted = sorted(source_skills - predicted_skills)
    total = len(supported) + len(unsupported)
    precision = round(len(supported) / total, 4) if total else None
    recall_denominator = len(supported) + len(omitted)
    recall = (
        round(len(supported) / recall_denominator, 4)
        if recall_denominator
        else None
    )
    f1 = (
        round(2 * precision * recall / (precision + recall), 4)
        if precision is not None and recall is not None and precision + recall
        else (0.0 if total or omitted else None)
    )
    skill_evidence = {
        "total": total,
        "supported": len(supported),
        "unsupported": len(unsupported),
        "supported_skills": supported,
        "unsupported_skills": unsupported,
    }
    return {
        "source_characters": len(raw_text),
        "source_sha256": hashlib.sha256(source_bytes).hexdigest(),
        "source_candidate_counts": {"skill_elements": len(source_skills)},
        "source_candidate_hits": len(source_skills & predicted_skills),
        "omitted_skills": omitted,
        "skill_evidence": skill_evidence,
        "components": {
            "skill_evidence": {
                "available": bool(total),
                "tp": len(supported),
                "fp": len(unsupported),
                "fn": len(omitted),
                "precision": precision,
                "recall": recall,
                "f1": f1,
            }
        },
    }


__all__ = ["evaluate_resume_source"]
