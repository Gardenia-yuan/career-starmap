"""Unified FastAPI facade for resume diagnosis, review and graph previews."""

from __future__ import annotations

import asyncio
import os
import re
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal

import httpx
from fastapi import Depends, FastAPI, File, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool
from starlette.staticfiles import StaticFiles

from src.integration.normalized_jd_store import NormalizedJDStore
from src.integration.source_hub_cleaning import SourceHubCleaningBridge
from src.platform.publication import build_publication_preview
from src.platform.request_models import (
    AbilityChangesGraphPreviewRequest,
    DiagnoseRequest,
    GraphPreviewRequest,
    LearningPathRequest,
    NormalizedJDGraphPreviewRequest,
)
from src.platform.review_auth import require_review_token, review_auth_required
from src.platform.review_store import ReviewConflict, ReviewNotFound, ReviewStore
from src.platform.service import PlatformService
from src.recommendation.learning_path import LearningPathService
from src.resume.parser import (
    MAX_FILE_BYTES,
    ResumeParseError,
    ResumeServiceUnavailable,
)

ROOT = Path(__file__).resolve().parents[2]
STATIC_INDEX = Path(__file__).resolve().parent / "static" / "index.html"
SERVICE = PlatformService(
    dictionary_version=os.getenv("CAREER_DICTIONARY_VERSION", "production")
)
REVIEW_STORE = ReviewStore(
    os.getenv("CAREER_REVIEW_DB", str(ROOT / "data" / "runtime" / "reviews.db"))
)
NORMALIZED_JD_STORE = NormalizedJDStore(
    os.getenv(
        "CAREER_NORMALIZED_JD_DB",
        str(ROOT / "data" / "runtime" / "normalized_jds.db"),
    )
)
RESUME_UPLOAD_LIMITER = asyncio.Semaphore(4)
RESUME_UPLOAD_QUEUE_TIMEOUT_SECONDS = 1.0
RESUME_UPLOAD_TOTAL_TIMEOUT_SECONDS = max(
    40.0,
    float(
        getattr(
            SERVICE.resume_parser.document_extractor,
            "timeout_seconds",
            30.0,
        )
    )
    + 10.0,
)


def _release_resume_slot(
    task: asyncio.Task[Any],
    limiter: asyncio.Semaphore,
) -> None:
    try:
        task.exception()
    except asyncio.CancelledError:
        pass
    finally:
        limiter.release()


def response(data: Any, *, message: str = "success", code: int = 200) -> dict[str, Any]:
    return {
        "code": code,
        "message": message,
        "data": data,
        "timestamp": datetime.now(UTC).isoformat(),
    }


class ResumeTextRequest(BaseModel):
    text: str = Field(min_length=3, max_length=200_000)


class TrustRequest(BaseModel):
    records: list[dict[str, Any]] = Field(min_length=1, max_length=500)


class SourceHubNormalizeRequest(BaseModel):
    records: list[dict[str, Any]] = Field(min_length=1, max_length=500)
    dictionary_version: str = Field(default="production", min_length=1, max_length=64)


class SourceReprocessRequest(BaseModel):
    raw_job_version_id: str = Field(
        min_length=1,
        max_length=128,
        pattern=r"^[a-zA-Z0-9_-]+$",
    )


@lru_cache(maxsize=4)
def source_hub_cleaning_bridge(dictionary_version: str) -> SourceHubCleaningBridge:
    return SourceHubCleaningBridge(dictionary_version)


def configured_source_hub_url() -> str | None:
    value = os.getenv("CAREER_SOURCE_HUB_URL", "").strip().rstrip("/")
    return value or None


async def source_hub_request(
    method: str,
    path: str,
    *,
    request_timeout: float = 5,
) -> httpx.Response:
    source_hub_url = configured_source_hub_url()
    if not source_hub_url:
        raise HTTPException(status_code=503, detail="Source Hub 尚未配置")
    try:
        async with httpx.AsyncClient(timeout=request_timeout) as client:
            result = await client.request(method, f"{source_hub_url}{path}")
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=503, detail="Source Hub 暂时不可用") from exc
    return result


