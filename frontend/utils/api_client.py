"""Synchronous HTTP client used by the Streamlit frontend."""

from __future__ import annotations

import mimetypes
from typing import Any

import httpx

from frontend.config import config

_MATCH_TIMEOUT_SECONDS = 450.0


def _raise_with_detail(response: httpx.Response) -> None:
    """Expose FastAPI's useful error detail in the Streamlit UI."""
    if response.is_success:
        return
    try:
        detail = response.json().get("detail", response.text)
    except ValueError:
        detail = response.text
    raise RuntimeError(f"API {response.status_code}: {detail}")


def match_jobs(
    file_content: bytes,
    filename: str,
    top_k: int = 10,
    target_role: str | None = None,
) -> dict[str, Any]:
    """Upload a resume and return ranked JD matching results."""
    content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    data: dict[str, str] = {"top_k": str(top_k)}
    if target_role and target_role.strip():
        data["target_role"] = target_role.strip()

    with httpx.Client(timeout=_MATCH_TIMEOUT_SECONDS) as client:
        response = client.post(
            f"{config.api_base_url}/api/v1/match/jobs",
            files={"file": (filename, file_content, content_type)},
            data=data,
        )
    _raise_with_detail(response)
    return response.json()


def parse_resume(file_content: bytes, filename: str) -> dict[str, Any]:
    """Parse a resume once for reuse by the matching and gap-analysis pages."""
    content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    with httpx.Client(timeout=_MATCH_TIMEOUT_SECONDS) as client:
        response = client.post(
            f"{config.api_base_url}/api/v1/resume/parse",
            files={"file": (filename, file_content, content_type)},
        )
    _raise_with_detail(response)
    return response.json()


def match_jobs_from_resume(
    resume: dict[str, Any],
    top_k: int = 10,
    target_role: str | None = None,
) -> dict[str, Any]:
    """Match jobs using already parsed ResumeData without parsing again."""
    payload: dict[str, Any] = {"resume": resume, "top_k": top_k}
    if target_role and target_role.strip():
        payload["target_role"] = target_role.strip()
    with httpx.Client(timeout=_MATCH_TIMEOUT_SECONDS) as client:
        response = client.post(
            f"{config.api_base_url}/api/v1/match/jobs/from-resume",
            json=payload,
        )
    _raise_with_detail(response)
    return response.json()


def analyze_gap(
    file_content: bytes,
    filename: str,
    target_role: str,
    target_job_description: str | None = None,
) -> dict[str, Any]:
    """Upload a resume and request target-role skill gap analysis."""
    content_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"
    data = {"target_role": target_role.strip()}
    if target_job_description and target_job_description.strip():
        data["target_job_description"] = target_job_description.strip()

    with httpx.Client(timeout=_MATCH_TIMEOUT_SECONDS) as client:
        response = client.post(
            f"{config.api_base_url}/api/v1/analyze/gap",
            files={"file": (filename, file_content, content_type)},
            data=data,
        )
    _raise_with_detail(response)
    return response.json()


def analyze_gap_from_resume(
    resume: dict[str, Any],
    target_role: str,
    target_job_description: str | None = None,
) -> dict[str, Any]:
    """Analyze gaps using already parsed ResumeData without parsing again."""
    payload: dict[str, Any] = {
        "resume": resume,
        "target_role": target_role.strip(),
    }
    if target_job_description and target_job_description.strip():
        payload["target_job_description"] = target_job_description.strip()
    with httpx.Client(timeout=_MATCH_TIMEOUT_SECONDS) as client:
        response = client.post(
            f"{config.api_base_url}/api/v1/analyze/gap/from-resume",
            json=payload,
        )
    _raise_with_detail(response)
    return response.json()


def generate_learning_path(gap_analysis: dict[str, Any]) -> dict[str, Any]:
    """Generate a path from the already computed gap-analysis response."""
    with httpx.Client(timeout=_MATCH_TIMEOUT_SECONDS) as client:
        response = client.post(
            f"{config.api_base_url}/api/v1/plan/learning-path",
            json=gap_analysis,
        )
    _raise_with_detail(response)
    return response.json()
