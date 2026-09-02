"""Unit and integration tests for resume parser service."""

from __future__ import annotations

from pathlib import Path

import pytest

from src.resume.parser import ResumeParseError, ResumeParser

from app.services.parser import (
    _extract_markdown_dates,
    restore_dates_from_markdown,
)
from app.models import ResumeData


class TestBackendJsonResumeParser:
    """Contract tests for the unified FastAPI parser's JSON input."""

    def test_parse_json_builds_current_profile_without_raw_source(self):
        profile = ResumeParser().parse_json(
            {
                "skills": [
                    {
                        "name": "Python",
                        "level": "proficient",
                        "confidence": 0.9,
                        "evidence": "Built Python services",
                    }
                ],
                "education_level": "本科",
                "experience_years": 3,
            }
        )

        serialized = profile.to_dict()
        assert serialized["source_type"] == "json"
        assert serialized["skills"][0]["name"] == "Python"
        assert serialized["skills"][0]["level"] == "proficient"
        assert "raw_text" not in serialized

    @pytest.mark.parametrize(
        "skills",
        [
            "Python",
            [7],
            [{}],
            [{"name": ["Python"]}],
        ],
    )
    def test_parse_json_rejects_malformed_nested_skills(self, skills):
        with pytest.raises(ResumeParseError):
            ResumeParser().parse_json({"skills": skills})

    def test_parse_json_rejects_reversed_date_range(self):
        with pytest.raises(ResumeParseError, match="date|日期|时间"):
            ResumeParser().parse_json(
                {
                    "skills": ["Python"],
                    "work_experience": [
                        {"start_date": "2024-01", "end_date": "2020-01"}
                    ],
                }
            )

    @pytest.mark.parametrize(
        "years",
        ["2024-12 - 2024-01", "Dec 2024 - Jan 2024"],
    )
    def test_parse_json_rejects_reversed_month_level_years(self, years):
        with pytest.raises(ResumeParseError, match="日期"):
            ResumeParser().parse_json(
                {
                    "skills": ["Python"],
                    "work_experience": [{"company": "A", "years": years}],
                }
            )

    @pytest.mark.parametrize(
        "years",
        [
            "2024-13 - 2025-01",
            "2024-01 - 2023-01 - 2025-01",
            "2020-13至今",
            "2020至今额外",
            "2020至Present extra",
            "2020至Current-2025",
            "2020-今",
        ],
    )
    def test_parse_json_rejects_invalid_or_extra_token_date_ranges(self, years):
        with pytest.raises(ResumeParseError, match="日期"):
            ResumeParser().parse_json(
                {
                    "skills": ["Python"],
                    "work_experience": [{"company": "A", "years": years}],
                }
            )

    @pytest.mark.parametrize(
        "years",
        [
            "2020-2023",
            "2020-01 - 2023-12",
            "Jan 2022 - Present",
            "2020 - Current",
            "2020年1月-至今",
            "2020至今",
            "2020-01至今",
            "2020年1月至今",
            "2020至Present",
            "2020至Current",
            "2020至present",
            "2020至CURRENT",
        ],
    )
    def test_parse_json_accepts_supported_complete_date_ranges(self, years):
        profile = ResumeParser().parse_json(
            {
                "skills": ["Python"],
                "work_experience": [{"company": "A", "years": years}],
            }
        )

        assert profile.source_type == "json"

    def test_parse_json_rejects_malformed_nested_record_field(self):
        with pytest.raises(ResumeParseError, match="company"):
            ResumeParser().parse_json(
                {
                    "skills": ["Python"],
                    "work_experience": [{"company": 7, "years": "2020-2024"}],
                }
            )

    def test_parse_json_rejects_skill_outside_dictionary(self):
        with pytest.raises(ResumeParseError, match="skill|技能"):
            ResumeParser().parse_json({"skills": ["DefinitelyUnsupportedSkill"]})

    def test_parse_json_accepts_entire_supported_alias(self):
        profile = ResumeParser().parse_json({"skills": ["K8s"]})

        assert [skill.name for skill in profile.skills] == ["Kubernetes"]

    @pytest.mark.parametrize(
        "skill",
        [
            "Python and DefinitelyUnsupportedSkill",
            "Built with Python in production",
        ],
    )
    def test_parse_json_rejects_skill_strings_containing_arbitrary_prose(self, skill):
        with pytest.raises(ResumeParseError, match="技能"):
            ResumeParser().parse_json({"skills": [skill]})

    def test_parse_json_rejects_skill_unsupported_by_supplied_raw_source(self):
        with pytest.raises(ResumeParseError, match="Kubernetes"):
            ResumeParser().parse_json(
                {
                    "skills": ["Python", "Kubernetes"],
                    "raw_text": "技能：Python。",
                }
            )

    @pytest.mark.parametrize(
        "payload",
        [
            {"skills": [], "metadata": {"score": float("nan")}},
            {"skills": [], "metadata": {"score": float("inf")}},
            {"skills": [], "education_level": "\ud800"},
        ],
    )
    def test_parse_json_rejects_non_finite_or_unencodable_nested_values(self, payload):
        with pytest.raises(ResumeParseError, match="JSON|Unicode|UTF-8"):
            ResumeParser().parse_json(payload)

    @pytest.mark.parametrize(
        "payload",
        [
            {"skills": [{"name": "Python", "level": []}]},
            {"skills": [{"name": "Python", "level": {}}]},
            {"skills": [{"name": "Python", "confidence": 10**1000}]},
            {"skills": [], "experience_years": 10**1000},
            {"skills": [], "parse_confidence": 10**1000},
        ],
    )
    def test_parse_json_rejects_wrong_nested_types_and_oversized_numbers(self, payload):
        with pytest.raises(ResumeParseError):
            ResumeParser().parse_json(payload)

    def test_parse_json_enforces_resume_profile_text_lengths(self):
        with pytest.raises(ResumeParseError, match="education_level"):
            ResumeParser().parse_json(
                {"skills": ["Python"], "education_level": "x" * 301}
            )

        with pytest.raises(ResumeParseError, match="evidence"):
            ResumeParser().parse_json(
                {"skills": [{"name": "Python", "evidence": "x" * 2001}]}
            )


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

    def test_skill_levels_and_job_preferences_defaults(self):
        data = ResumeData()
        assert data.technical_skill_levels == {}
        assert data.job_preferences.expected_work_city == ""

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
    """Test the MinerU signed local-file upload API with mocked HTTP."""

    def test_submit_file_creates_task_and_uploads_bytes(self, tmp_path):
        from app.services.mineru_client import MinerUClient

        file_path = tmp_path / "resume.pdf"
        file_path.write_bytes(b"%PDF-1.4 mock")

        class MockResponse:
            def __init__(self, payload=None, status_code=200):
                self.payload = payload
                self.status_code = status_code

            def raise_for_status(self):
                pass

            def json(self):
                return self.payload

        class MockSession:
            def post(self, url, **kwargs):
                assert url == "https://test.api/api/v1/agent/parse/file"
                assert kwargs["json"] == {
                    "file_name": "resume.pdf",
                    "language": "ch",
                    "enable_table": True,
                    "is_ocr": False,
                    "enable_formula": True,
                }
                assert "Authorization" not in kwargs["headers"]
                return MockResponse(
                    {
                        "code": 0,
                        "data": {
                            "task_id": "task_123",
                            "file_url": "https://oss.example/upload",
                        },
                    }
                )

            def put(self, url, **kwargs):
                assert url == "https://oss.example/upload"
                assert kwargs["data"].read() == b"%PDF-1.4 mock"
                return MockResponse(status_code=200)

        client = MinerUClient(base_url="https://test.api")
        client._session = MockSession()
        task = client.submit_file(file_path)
        assert task["task_id"] == "task_123"

    def test_base_url_accepts_legacy_v4_task_endpoint(self):
        from app.services.mineru_client import MinerUClient

        client = MinerUClient(
            base_url="https://mineru.net/api/v4/extract/task",
        )
        assert client.base_url == "https://mineru.net/api/v1/agent"
        assert client._parse_file_url == "https://mineru.net/api/v1/agent/parse/file"

    def test_extract_polls_and_downloads_markdown(self, tmp_path):
        from app.services.mineru_client import MinerUClient

        file_path = tmp_path / "resume.docx"
        file_path.write_bytes(b"mock-docx")

        class MockResponse:
            def __init__(self, payload=None, status_code=200, text=""):
                self.payload = payload
                self.status_code = status_code
                self.text = text

            def raise_for_status(self):
                pass

            def json(self):
                return self.payload

        class MockSession:
            def post(self, *args, **kwargs):
                return MockResponse(
                    {
                        "code": 0,
                        "data": {
                            "task_id": "task_123",
                            "file_url": "https://oss.example/upload",
                        },
                    }
                )

            def put(self, *args, **kwargs):
                return MockResponse(status_code=201)

            def get(self, url, **kwargs):
                if url.endswith("/parse/task_123"):
                    return MockResponse(
                        {
                            "code": 0,
                            "data": {
                                "task_id": "task_123",
                                "state": "done",
                                "markdown_url": "https://cdn.example/resume.md",
                            },
                        }
                    )
                assert url == "https://cdn.example/resume.md"
                return MockResponse(text="# Resume\nPython engineer")

        client = MinerUClient(
            base_url="https://test.api/api/v1/agent",
            poll_interval=0,
        )
        client._session = MockSession()
        assert client.extract(file_path) == "# Resume\nPython engineer"

    def test_mineru_failure_falls_back_to_markitdown(self, monkeypatch, tmp_path):
        from app.services.parser import _convert_via_mineru

        file_path = tmp_path / "resume.pdf"
        file_path.write_bytes(b"%PDF-1.4")

        class FailingClient:
            def __enter__(self):
                return self

            def __exit__(self, *args):
                pass

            def extract(self, path):
                raise RuntimeError("network unavailable")

        monkeypatch.setattr("app.services.mineru_client.MinerUClient", FailingClient)
        assert _convert_via_mineru(file_path) is None
