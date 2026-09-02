"""Resume upload to JD matching API."""

from __future__ import annotations

import asyncio
import logging
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from pydantic import BaseModel, Field

from app.models import MatchResponse, ResumeData
from app.services.matcher import JobMatcher
from app.services.parser import convert_document, parse_markdown_to_resume

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/match", tags=["matching"])
_ALLOWED_EXTENSIONS = {".pdf", ".docx", ".doc", ".md", ".markdown"}


class MatchFromResumeRequest(BaseModel):
    resume: ResumeData
    top_k: int = Field(default=10, ge=1, le=20)
    target_role: str | None = Field(default=None, max_length=120)


def get_matcher(request: Request) -> JobMatcher:
    """Read the singleton matcher prepared by the application lifespan."""
    matcher = getattr(request.app.state, "matcher", None)
    if matcher is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="JD matcher is not ready. Check service startup logs.",
        )
    return matcher


@router.post("/jobs", response_model=MatchResponse)
async def match_jobs(
    file: Annotated[UploadFile, File(description="Resume in PDF/DOCX/DOC/Markdown format")],
    top_k: Annotated[int, Form(ge=1, le=20)] = 10,
    target_role: Annotated[str | None, Form(max_length=120)] = None,
    matcher: JobMatcher = Depends(get_matcher),
) -> MatchResponse:
    """Parse an uploaded resume and return the best matching JD records."""
    filename = file.filename or ""
    suffix = Path(filename).suffix.lower()
    if suffix not in _ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
        detail="Unsupported file type. Allowed: .pdf, .docx, .doc, .md, .markdown.",
        )

    content = await file.read()
    if not content:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Empty file uploaded.",
        )

    try:
        markdown = await convert_document(content, filename)
        resume = await asyncio.to_thread(parse_markdown_to_resume, markdown)
    except Exception as exc:
        logger.exception("Resume parsing failed for matching request: %s", filename)
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Resume parsing failed: {exc}",
        ) from exc

    return await matcher.match_async(
        resume=resume,
        top_k=top_k,
        target_role=target_role.strip() if target_role else None,
    )


@router.post("/jobs/from-resume", response_model=MatchResponse)
async def match_jobs_from_resume(
    payload: MatchFromResumeRequest,
    matcher: JobMatcher = Depends(get_matcher),
) -> MatchResponse:
    """Match jobs from a previously parsed ResumeData payload."""
    return await matcher.match_async(
        resume=payload.resume,
        top_k=payload.top_k,
        target_role=payload.target_role.strip() if payload.target_role else None,
    )
