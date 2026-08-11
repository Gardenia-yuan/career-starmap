"""Resume parser service.

Pipeline:
    1. Convert PDF/DOCX -> Markdown (MinerU cloud API, fallback markitdown);
       Markdown input is used directly
    2. Extract structured JSON via LLM
    3. Restore month-inclusive dates from raw markdown
    4. Validate against ResumeData schema
"""

from __future__ import annotations

import json
import logging
import re
import tempfile
from pathlib import Path
from typing import Any, Optional

from app.agents import LLMFactory
from app.agents.base_agent import BaseAgent
from app.config import settings
from app.models import ResumeData
from app.prompts.resume_parse import (
    RESUME_PARSE_SYSTEM_PROMPT,
    RESUME_PARSE_TASK_PROMPT,
)

logger = logging.getLogger(__name__)

_MARKDOWN_EXTENSIONS = {".md", ".markdown"}


# ---------------------------------------------------------------------------
# Date restoration (adapted from Resume-Matcher)
# ---------------------------------------------------------------------------

# Matches month-inclusive date ranges like "Jan 2020 - Dec 2023"
_MD_DATE_RE = re.compile(
    r"(?:(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?"
    r"|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?"
    r"|Dec(?:ember)?)"
    r"\.?\s+\d{4})"
    r"(?:\s*[\u2013\u2014-]\s*"
    r"(?:(?:Jan(?:uary)?|Feb(?:ruary)?|Mar(?:ch)?|Apr(?:il)?|May|Jun(?:e)?"
    r"|Jul(?:y)?|Aug(?:ust)?|Sep(?:tember)?|Oct(?:ober)?|Nov(?:ember)?"
    r"|Dec(?:ember)?)"
    r"\.?\s+\d{4}"
    r"|Present|Current|Now|Ongoing))?",
    re.IGNORECASE,
)


def _extract_markdown_dates(markdown: str) -> list[str]:
    """Extract month-inclusive date ranges from markdown text."""
    return _MD_DATE_RE.findall(markdown)


def restore_dates_from_markdown(
    parsed_data: dict[str, Any],
    markdown: str,
) -> dict[str, Any]:
    """Patch year-only dates with month-inclusive dates from raw markdown."""
    md_dates = _extract_markdown_dates(markdown)
    if not md_dates:
        return parsed_data

    year_to_full: dict[str, str] = {}
    year_only_re = re.compile(r"\d{4}")
    for md_date in md_dates:
        years_in_date = year_only_re.findall(md_date)
        if years_in_date:
            year_key = " - ".join(years_in_date)
            if year_key not in year_to_full:
                normalized = re.sub(
                    r"\s*[\u2013\u2014-]\s*", " - ", md_date.strip()
                )
                year_to_full[year_key] = normalized

    if not year_to_full:
        return parsed_data

    patched = 0
    for section_key in (
        "work_experience", "workExperience",
        "education", "projects", "personalProjects",
    ):
        entries = parsed_data.get(section_key, [])
        if not isinstance(entries, list):
            continue
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            years = entry.get("years", "")
            if not isinstance(years, str) or not years:
                continue
            if re.search(
                r"(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)",
                years, re.IGNORECASE,
            ):
                continue
            if years in year_to_full:
                entry["years"] = year_to_full[years]
                patched += 1

    if patched:
        logger.info("Restored months in %d date fields", patched)

    return parsed_data


# ---------------------------------------------------------------------------
# Document conversion
# ---------------------------------------------------------------------------

def _convert_via_mineru(file_path: Path) -> Optional[str]:
    """Convert PDF/Word to Markdown using MinerU cloud API."""
    try:
        from app.services.mineru_client import MinerUClient
        with MinerUClient() as client:
            md = client.extract(file_path)
            if md:
                logger.info("MinerU OK (%d chars)", len(md))
                return md
            return None
    except Exception as e:
        logger.warning("MinerU failed: %s, falling back", e)
        return None


def _convert_via_markitdown(file_path: Path) -> str:
    """Convert PDF/Word to Markdown using markitdown (local fallback)."""
    from markitdown import MarkItDown
    md = MarkItDown()
    result = md.convert(str(file_path))
    text = result.text_content or ""
    logger.info("markitdown OK (%d chars)", len(text))
    return text


async def convert_document(content: bytes, filename: str) -> str:
    """Convert resume bytes to Markdown.

    Markdown resumes are already in the parser's native format and bypass
    document conversion. PDF/Word files continue through MinerU and the local
    MarkItDown fallback.
    """
    suffix = Path(filename).suffix.lower()
    if suffix in _MARKDOWN_EXTENSIONS:
        try:
            return content.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise ValueError("Markdown resume must be UTF-8 encoded.") from exc

    with tempfile.NamedTemporaryFile(suffix=suffix, delete=False) as tmp:
        tmp.write(content)
        tmp_path = Path(tmp.name)
    try:
        md = _convert_via_mineru(tmp_path)
        if md:
            return md
        return _convert_via_markitdown(tmp_path)
    finally:
        tmp_path.unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# LLM-based structured extraction
# ---------------------------------------------------------------------------

def parse_markdown_to_resume(markdown_text: str) -> ResumeData:
    """Parse resume markdown to structured ResumeData via LLM."""
    llm = LLMFactory.create()
    agent = BaseAgent(
        model=llm,
        system_prompt=RESUME_PARSE_SYSTEM_PROMPT,
        json_output=True,
        exclude_think=False,
    )

    raw_output = agent.invoke(
        {"resume_text": markdown_text},
        task_prompt=RESUME_PARSE_TASK_PROMPT,
    )

    if isinstance(raw_output, dict):
        parsed = raw_output
    elif isinstance(raw_output, str):
        try:
            parsed = json.loads(raw_output)
        except json.JSONDecodeError:
            logger.error("LLM returned non-JSON: %.200s", raw_output)
            parsed = {
                "summary": "", "technical_skills": [],
                "work_experience": [], "education": [],
                "projects": [], "certifications": [],
            }
    else:
        logger.warning("Unexpected LLM output type: %s", type(raw_output))
        parsed = {
            "summary": "", "technical_skills": [],
            "work_experience": [], "education": [],
            "projects": [], "certifications": [],
        }

    # Restore dates from raw markdown
    parsed = restore_dates_from_markdown(parsed, markdown_text)
    parsed["raw_text"] = markdown_text

    return ResumeData.model_validate(parsed)


__all__ = [
    "convert_document",
    "parse_markdown_to_resume",
    "restore_dates_from_markdown",
]
