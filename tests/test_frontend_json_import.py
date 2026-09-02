"""Tests for frontend JSON import parsing and shape validation."""

from __future__ import annotations

import json

import pytest

from frontend.utils.json_import import parse_json_bytes, require_path


def test_parse_json_bytes_accepts_utf8_bom_and_object() -> None:
    payload = parse_json_bytes(b"\xef\xbb\xbf{\"matches\": []}")

    assert payload == {"matches": []}


def test_require_path_reads_nested_result() -> None:
    payload = {"skill_gaps": {"skill_gaps": []}}

    assert require_path(payload, "skill_gaps", "skill_gaps") == []


@pytest.mark.parametrize("content", [b"", b"not-json", json.dumps([]).encode()])
def test_parse_json_bytes_rejects_invalid_root(content: bytes) -> None:
    with pytest.raises(ValueError):
        parse_json_bytes(content)


def test_require_path_reports_missing_field() -> None:
    with pytest.raises(ValueError, match="skill_gaps.skill_gaps"):
        require_path({}, "skill_gaps", "skill_gaps")


def test_bare_learning_path_has_no_gap_analysis_requirement() -> None:
    payload = {"goal_role": "Python 工程师", "sessions": []}

    assert require_path(payload, "sessions") == []
