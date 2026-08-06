"""Shared pytest fixtures for resume parser tests."""

from __future__ import annotations

from pathlib import Path

import pytest

SAMPLE_DIR = Path(__file__).resolve().parent.parent / "data" / "test_resumes"


@pytest.fixture
def sample_dir() -> Path:
    return SAMPLE_DIR


@pytest.fixture
def resume_ai_engineer() -> str:
    path = SAMPLE_DIR / "ai_engineer.md"
    return path.read_text(encoding="utf-8") if path.exists() else ""


@pytest.fixture
def resume_data_scientist() -> str:
    path = SAMPLE_DIR / "data_scientist.md"
    return path.read_text(encoding="utf-8") if path.exists() else ""


@pytest.fixture
def resume_full_stack() -> str:
    path = SAMPLE_DIR / "full_stack.md"
    return path.read_text(encoding="utf-8") if path.exists() else ""


@pytest.fixture
def resume_backend() -> str:
    path = SAMPLE_DIR / "backend_engineer.md"
    return path.read_text(encoding="utf-8") if path.exists() else ""


@pytest.fixture
def resume_nlp() -> str:
    path = SAMPLE_DIR / "nlp_engineer.md"
    return path.read_text(encoding="utf-8") if path.exists() else ""
