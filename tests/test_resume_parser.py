"""Unit and integration tests for resume parser service."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.services.parser import (
    _extract_markdown_dates,
    restore_dates_from_markdown,
)
from app.models import ResumeData


# ---------------------------------------------------------------------------
# Unit: date extraction
# ---------------------------------------------------------------------------


class TestDateExtraction:
    """Test _extract_markdown_dates with various date patterns."""

    def test_full_month_range(self):
        text = "Worked from Jun 2020 - Aug 2023 at Company X."
        dates = _extract_markdown_dates(text)
        assert len(dates) >= 1
        assert any("Jun" in d for d in dates)
        assert any("Aug" in d or "Present" not in d for d in dates)

    def test_present(self):
        text = "Senior Engineer | Tech Corp\n*Jan 2022 - Present*"
        dates = _extract_markdown_dates(text)
        assert len(dates) >= 1
        assert any("Jan" in d for d in dates)

    def test_no_dates(self):
        dates = _extract_markdown_dates("No dates at all here.")
        assert len(dates) == 0

    def test_multiple_ranges(self):
        text = (
            "Company A: Mar 2019 - Feb 2021\n"
            "Company B: Apr 2021 - Dec 2023\n"
            "Company C: Jan 2024 - Present"
        )
        dates = _extract_markdown_dates(text)
        assert len(dates) == 3


# ---------------------------------------------------------------------------
# Unit: date restoration
# ---------------------------------------------------------------------------


class TestDateRestoration:
    """Test restore_dates_from_markdown."""

    def test_restore_year_only(self):
        parsed = {
            "work_experience": [
                {"company": "X", "role": "Engineer", "years": "2020 - 2023"},
            ]
        }
        markdown = "Company X | Engineer\n*Jun 2020 - Aug 2023*"
        result = restore_dates_from_markdown(parsed, markdown)
        restored = result["work_experience"][0]["years"]
        assert "Jun" in restored, f"Expected Jun in {restored}"
        assert "Aug" in restored, f"Expected Aug in {restored}"

    def test_already_has_months(self):
        parsed = {
            "work_experience": [
                {"company": "X", "role": "Engineer", "years": "Jan 2020 - Present"},
            ]
        }
        result = restore_dates_from_markdown(parsed, "Jan 2020 - Present")
        assert result["work_experience"][0]["years"] == "Jan 2020 - Present"

    def test_no_markdown_dates(self):
        parsed = {"work_experience": [{"company": "X", "years": "2020"}]}
        result = restore_dates_from_markdown(parsed, "No dates here")
        assert result["work_experience"][0]["years"] == "2020"

    def test_empty_parsed(self):
        result = restore_dates_from_markdown({}, "Some date Jun 2020")
        assert result == {}


# ---------------------------------------------------------------------------
# Unit: ResumeData model validation
# ---------------------------------------------------------------------------


class TestResumeDataModel:
    """Test ResumeData Pydantic model."""

    def test_minimal_valid(self):
        data = ResumeData(
            summary="Test",
            technical_skills=["Python"],
            work_experience=[{"company": "Co", "role": "Dev", "years": "2020-2023", "description": []}],
        )
        assert data.summary == "Test"
        assert "Python" in data.technical_skills

    def test_empty_defaults(self):
        data = ResumeData()
        assert data.summary == ""
        assert data.technical_skills == []
        assert data.work_experience == []

    def test_full_construction(self):
        data = ResumeData(
            summary="Senior Engineer",
            technical_skills=["Python", "PyTorch", "Docker"],
            work_experience=[{"company": "AI Corp", "role": "Sr Eng", "years": "Jun 2022 - Present", "description": ["Built ML platform"]}],
            education=[{"institution": "Beihang", "degree": "M.S.", "field": "CS", "years": "2016-2018"}],
            projects=[{"name": "LLM App", "description": "Chatbot", "technologies": ["LangChain"]}],
            certifications=["AWS ML"],
        )
        assert len(data.technical_skills) == 3
        assert len(data.work_experience) == 1
        assert len(data.education) == 1


# ---------------------------------------------------------------------------
# Integration tests (require LLM, skipped by default)
# ---------------------------------------------------------------------------


@pytest.mark.integration
class TestLLMExtraction:
    """Integration: parse markdown to ResumeData via LLM."""

    def test_parse_ai_engineer(self, resume_ai_engineer):
        from app.services.parser import parse_markdown_to_resume
        result = parse_markdown_to_resume(resume_ai_engineer)
        assert isinstance(result, ResumeData)
        assert "Python" in result.technical_skills
        assert len(result.work_experience) >= 1
        assert len(result.education) >= 1

    def test_parse_data_scientist(self, resume_data_scientist):
        from app.services.parser import parse_markdown_to_resume
        result = parse_markdown_to_resume(resume_data_scientist)
        assert isinstance(result, ResumeData)
        assert len(result.technical_skills) >= 5

    def test_parse_full_stack(self, resume_full_stack):
        from app.services.parser import parse_markdown_to_resume
        result = parse_markdown_to_resume(resume_full_stack)
        assert isinstance(result, ResumeData)
        assert any(s in result.technical_skills for s in ["React", "TypeScript", "Vue.js"])


# ---------------------------------------------------------------------------
# MinerU client tests (mocked)
# ---------------------------------------------------------------------------


class TestMinerUClient:
    """Test MinerU cloud client with mocked HTTP."""

    def test_upload_mocked(self, monkeypatch):
        import requests
        from app.services.mineru_client import MinerUClient

        def mock_post(*args, **kwargs):
            class MockResp:
                def raise_for_status(self): pass
                @staticmethod
                def json(): return {"data": {"file_id": "mock_fid_123"}}
            return MockResp()

        monkeypatch.setattr(requests.Session, "post", mock_post)

        import tempfile
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
            f.write(b"%PDF-1.4 mock\n")
            tmp = f.name
        try:
            client = MinerUClient(api_key="test-key-abc", base_url="https://test.api")
            fid = client._upload_file(tmp)
            assert fid == "mock_fid_123"
        finally:
            Path(tmp).unlink(missing_ok=True)

    def test_no_api_key_skip(self):
        from app.services.parser import _convert_via_mineru
        import tempfile
        with tempfile.NamedTemporaryFile(suffix=".pdf", delete=False) as f:
            f.write(b"%PDF-1.4")
            tmp = f.name
        try:
            result = _convert_via_mineru(Path(tmp))
            assert result is None  # gracefully skipped
        finally:
            Path(tmp).unlink(missing_ok=True)