class ReviewCreateRequest(BaseModel):
    item_type: Literal["job_definition", "ability_change"]
    payload: dict[str, Any]
    status: Literal["draft", "pending"] = "pending"
    reviewer_note: str = Field(default="", max_length=2000)


class ReviewUpdateRequest(BaseModel):
    expected_version: int = Field(ge=1)
    status: Literal["draft", "pending", "approved", "rejected"]
    reviewer_note: str = Field(default="", max_length=2000)
    payload_patch: dict[str, Any] = Field(default_factory=dict)


app = FastAPI(
    title="职海星图统一平台 API",
    version="1.1.0",
    description=(
        "七层系统的统一演示接口：简历解析、人岗匹配、学习路径、可信度、"
        "图谱预览和人工审核。"
    ),
)

origins = [
    value.strip()
    for value in os.getenv("CAREER_CORS_ORIGINS", "http://localhost:8080").split(",")
    if value.strip()
]
app.add_middleware(
    CORSMiddleware,
    allow_origins=origins,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PATCH"],
    allow_headers=["Content-Type", "X-Review-Token"],
)
app.mount(
    "/static",
    StaticFiles(directory=STATIC_INDEX.parent),
    name="static",
)


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def dashboard() -> str:
    return STATIC_INDEX.read_text(encoding="utf-8")


@app.get("/health")
def health() -> dict[str, Any]:
    return response(SERVICE.health())


@app.get("/api/v1/platform/overview")
def platform_overview() -> dict[str, Any]:
    overview = SERVICE.overview()
    overview["review_stats"] = REVIEW_STORE.stats()
    overview["review_auth_required"] = review_auth_required()
    return response(overview)


@app.post("/api/v1/resumes/parse-text")
def parse_resume_text(request: ResumeTextRequest) -> dict[str, Any]:
    try:
        return response(SERVICE.parse_resume_text(request.text))
    except ResumeParseError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/v1/resumes/upload")
async def parse_resume_upload(
    file: Annotated[UploadFile, File(...)],
) -> dict[str, Any]:
    limiter = RESUME_UPLOAD_LIMITER
    acquired = False
    release_deferred = False
    parse_task: asyncio.Task[dict[str, Any]] | None = None
    try:
        try:
            await asyncio.wait_for(
                limiter.acquire(),
                timeout=RESUME_UPLOAD_QUEUE_TIMEOUT_SECONDS,
            )
        except TimeoutError as exc:
            raise HTTPException(
                status_code=429,
                detail="简历解析繁忙，请稍后重试",
                headers={"Retry-After": "2"},
            ) from exc
        acquired = True
        payload = await file.read(MAX_FILE_BYTES + 1)
        parse_task = asyncio.create_task(
            run_in_threadpool(
                SERVICE.parse_resume_file,
                payload,
                file.filename or "resume",
            )
        )
        try:
            parsed = await asyncio.wait_for(
                asyncio.shield(parse_task),
                timeout=RESUME_UPLOAD_TOTAL_TIMEOUT_SECONDS,
            )
        except TimeoutError as exc:
            release_deferred = True
            parse_task.add_done_callback(
                lambda completed: _release_resume_slot(completed, limiter)
            )
            raise HTTPException(
                status_code=504,
                detail="简历解析超时，请稍后重试",
            ) from exc
        return response(parsed)
    except asyncio.CancelledError:
        if acquired and parse_task is not None and not parse_task.done():
            release_deferred = True
            parse_task.add_done_callback(
                lambda completed: _release_resume_slot(completed, limiter)
            )
        raise
    except ResumeServiceUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except ResumeParseError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    finally:
        if acquired and not release_deferred:
            limiter.release()
        await file.close()


@app.post("/api/v1/matches/diagnose")
def diagnose(request: DiagnoseRequest) -> dict[str, Any]:
    try:
        return response(
            SERVICE.diagnose(
                resume_profile=request.resume_profile.to_payload(),
                target_role=request.target_role.to_payload(),
            )
        )
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/v1/learning-paths")
def learning_path(request: LearningPathRequest) -> dict[str, Any]:
    path = LearningPathService().build(
        request.match_result.to_payload(),
        known_skills=request.known_skills,
    )
    return response(path.to_dict())


