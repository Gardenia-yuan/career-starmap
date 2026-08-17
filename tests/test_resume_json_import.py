"""Strict JSON byte-boundary tests for resume uploads."""

from __future__ import annotations

import pytest

from src.resume.json_import import parse_json_bytes


def test_json_import_accepts_utf8_bom_object() -> None:
    assert parse_json_bytes(b'\xef\xbb\xbf{"skills": ["Python"]}') == {
        "skills": ["Python"]
    }


@pytest.mark.parametrize("payload", [b"", b"  \n\t"])
def test_json_import_rejects_empty_payload(payload: bytes) -> None:
    with pytest.raises(ValueError, match="empty|为空"):
        parse_json_bytes(payload)


@pytest.mark.parametrize("payload", [b"[]", b'"resume"', b"null"])
def test_json_import_rejects_non_object_root(payload: bytes) -> None:
    with pytest.raises(ValueError, match="object|对象"):
        parse_json_bytes(payload)


def test_json_import_rejects_invalid_utf8_and_invalid_json() -> None:
    with pytest.raises(ValueError, match="UTF-8"):
        parse_json_bytes(b"\xff\xfe")
    with pytest.raises(ValueError, match="JSON"):
        parse_json_bytes(b'{"skills": [}')


@pytest.mark.parametrize(
    "payload",
    [
        b'{"score": NaN}',
        b'{"score": Infinity}',
        b'{"score": -Infinity}',
    ],
)
def test_json_import_rejects_non_finite_constants(payload: bytes) -> None:
    with pytest.raises(ValueError, match="JSON"):
        parse_json_bytes(payload)


def test_json_import_rejects_lone_unicode_surrogate() -> None:
    with pytest.raises(ValueError, match="Unicode|UTF-8"):
        parse_json_bytes(b'{"education_level": "\\ud800"}')
