"""Resume-to-target-role skill gap analysis API."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile, status
from pydantic import BaseModel, Field

from app.models import GapAnalysisResponse, ResumeData
from app.services.gap_analyzer import GapAnalyzer
from app.services.parser import convert_document, parse_markdown_to_resume

router = APIRouter(prefix="/api/v1/analyze", tags=["analysis"])
_ALLOWED_EXTENSIONS = {".pdf", ".docx", ".doc", ".md", ".markdown"}


class GapFromResumeRequest(BaseModel):
    resume: ResumeData
    target_role: str = Field(min_length=1, max_length=120)
    target_job_description: str | None = Field(default=None, max_length=16000)


def get_gap_analyzer(request: Request) -> GapAnalyzer:
    analyzer = getattr(request.app.state, "gap_analyzer", None)
    if analyzer is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Gap analyzer is not ready. Check service startup logs.",
        )
    return analyzer


@router.post("/gap", response_model=GapAnalysisResponse)
async def analyze_gap(
    file: Annotated[UploadFile, File(description="Resume in PDF/DOCX/DOC/Markdown format")],
    target_role: Annotated[str, Form(min_length=1, max_length=120)] = "",
    target_job_description: Annotated[str | None, Form(max_length=16000)] = None,
    analyzer: GapAnalyzer = Depends(get_gap_analyzer),
) -> GapAnalysisResponse:
    """Parse a resume and identify skill gaps for the requested role."""
    filename = file.filename or ""
    if Path(filename).suffix.lower() not in _ALLOWED_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
        detail="Unsupported file type. Allowed: .pdf, .docx, .doc, .md, .markdown.",
        )

    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Empty file uploaded.")

    try:
        markdown = await convert_document(content, filename)
        resume = await asyncio.to_thread(parse_markdown_to_resume, markdown)
        return await asyncio.to_thread(
            analyzer.analyze,
            resume,
            target_role.strip(),
            target_job_description.strip() if target_job_description else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Gap analysis failed: {exc}",
        ) from exc


@router.post("/gap/from-resume", response_model=GapAnalysisResponse)
async def analyze_gap_from_resume(
    payload: GapFromResumeRequest,
    analyzer: GapAnalyzer = Depends(get_gap_analyzer),
) -> GapAnalysisResponse:
    """Analyze gaps from a previously parsed ResumeData payload."""
    try:
        return await asyncio.to_thread(
            analyzer.analyze,
            payload.resume,
            payload.target_role.strip(),
            payload.target_job_description.strip() if payload.target_job_description else None,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Gap analysis failed: {exc}",
        ) from exc