@app.post("/api/v1/trust/assess")
def assess_trust(request: TrustRequest) -> dict[str, Any]:
    return response(SERVICE.assess_trust(request.records))


@app.post("/api/v1/sources/normalize")
def normalize_source_hub_records(
    request: SourceHubNormalizeRequest,
) -> dict[str, Any]:
    """Run acquired JD candidates through scope filtering and existing cleaning."""

    try:
        bridge = source_hub_cleaning_bridge(request.dictionary_version)
    except (KeyError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    return response(bridge.normalize_batch(request.records))


@app.get("/api/v1/sources/normalized-jds")
def list_normalized_source_jds(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=500),
    source_name: str | None = Query(default=None, min_length=1, max_length=128),
) -> dict[str, Any]:
    return response(
        NORMALIZED_JD_STORE.list_normalized(
            offset=offset,
            limit=limit,
            source_name=source_name,
        )
    )


@app.get("/api/v1/sources/normalized-jds/{raw_job_version_id}")
def normalized_source_jd(raw_job_version_id: str) -> dict[str, Any]:
    record = NORMALIZED_JD_STORE.get_normalized(raw_job_version_id)
    if record is None:
        raise HTTPException(status_code=404, detail="规范化 JD 不存在")
    return response(record)


@app.get("/api/v1/sources/ingestion-events")
def source_ingestion_events(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=50, ge=1, le=500),
    problem_only: bool = Query(default=False),
) -> dict[str, Any]:
    return response(
        NORMALIZED_JD_STORE.list_events(
            offset=offset,
            limit=limit,
            problem_only=problem_only,
        )
    )


@app.get("/api/v1/sources/pipeline/status")
async def source_pipeline_status() -> dict[str, Any]:
    source_hub_url = configured_source_hub_url()
    source_hub: dict[str, Any] = {
        "configured": bool(source_hub_url),
        "reachable": False,
        "metrics": None,
    }
    if source_hub_url:
        try:
            async with httpx.AsyncClient(timeout=3) as client:
                result = await client.get(f"{source_hub_url}/api/v1/metrics/summary")
                result.raise_for_status()
                source_hub.update(reachable=True, metrics=result.json())
        except (httpx.HTTPError, ValueError):
            pass
    return response(
        {
            "normalized_store": NORMALIZED_JD_STORE.stats(),
            "source_hub": source_hub,
            "automatic_consumer": {
                "stream": os.getenv("CAREER_SOURCE_STREAM", "jd.raw.events"),
                "group": os.getenv("CAREER_CLEANING_GROUP", "cleaning-trust-group"),
            },
        }
    )


@app.get("/api/v1/sources/registry")
async def source_registry(
    offset: int = Query(default=0, ge=0),
    limit: int = Query(default=100, ge=1, le=200),
) -> dict[str, Any]:
    result = await source_hub_request(
        "GET", f"/api/v1/sources?offset={offset}&limit={limit}"
    )
    if result.is_error:
        raise HTTPException(status_code=502, detail="Source Hub 来源列表读取失败")
    return response(result.json())


@app.post(
    "/api/v1/sources/registry/{source_id}/{action}",
    status_code=202,
    dependencies=[Depends(require_review_token)],
)
async def control_source(
    source_id: str,
    action: Literal["enable", "disable", "run"],
) -> dict[str, Any]:
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,128}", source_id):
        raise HTTPException(status_code=422, detail="来源 ID 格式无效")
    result = await source_hub_request(
        "POST", f"/api/v1/sources/{source_id}/{action}", request_timeout=10
    )
    if result.status_code == 404:
        raise HTTPException(status_code=404, detail="来源不存在")
    if result.status_code == 409:
        raise HTTPException(status_code=409, detail="来源尚未启用")
    if result.is_error:
        raise HTTPException(status_code=502, detail="Source Hub 来源控制失败")
    return response(
        result.json(),
        message="queued" if action == "run" else "success",
        code=202,
    )


