"""FastAPI application entry point for resume-JD matching service."""

from __future__ import annotations

import logging
import asyncio
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.routers import match_router, resume_router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    """Initialize DB and the read-only JD matching store on startup."""
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.resume_upload_dir.mkdir(parents=True, exist_ok=True)
    logger.info("Service starting (data_dir=%s)", settings.data_dir)

    from app.database import db
    await db.initialize()

    from rag.evidence_store import EvidenceStore
    from app.services.matcher import JobMatcher

    def load_matcher() -> JobMatcher:
        store = EvidenceStore.from_jsonl(settings.rag_jobs_jsonl, use_reranker=False)
        logger.info("EvidenceStore ready: %d JSONL records", len(store.records))
        return JobMatcher(store)

    app.state.matcher = await asyncio.to_thread(load_matcher)
    logger.info("JobMatcher ready")

    yield

    from app.database import db
    await db.close()
    logger.info("Service shut down")


app = FastAPI(
    title="PJF Baseline - Resume/JD Matching Service",
    description="Multi-source heterogeneous data-driven job and skill graph matching system",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(resume_router)
app.include_router(match_router)


@app.get("/health")
async def health_check():
    return {"status": "ok", "version": "0.1.0", "data_dir": str(settings.data_dir)}


@app.get("/")
async def root():
    return {
        "service": "PJF Baseline - Resume/JD Matching Service",
        "version": "0.1.0",
        "docs": "/docs",
    }
