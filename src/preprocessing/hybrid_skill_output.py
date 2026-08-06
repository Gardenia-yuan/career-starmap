#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Assemble evidence-first skill entities without discarding dictionary OOVs."""

from __future__ import annotations

from typing import Any, Dict, Iterable, Mapping

from .open_skill_recall import compact_norm, is_output_skill


def assemble_hybrid_skill_output(
    *,
    open_spans: Iterable[Mapping[str, Any]],
    normalized_rows: Iterable[Mapping[str, Any]],
    keyword_rows: Iterable[Mapping[str, Any]] = (),
    extraction_min: float = 0.9,
    normalization_min: float = 0.9,
    include_uncorroborated_keywords: bool = False,
) -> Dict[str, Any]:
    """Return separate entity and normalization layers.

    High-confidence literal open entities remain present even when the current
    dictionary cannot normalize them. Keyword-only matches are candidates by
    default and require overlap with an accepted open entity before publication.
    """

    accepted_open = [
        dict(item)
        for item in open_spans
        if is_output_skill(item, extraction_min)
    ]
    open_keys = {
        compact_norm(str(item.get("raw_span") or ""))
        for item in accepted_open
    }
    normalization_by_key = {}
    for row in normalized_rows:
        key = compact_norm(str(row.get("raw_span") or ""))
        if not key:
            continue
        old = normalization_by_key.get(key)
        if old is None or float(row.get("normalization_confidence") or 0) > float(
            old.get("normalization_confidence") or 0
        ):
            normalization_by_key[key] = dict(row)

    extracted_entities = []
    normalized_skills = []
    oov_entities = []
    for span in accepted_open:
        key = compact_norm(str(span.get("raw_span") or ""))
        normalized = normalization_by_key.get(key)
        entity = {
            "raw_span": str(span.get("raw_span") or ""),
            "evidence": str(span.get("evidence") or ""),
            "label_type": str(span.get("label_type") or ""),
            "requirement_status": str(span.get("requirement_status") or ""),
            "extraction_confidence": float(
                span.get("extraction_confidence") or 0
            ),
        }
        if (
            normalized
            and normalized.get("decision") == "map"
            and float(normalized.get("normalization_confidence") or 0)
            >= normalization_min
        ):
            entity.update({
                "normalization_status": "mapped",
                "standard_name": str(normalized.get("standard_name") or ""),
                "normalization_confidence": float(
                    normalized.get("normalization_confidence") or 0
                ),
            })
            normalized_skills.append({
                "standard_name": entity["standard_name"],
                "raw_span": entity["raw_span"],
                "evidence": entity["evidence"],
                "normalization_confidence": entity[
                    "normalization_confidence"
                ],
            })
        else:
            entity.update({
                "normalization_status": "oov_or_unresolved",
                "standard_name": None,
                "normalization_confidence": float(
                    (normalized or {}).get("normalization_confidence") or 0
                ),
            })
            oov_entities.append(entity)
        extracted_entities.append(entity)

    keyword_candidates = []
    for row in keyword_rows:
        raw = str(row.get("raw_skill") or row.get("raw_span") or "")
        key = compact_norm(raw)
        corroborated = key in open_keys
        candidate = {
            "raw_span": raw,
            "standard_name": row.get("standard_name"),
            "evidence": row.get("evidence"),
            "keyword_confidence": float(row.get("confidence") or 0),
            "corroborated_by_open_llm": corroborated,
            "publication_status": (
                "accepted"
                if corroborated or include_uncorroborated_keywords
                else "candidate_only"
            ),
        }
        keyword_candidates.append(candidate)

    return {
        "extracted_entities": extracted_entities,
        "normalized_skills": normalized_skills,
        "oov_or_unresolved_entities": oov_entities,
        "keyword_candidates": keyword_candidates,
        "counts": {
            "extracted_entities": len(extracted_entities),
            "normalized_skills": len(normalized_skills),
            "oov_or_unresolved_entities": len(oov_entities),
            "keyword_candidates": len(keyword_candidates),
            "uncorroborated_keyword_candidates": sum(
                not item["corroborated_by_open_llm"]
                for item in keyword_candidates
            ),
        },
    }