@app.post(
    "/api/v1/sources/reprocess",
    status_code=202,
    dependencies=[Depends(require_review_token)],
)
async def reprocess_source_version(request: SourceReprocessRequest) -> dict[str, Any]:
    result = await source_hub_request(
        "POST",
        f"/api/v1/raw-job-versions/{request.raw_job_version_id}/reprocess",
    )
    if result.status_code == 404:
        raise HTTPException(status_code=404, detail="原始 JD 版本不存在")
    if result.is_error:
        raise HTTPException(status_code=502, detail="Source Hub 拒绝了重新清洗请求")
    return response(result.json(), message="queued", code=202)


@app.post("/api/v1/graph/preview")
def graph_preview(request: GraphPreviewRequest) -> dict[str, Any]:
    try:
        return response(SERVICE.graph_preview(request.job_definition.to_payload()))
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/v1/graph/preview/normalized-jds")
def normalized_jd_graph_preview(
    request: NormalizedJDGraphPreviewRequest,
) -> dict[str, Any]:
    try:
        records = [record.to_payload() for record in request.records]
        return response(SERVICE.normalized_jd_graph_preview(records))
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/v1/graph/preview/ability-changes")
def ability_changes_graph_preview(
    request: AbilityChangesGraphPreviewRequest,
) -> dict[str, Any]:
    try:
        changes = [change.to_payload() for change in request.changes]
        return response(SERVICE.ability_changes_graph_preview(changes))
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post(
    "/api/v1/reviews",
    status_code=201,
    dependencies=[Depends(require_review_token)],
)
def create_review(request: ReviewCreateRequest) -> dict[str, Any]:
    try:
        item = REVIEW_STORE.create(
            item_type=request.item_type,
            payload=request.payload,
            status=request.status,
            reviewer_note=request.reviewer_note,
        )
        return response(item, message="created", code=201)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get(
    "/api/v1/reviews",
    dependencies=[Depends(require_review_token)],
)
def list_reviews(
    item_type: str | None = None,
    status: str | None = None,
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    try:
        return response(
            REVIEW_STORE.list(item_type=item_type, status=status, limit=limit)
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get(
    "/api/v1/reviews/{item_id}",
    dependencies=[Depends(require_review_token)],
)
def get_review(item_id: str) -> dict[str, Any]:
    try:
        return response(REVIEW_STORE.get(item_id))
    except ReviewNotFound as exc:
        raise HTTPException(status_code=404, detail="review item not found") from exc


@app.patch(
    "/api/v1/reviews/{item_id}",
    dependencies=[Depends(require_review_token)],
)
def update_review(item_id: str, request: ReviewUpdateRequest) -> dict[str, Any]:
    try:
        item = REVIEW_STORE.revise(
            item_id,
            expected_version=request.expected_version,
            status=request.status,
            reviewer_note=request.reviewer_note,
            payload_patch=request.payload_patch,
        )
        return response(item)
    except ReviewNotFound as exc:
        raise HTTPException(status_code=404, detail="review item not found") from exc
    except ReviewConflict as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get(
    "/api/v1/reviews/{item_id}/audit",
    dependencies=[Depends(require_review_token)],
)
def review_audit(item_id: str) -> dict[str, Any]:
    try:
        return response(REVIEW_STORE.audit(item_id))
    except ReviewNotFound as exc:
        raise HTTPException(status_code=404, detail="review item not found") from exc


@app.get(
    "/api/v1/reviews/{item_id}/publication-preview",
    dependencies=[Depends(require_review_token)],
)
def review_publication_preview(item_id: str) -> dict[str, Any]:
    try:
        item = REVIEW_STORE.get(item_id)
        if item["status"] != "approved":
            raise HTTPException(
                status_code=409,
                detail="review item must be approved before publication preview",
            )
        return response(build_publication_preview(item))
    except ReviewNotFound as exc:
        raise HTTPException(status_code=404, detail="review item not found") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
