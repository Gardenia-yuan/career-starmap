from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.agent_governance.schemas import (
    CopyRisk,
    DatasetRole,
    EvidenceScope,
    EvidenceType,
    SourceSupportVector,
    SupportLevel,
    TaskType,
    TimeWindow,
)


ROOT = Path(__file__).resolve().parents[1]


def _scope(**overrides) -> EvidenceScope:
    payload = {
        "scope_id": "SCOPE_A",
        "subject_id": "CAND_A",
        "task_type": TaskType.NEW_JOB,
        "authorized_jd_ids": ["JD_2022_A"],
        "allowed_evidence_types": [EvidenceType.RESPONSIBILITY],
        "time_window": TimeWindow(start_year=2022, end_year=2022, baseline_years=[2022]),
        "dataset_role": DatasetRole.DEVELOPMENT,
        "upstream_manifest_hash": "a" * 64,
        "evidence_catalog_hash": "b" * 64,
    }
    payload.update(overrides)
    return EvidenceScope(**payload)


def test_historical_baseline_scope_is_pre_target_year_only() -> None:
    scope = _scope()
    assert scope.time_window.end_year == 2022
    assert scope.time_window.baseline_years == [2022]


def test_duplicate_jd_ids_are_rejected_from_evidence_scope() -> None:
    with pytest.raises(ValueError, match="authorized_jd_ids不得重复"):
        _scope(authorized_jd_ids=["JD1", "JD1"])


def test_scope_requires_at_least_one_evidence_type() -> None:
    with pytest.raises(ValueError, match="至少一种证据类型"):
        _scope(allowed_evidence_types=[])


def test_source_support_keeps_historical_reliability_separate() -> None:
    support = SourceSupportVector(
        raw_jd_count=4,
        deduplicated_cluster_count=3,
        independent_company_count=3,
        independent_source_count=2,
        earliest_year=2020,
        latest_year=2022,
        time_span_years=2,
        source_concentration=0.5,
        copy_risk=CopyRisk.LOW,
        effective_support_level=SupportLevel.HIGH,
        limitations=["HISTORICAL_SUPPORT_IS_RELIABILITY_NOT_ROLE_COVERAGE"],
    )
    assert support.effective_support_level is SupportLevel.HIGH
    assert "HISTORICAL_SUPPORT_IS_RELIABILITY_NOT_ROLE_COVERAGE" in support.limitations


def test_no_candidate_specific_semantic_threshold() -> None:
    config = json.loads(
        (ROOT / "config" / "phase5_5_semantic_baseline_v1.json").read_text(encoding="utf-8")
    )
    thresholds = json.dumps(config["diagnostic_thresholds"], ensure_ascii=False).casefold()
    assert "aidd" not in thresholds
    assert "cand_" not in thresholds


def test_invalid_future_to_past_window_is_rejected() -> None:
    with pytest.raises(ValueError, match="起始年份不能晚于结束年份"):
        TimeWindow(start_year=2023, end_year=2022)
