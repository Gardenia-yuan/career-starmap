#!/usr/bin/env python3
"""Deterministic language routing for Chinese/English JD compatibility.

Two deliberately independent strategies are kept for the final-stage smoke
evaluation:

* ``character_ratio`` uses only the Latin-letter share requested by the team.
* ``semantic_clause`` masks common technical tokens, then looks for actual
  Chinese/English prose clauses so ``Python`` or ``Kubernetes`` alone cannot
  turn a Chinese JD into an English one.

The router decides whether translation is needed.  It never mutates JD text.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
import re
import unicodedata
from typing import Any, Iterable, Mapping, MutableMapping, Sequence


HAN_RE = re.compile(r"[\u3400-\u4dbf\u4e00-\u9fff]")
LATIN_RE = re.compile(r"[A-Za-z]")
EN_WORD_RE = re.compile(r"[A-Za-z]+(?:[-'][A-Za-z]+)*")
CLAUSE_SPLIT_RE = re.compile(r"[\r\n。！？!?；;]+|(?<=[A-Za-z])\.(?=\s+[A-Z])")
URL_EMAIL_RE = re.compile(r"(?:https?://|www\.)\S+|\b\S+@\S+\b", re.IGNORECASE)
CODE_TOKEN_RE = re.compile(r"\b(?:[A-Za-z]+\d+[A-Za-z0-9_.+#/-]*|[A-Za-z]+[+#]{1,2})\b")


DEFAULT_TECHNICAL_TERMS = {
    "ai", "api", "bert", "c", "c++", "chatgpt", "cuda", "docker",
    "excel", "git", "github", "go", "gpu", "gpt", "hadoop", "java",
    "javascript", "k8s", "kafka", "kubernetes", "langchain", "langgraph",
    "linux", "llm", "matlab", "mongodb", "mysql", "nlp", "numpy",
    "opencv", "pandas", "pytorch", "python", "r", "rag", "redis", "rna",
    "sar", "scala", "scikit-learn", "spark", "sql", "tensorflow",
    "transformer", "typescript", "xgboost",
}

EN_PROSE_MARKERS = {
    "a", "an", "and", "are", "as", "be", "build", "collaborate", "design",
    "develop", "experience", "for", "from", "in", "is", "lead", "of", "or",
    "our", "required", "responsible", "team", "the", "to", "using", "we",
    "will", "with", "work", "you",
}


@dataclass(frozen=True)
class RoutingDecision:
    method: str
    language: str
    needs_translation: bool
    confidence: float
    diagnostics: Mapping[str, object]

    def as_dict(self) -> dict[str, object]:
        return asdict(self)


def _text(value: object) -> str:
    return unicodedata.normalize("NFKC", str(value or "")).strip()


def combined_jd_text(title: object, description: object) -> str:
    return "\n".join(value for value in (_text(title), _text(description)) if value)


def character_ratio_decision(
    title: object,
    description: object,
    *,
    threshold: float = 0.7,
    min_latin_chars: int = 40,
) -> RoutingDecision:
    """Route by Latin share among Han and Latin characters only."""

    source = combined_jd_text(title, description)
    latin = len(LATIN_RE.findall(source))
    han = len(HAN_RE.findall(source))
    total = latin + han
    ratio = latin / total if total else 0.0
    needs_translation = latin >= min_latin_chars and ratio >= threshold
    if not total:
        language = "unknown"
    elif needs_translation and han:
        language = "mixed"
    elif needs_translation:
        language = "en"
    elif han:
        language = "zh"
    else:
        language = "unknown"
    distance = abs(ratio - threshold)
    return RoutingDecision(
        method="character_ratio",
        language=language,
        needs_translation=needs_translation,
        confidence=round(min(0.99, 0.5 + distance), 6),
        diagnostics={
            "latin_chars": latin,
            "han_chars": han,
            "latin_share": round(ratio, 6),
            "threshold": threshold,
            "min_latin_chars": min_latin_chars,
        },
    )


def _technical_terms(extra_terms: Iterable[str] | None) -> set[str]:
    values = set(DEFAULT_TECHNICAL_TERMS)
    values.update(_text(item).casefold() for item in (extra_terms or []) if _text(item))
    return values


def _prose_words(clause: str, technical_terms: set[str]) -> list[str]:
    cleaned = URL_EMAIL_RE.sub(" ", clause)
    cleaned = CODE_TOKEN_RE.sub(" ", cleaned)
    return [
        word.casefold()
        for word in EN_WORD_RE.findall(cleaned)
        if word.casefold() not in technical_terms
    ]


def semantic_clause_decision(
    title: object,
    description: object,
    *,
    technical_terms: Iterable[str] | None = None,
) -> RoutingDecision:
    """Route from natural-language clauses after masking technical tokens."""

    # Route from the JD body whenever it exists.  A bilingual title such as
    # ``AI Scientist 人工智能科学家`` must not outweigh several English duty
    # clauses in the description.
    body = _text(description)
    source = body if body else _text(title)
    terms = _technical_terms(technical_terms)
    clauses = [item.strip(" -*•\t") for item in CLAUSE_SPLIT_RE.split(source) if item.strip()]
    english_clauses = 0
    chinese_clauses = 0
    english_words = 0
    chinese_chars = 0
    clause_rows: list[dict[str, object]] = []
    for clause in clauses:
        han = len(HAN_RE.findall(clause))
        words = _prose_words(clause, terms)
        marker_count = sum(word in EN_PROSE_MARKERS for word in words)
        is_chinese = han >= 6
        is_english = len(words) >= 5 and (marker_count >= 1 or len(words) >= 10)
        chinese_clauses += int(is_chinese)
        english_clauses += int(is_english)
        chinese_chars += han if is_chinese else 0
        english_words += len(words) if is_english else 0
        clause_rows.append({
            "han_chars": han,
            "english_prose_words": len(words),
            "english_markers": marker_count,
            "is_chinese_prose": is_chinese,
            "is_english_prose": is_english,
        })

    meaningful = english_clauses + chinese_clauses
    english_clause_share = english_clauses / meaningful if meaningful else 0.0
    enough_english = english_clauses >= 2 or (english_clauses == 1 and english_words >= 20)
    needs_translation = enough_english and (
        chinese_clauses == 0 or english_clause_share >= 0.55
    )
    if not meaningful:
        language = "unknown"
    elif english_clauses and chinese_clauses:
        language = "mixed"
    elif english_clauses:
        language = "en"
    else:
        language = "zh"
    confidence = 0.5
    if meaningful:
        confidence = max(english_clause_share, 1 - english_clause_share)
        if language in {"en", "zh"}:
            confidence = min(0.99, 0.75 + meaningful * 0.03)
    return RoutingDecision(
        method="semantic_clause",
        language=language,
        needs_translation=needs_translation,
        confidence=round(float(confidence), 6),
        diagnostics={
            "clause_count": len(clauses),
            "english_prose_clauses": english_clauses,
            "chinese_prose_clauses": chinese_clauses,
            "english_prose_words": english_words,
            "chinese_prose_chars": chinese_chars,
            "english_clause_share": round(english_clause_share, 6),
            "clauses": clause_rows,
        },
    )


def route_with_policy(
    policy: Mapping[str, object],
    title: object,
    description: object,
    *,
    technical_terms: Iterable[str] | None = None,
) -> RoutingDecision:
    method = str(policy.get("method") or "")
    if method == "character_ratio":
        return character_ratio_decision(
            title,
            description,
            threshold=float(policy.get("threshold") or 0.7),
            min_latin_chars=int(policy.get("min_latin_chars") or 40),
        )
    if method == "semantic_clause":
        return semantic_clause_decision(
            title,
            description,
            technical_terms=technical_terms,
        )
    raise ValueError(f"unsupported multilingual routing policy: {method}")


SOURCE_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?。！？])\s+|[\r\n]+")


def source_segments(
    description: object,
    *,
    max_source_chars: int = 4500,
    max_segments: int = 32,
) -> tuple[list[dict[str, str]], bool]:
    """Create stable sentence-aligned translation segments without rewriting."""

    source = _text(description)
    parts = [part.strip() for part in SOURCE_SENTENCE_SPLIT_RE.split(source) if part.strip()]
    segments: list[dict[str, str]] = []
    used = 0
    for part in parts:
        if len(segments) >= max_segments or used >= max_source_chars:
            break
        remaining = max_source_chars - used
        value = part[:remaining].strip()
        if not value:
            break
        segments.append({"segment_id": f"SEG_{len(segments) + 1:03d}", "source_text": value})
        used += len(value)
    truncated = sum(len(part) for part in parts) > used or len(parts) > len(segments)
    return segments, truncated


def validate_translation_result(
    result: Mapping[str, Any],
    segments: Sequence[Mapping[str, str]],
) -> dict[str, Any]:
    expected = [str(item["segment_id"]) for item in segments]
    raw_rows = result.get("translations")
    if not isinstance(raw_rows, list):
        raise ValueError("translation result must contain a translations array")
    translated_by_id: dict[str, str] = {}
    for row in raw_rows:
        if not isinstance(row, Mapping):
            continue
        segment_id = _text(row.get("segment_id"))
        translated = _text(row.get("translated_zh"))
        if segment_id in expected and translated:
            translated_by_id[segment_id] = translated
    missing = [segment_id for segment_id in expected if segment_id not in translated_by_id]
    if missing:
        raise ValueError(f"translation result missing segment ids: {missing}")
    title_zh = _text(result.get("translated_title_zh"))
    if not title_zh:
        raise ValueError("translation result missing translated_title_zh")
    aligned = [
        {
            "segment_id": str(item["segment_id"]),
            "source_text": str(item["source_text"]),
            "translated_zh": translated_by_id[str(item["segment_id"])],
        }
        for item in segments
    ]
    return {
        "translated_title_zh": title_zh,
        "translated_jd_text_zh": "\n".join(item["translated_zh"] for item in aligned),
        "segments": aligned,
        "protected_terms": [
            _text(item) for item in (result.get("protected_terms") or []) if _text(item)
        ],
    }


def restore_original_evidence(
    items: Sequence[MutableMapping[str, Any]],
    segments: Sequence[Mapping[str, str]],
    *,
    raw_keys: Sequence[str],
    source_language: str,
) -> int:
    """Replace translated evidence with its aligned original source segment."""

    restored = 0
    for item in items:
        needles = [_text(item.get(key)) for key in raw_keys]
        needles = [value for value in needles if value]
        translated_evidence = _text(item.get("evidence"))
        match: Mapping[str, str] | None = None
        # Prefer a segment that contains the extracted surface directly.  A
        # pipeline evidence window can span several translated sentences; if
        # that broad window is checked first it may bind to the sentence before
        # the actual skill or scenario mention.
        for segment in segments:
            translated = _text(segment.get("translated_zh"))
            if any(needle.casefold() in translated.casefold() for needle in needles):
                match = segment
                break
        if match is None:
            for segment in segments:
                translated = _text(segment.get("translated_zh"))
                if translated_evidence and (
                    translated_evidence.casefold() in translated.casefold()
                    or translated.casefold() in translated_evidence.casefold()
                ):
                    match = segment
                    break
        if match is None:
            item["evidence_zh"] = translated_evidence
            item["evidence_original_verified"] = False
            item["publication_status"] = "review"
            continue
        item["evidence_zh"] = translated_evidence or _text(match.get("translated_zh"))
        item["evidence"] = _text(match.get("source_text"))
        item["evidence_language"] = source_language
        item["evidence_segment_id"] = _text(match.get("segment_id"))
        item["evidence_original_verified"] = bool(item["evidence"])
        restored += 1
    return restored
