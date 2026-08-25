from __future__ import annotations

import json
from pathlib import Path

from src.preprocessing.multilingual_jd import (
    character_ratio_decision,
    route_with_policy,
    semantic_clause_decision,
    source_segments,
    validate_translation_result,
    restore_original_evidence,
)


ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "english_jd_language_routing_v1.json"


def cases() -> list[dict[str, object]]:
    return json.loads(FIXTURE.read_text(encoding="utf-8"))["cases"]


def test_character_ratio_strategy_is_available_for_comparison() -> None:
    result = character_ratio_decision(
        "Machine Learning Engineer",
        "Design and deploy machine learning models. Work with engineers to monitor production systems.",
        threshold=0.7,
    )
    assert result.method == "character_ratio"
    assert result.needs_translation is True
    assert result.diagnostics["latin_share"] > 0.9


def test_semantic_router_does_not_translate_chinese_jd_with_dense_tech_terms() -> None:
    case = next(row for row in cases() if row["case_id"] == "ZH_TECH_DENSE")
    result = semantic_clause_decision(case["title"], case["description"])
    assert result.language == "zh"
    assert result.needs_translation is False


def test_semantic_router_translates_complete_english_prose() -> None:
    case = next(row for row in cases() if row["case_id"] == "EN_STANDARD")
    result = semantic_clause_decision(case["title"], case["description"])
    assert result.language == "en"
    assert result.needs_translation is True


def test_selected_policy_dispatch_is_deterministic() -> None:
    case = next(row for row in cases() if row["case_id"] == "MIXED_EN_DOMINANT")
    result = route_with_policy({"method": "semantic_clause"}, case["title"], case["description"])
    assert result.language == "mixed"
    assert result.needs_translation is True


def test_selected_policy_matches_all_targeted_fixture_expectations() -> None:
    for case in cases():
        result = route_with_policy({"method": "semantic_clause"}, case["title"], case["description"])
        assert result.needs_translation is case["needs_translation"], case["case_id"]


def test_translation_segments_are_aligned_and_restore_original_evidence() -> None:
    source = "Design machine learning models. Deploy them to production."
    segments, truncated = source_segments(source)
    assert truncated is False
    validated = validate_translation_result({
        "translated_title_zh": "机器学习工程师",
        "translations": [
            {"segment_id": "SEG_001", "translated_zh": "设计机器学习模型。"},
            {"segment_id": "SEG_002", "translated_zh": "将模型部署到生产环境。"},
        ],
        "protected_terms": ["machine learning"],
    }, segments)
    items = [{"raw_skill": "机器学习", "evidence": "设计机器学习模型。"}]
    restored = restore_original_evidence(
        items,
        validated["segments"],
        raw_keys=("raw_skill",),
        source_language="en",
    )
    assert restored == 1
    assert items[0]["evidence"] == "Design machine learning models."
    assert items[0]["evidence_zh"] == "设计机器学习模型。"
    assert items[0]["evidence_original_verified"] is True


def test_original_evidence_prefers_direct_surface_over_broad_context_window() -> None:
    segments = [
        {"segment_id": "SEG_001", "source_text": "A related degree is required.", "translated_zh": "要求相关专业学位。"},
        {"segment_id": "SEG_002", "source_text": "Proficiency in Python is required.", "translated_zh": "要求熟练使用 Python。"},
    ]
    items = [{"raw_skill": "Python", "evidence": "要求相关专业学位。 要求熟练使用 Python。"}]
    restored = restore_original_evidence(
        items,
        segments,
        raw_keys=("raw_skill",),
        source_language="en",
    )
    assert restored == 1
    assert items[0]["evidence_segment_id"] == "SEG_002"
    assert items[0]["evidence"] == "Proficiency in Python is required."
