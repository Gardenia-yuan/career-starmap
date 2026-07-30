"""FastAPI application entry point for resume-JD matching service."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.config import settings
from app.routers import resume_router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan: init DB on startup, clean up on shutdown."""
    settings.data_dir.mkdir(parents=True, exist_ok=True)
    settings.resume_upload_dir.mkdir(parents=True, exist_ok=True)
    logger.info("Service starting (data_dir=%s)", settings.data_dir)

    from app.database import db
    await db.initialize()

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
