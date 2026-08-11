"""Resume upload and parsing API routes."""

from __future__ import annotations

import logging
import uuid

from fastapi import APIRouter, File, HTTPException, UploadFile, status

from app.config import settings
from app.models import ResumeData
from app.services.parser import convert_document, parse_markdown_to_resume

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/v1/resume", tags=["resume"])

_ALLOWED_EXTS = {".pdf", ".docx", ".doc", ".md", ".markdown"}


@router.post("/parse", response_model=ResumeData)
async def parse_resume(file: UploadFile = File(...)) -> ResumeData:
    """Upload and parse a resume file (PDF/DOCX/Markdown).

    Returns structured ResumeData with extracted skills, experience, education, etc.
    """
    suffix = _get_suffix(file.filename)
    if suffix not in _ALLOWED_EXTS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unsupported file type '{suffix}'. "
                   f"Allowed: {', '.join(sorted(_ALLOWED_EXTS))}",
        )

    content = await file.read()
    if not content:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Empty file uploaded.",
        )

    # Save uploaded file for traceability
    file_id = uuid.uuid4().hex
    save_path = settings.resume_upload_dir / f"{file_id}_{file.filename}"
    save_path.parent.mkdir(parents=True, exist_ok=True)
    save_path.write_bytes(content)
    logger.info("Resume saved: %s (%d bytes)", save_path.name, len(content))

    try:
        markdown = await convert_document(content, file.filename)
        resume_data = parse_markdown_to_resume(markdown)
        logger.info(
            "Resume parsed: %s (%d skills, %d work experiences)",
            file.filename,
            len(resume_data.technical_skills),
            len(resume_data.work_experience),
        )
        return resume_data
    except Exception as e:
        logger.exception("Resume parsing failed for %s", file.filename)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=f"Resume parsing failed: {e}",
        )


def _get_suffix(filename: str | None) -> str:
    if not filename:
        return ""
    idx = filename.rfind(".")
    if idx == -1:
        return ""
    return filename[idx:].lower()
