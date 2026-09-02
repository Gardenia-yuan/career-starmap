"""Unified FastAPI facade for resume diagnosis, review and graph previews."""

from __future__ import annotations

import asyncio
import logging
import os
import re
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal

import httpx
from fastapi import Depends, FastAPI, File, HTTPException, Query, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field, ValidationError, model_validator
from starlette.concurrency import run_in_threadpool
from starlette.staticfiles import StaticFiles

from src.integration.normalized_jd_store import NormalizedJDStore
from src.integration.direct_jd_graph import DirectJDGraphMaterializer
from src.integration.source_hub_cleaning import SourceHubCleaningBridge
from src.platform.closed_loop import ClosedLoopService
from src.platform.graph_store import GraphPublicationStore
from src.platform.pipeline_store import PipelineRunNotFound, PipelineRunStore
from src.platform.publication import build_publication_preview
from src.platform.request_models import (
    AbilityChangesGraphPreviewRequest,
    DiagnoseRequest,
    GraphPreviewRequest,
    LearningPathRequest,
    NormalizedJDGraphPreviewRequest,
    ResumeUploadMetadata,
)
from src.platform.review_auth import require_review_token, review_auth_required
from src.platform.review_store import ReviewConflict, ReviewNotFound, ReviewStore
from src.platform.service import PlatformService, PlatformServiceUnavailable
from src.resume.parser import (
    MAX_FILE_BYTES,
    ResumeParseError,
    ResumeServiceUnavailable,
)
from src.resume.json_import import parse_json_bytes

ROOT = Path(__file__).resolve().parents[2]
LOGGER = logging.getLogger("career_starmap.platform")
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
PIPELINE_RUN_STORE = PipelineRunStore(
    os.getenv(
        "CAREER_PIPELINE_RUN_DB",
        str(ROOT / "data" / "runtime" / "pipeline_runs.db"),
    )
)
GRAPH_STORE = GraphPublicationStore(
    os.getenv(
        "CAREER_GRAPH_DB",
        str(ROOT / "data" / "runtime" / "published_graph.db"),
    )
)
CLOSED_LOOP_SERVICE = ClosedLoopService(
    dictionary_version=os.getenv("CAREER_DICTIONARY_VERSION", "production")
)
RESUME_UPLOAD_LIMITER = asyncio.Semaphore(4)
RESUME_UPLOAD_QUEUE_TIMEOUT_SECONDS = 1.0
PUBLICATION_SYNC_WAIT_SECONDS = 16.0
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


def _resume_upload_validation_detail(exc: ValidationError) -> str:
    error = exc.errors(include_url=False)[0]
    context_error = error.get("ctx", {}).get("error")
    if context_error is not None:
        return str(context_error)
    return str(error.get("msg", "简历上传元数据无效")).removeprefix("Value error, ")


def _parse_json_resume_upload(payload: bytes) -> dict[str, Any]:
    if len(payload) > MAX_FILE_BYTES:
        raise ResumeParseError("简历文件超过10MB限制")
    try:
        imported = parse_json_bytes(payload)
    except ValueError as exc:
        raise ResumeParseError(str(exc)) from exc
    try:
        return SERVICE.resume_parser.parse_json(imported).to_dict()
    except ResumeParseError:
        raise
    except (TypeError, ValueError, OverflowError) as exc:
        raise ResumeParseError("JSON 简历字段格式无效") from exc


def response(data: Any, *, message: str = "success", code: int = 200) -> dict[str, Any]:
    return {
        "code": code,
        "message": message,
        "data": data,
        "timestamp": datetime.now(UTC).isoformat(),
    }


async def _wait_for_publication(
    review_item_id: str,
    review_version: int,
) -> dict[str, Any] | None:
    deadline = asyncio.get_running_loop().time() + PUBLICATION_SYNC_WAIT_SECONDS
    while True:
        publication = GRAPH_STORE.get(
            review_item_id=review_item_id,
            review_version=review_version,
        )
        if publication is None or publication["remote_status"] != "pending":
            return publication
        if asyncio.get_running_loop().time() >= deadline:
            return publication
        await asyncio.sleep(0.02)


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


class ClosedLoopRunRequest(BaseModel):
    use_demo_data: bool = True
    candidates: list[dict[str, Any]] = Field(default_factory=list, max_length=500)
    resume_text: str | None = Field(default=None, min_length=3, max_length=200_000)

    @model_validator(mode="after")
    def require_source_records(self) -> ClosedLoopRunRequest:
        if not self.use_demo_data and not self.candidates:
            raise ValueError("candidates are required when use_demo_data is false")
        return self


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


@asynccontextmanager
async def lifespan(_: FastAPI):
    materializer = DirectJDGraphMaterializer(
        graph_store=GRAPH_STORE,
        kg_api_url=os.getenv("CAREER_KG_API_URL", ""),
        graph_import_token=os.getenv("CAREER_GRAPH_IMPORT_TOKEN", ""),
    )
    result = await materializer.backfill(NORMALIZED_JD_STORE)
    LOGGER.info(
        "normalized JD graph backfill total=%s materialized=%s failed=%s",
        result["total"],
        result["materialized"],
        result["failed"],
    )
    yield


app = FastAPI(
    title="职海星图统一平台 API",
    version="1.1.0",
    description=(
        "七层系统的统一演示接口：简历解析、人岗匹配、学习路径、可信度、"
        "图谱预览和人工审核。"
    ),
    lifespan=lifespan,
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


@app.get("/favicon.ico", include_in_schema=False, status_code=204)
def favicon() -> Response:
    return Response(status_code=204)


@app.get("/health")
def health() -> dict[str, Any]:
    return response(SERVICE.health())


@app.get("/api/v1/platform/overview")
def platform_overview() -> dict[str, Any]:
    overview = SERVICE.overview()
    overview["review_stats"] = REVIEW_STORE.stats()
    overview["pipeline_run_stats"] = PIPELINE_RUN_STORE.stats()
    overview["published_graph_stats"] = GRAPH_STORE.stats()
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
            metadata = ResumeUploadMetadata(
                filename=file.filename or "resume",
                content_type=file.content_type or "application/octet-stream",
            )
        except ValidationError as exc:
            raise HTTPException(
                status_code=422,
                detail=_resume_upload_validation_detail(exc),
            ) from exc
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
        parse_upload = (
            _parse_json_resume_upload
            if Path(metadata.filename).suffix.lower() == ".json"
            else lambda content: SERVICE.parse_resume_file(content, metadata.filename)
        )
        parse_task = asyncio.create_task(
            run_in_threadpool(parse_upload, payload)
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
    except PlatformServiceUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/v1/learning-paths")
def learning_path(request: LearningPathRequest) -> dict[str, Any]:
    try:
        path = SERVICE.build_learning_path(
            request.match_result.to_payload(),
            known_skills=request.known_skills,
        )
        return response(path.to_dict())
    except PlatformServiceUnavailable as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/v1/trust/assess")
def assess_trust(request: TrustRequest) -> dict[str, Any]:
    return response(SERVICE.assess_trust(request.records))


@app.post("/api/v1/system/closed-loop", status_code=201)
def run_closed_loop(request: ClosedLoopRunRequest) -> dict[str, Any]:
    """Run all seven layers and create the two mandatory human-review items."""

    try:
        result = CLOSED_LOOP_SERVICE.run(
            candidates=None if request.use_demo_data else request.candidates,
            resume_text=request.resume_text,
        )
        job_review = REVIEW_STORE.create(
            item_type="job_definition",
            payload=result["review_payloads"]["job_definition"],
            status="pending",
            reviewer_note="七层闭环自动生成，等待人工核验岗位名称、能力和证据。",
        )
        review_items: dict[str, Any] = {"job_definition": job_review}
        if result["review_payloads"]["ability_change"].get("changes"):
            review_items["ability_change"] = REVIEW_STORE.create(
                item_type="ability_change",
                payload=result["review_payloads"]["ability_change"],
                status="pending",
                reviewer_note="既有岗位能力变化候选，等待人工核验新增、删除和持续项。",
            )
        result["review_items"] = review_items
        PIPELINE_RUN_STORE.save(result)
        return response(result, message="closed_loop_completed", code=201)
    except (TypeError, ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.post("/api/v1/system/live-analysis", status_code=201)
def run_live_analysis() -> dict[str, Any]:
    """Analyze every persisted normalized JD without creating review work."""
    try:
        records = NORMALIZED_JD_STORE.list_all_records()
        result = CLOSED_LOOP_SERVICE.run(
            normalized_records=records,
            compact=True,
        )
        return response(result, message="live_analysis_completed", code=201)
    except (TypeError, ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@app.get("/api/v1/system/runs")
def list_closed_loop_runs(
    limit: int = Query(default=20, ge=1, le=100),
) -> dict[str, Any]:
    return response(PIPELINE_RUN_STORE.list(limit=limit))


@app.get("/api/v1/system/runs/{run_id}")
def get_closed_loop_run(run_id: str) -> dict[str, Any]:
    try:
        return response(PIPELINE_RUN_STORE.get(run_id)["result"])
    except PipelineRunNotFound as exc:
        raise HTTPException(status_code=404, detail="闭环运行记录不存在") from exc


def configured_kg_api_url() -> str | None:
    value = os.getenv("CAREER_KG_API_URL", "").strip().rstrip("/")
    return value or None


async def kg_graph_get(path: str, *, params: dict[str, Any] | None = None) -> Any:
    kg_api_url = configured_kg_api_url()
    if not kg_api_url:
        raise RuntimeError("Neo4j API is not configured")
    async with httpx.AsyncClient(timeout=8) as client:
        result = await client.get(f"{kg_api_url}{path}", params=params)
        result.raise_for_status()
        payload = result.json()
    return payload.get("data", payload)


@app.get("/api/v1/graph/explore")
async def explore_graph() -> dict[str, Any]:
    runs = PIPELINE_RUN_STORE.list(limit=1)
    latest_preview: dict[str, Any] | None = None
    latest_run_id: str | None = None
    if runs:
        latest = PIPELINE_RUN_STORE.get(runs[0]["run_id"])["result"]
        latest_preview = latest.get("graph")
        latest_run_id = latest.get("run_id")
    published_graph = GRAPH_STORE.merged_graph()
    graph_source = "published_store" if published_graph.get("nodes") else "empty"
    if configured_kg_api_url():
        try:
            published_graph = await kg_graph_get(
                "/integration/graph/explore",
                params={"depth": 2, "max_nodes": 80},
            )
            graph_source = "neo4j"
        except (httpx.HTTPError, RuntimeError, ValueError):
            pass
    return response(
        {
            "published_graph": published_graph,
            "latest_preview_graph": latest_preview,
            "latest_run_id": latest_run_id,
            "publications": GRAPH_STORE.list(limit=20),
            "graph_source": graph_source,
        }
    )


def _active_exploration_graph() -> dict[str, Any]:
    """Return the same graph source used by the public explorer."""

    published = GRAPH_STORE.merged_graph()
    if published.get("nodes"):
        return published
    runs = PIPELINE_RUN_STORE.list(limit=1)
    if not runs:
        return {"schema_version": "1.0", "nodes": [], "relationships": []}
    latest = PIPELINE_RUN_STORE.get(runs[0]["run_id"])["result"]
    return latest.get("graph") or {
        "schema_version": "1.0",
        "nodes": [],
        "relationships": [],
    }


@app.get("/api/v1/graph/search")
async def search_graph_entities(
    query: str = Query(min_length=1, max_length=200),
    limit: int = Query(default=20, ge=1, le=50),
) -> dict[str, Any]:
    """Search only the real published/latest graph currently available."""

    normalized = query.strip().casefold()
    if configured_kg_api_url():
        try:
            nodes = await kg_graph_get(
                "/integration/graph/search",
                params={"query": query.strip(), "limit": limit},
            )
            return response({"query": query.strip(), "nodes": nodes, "graph_source": "neo4j"})
        except (httpx.HTTPError, RuntimeError, ValueError):
            pass
    graph = _active_exploration_graph()
    matches: list[tuple[int, str, dict[str, Any]]] = []
    for node in graph.get("nodes") or []:
        properties = node.get("properties") or {}
        name = str(properties.get("name") or properties.get("title") or "")
        values = [
            name,
            str(node.get("label") or ""),
            str(properties.get("category") or ""),
            *(str(alias) for alias in properties.get("aliases") or []),
        ]
        haystack = " ".join(values).casefold()
        if normalized not in haystack:
            continue
        score = 0 if name.casefold() == normalized else 1 if name.casefold().startswith(normalized) else 2
        matches.append((score, name, node))
    matches.sort(key=lambda item: (item[0], item[1]))
    return response({"query": query.strip(), "nodes": [item[2] for item in matches[:limit]]})


@app.get("/api/v1/graph/paths")
async def graph_paths(
    start_key: str = Query(min_length=1, max_length=256),
    end_key: str = Query(min_length=1, max_length=256),
) -> dict[str, Any]:
    """Return a shortest path from the active graph without synthesizing edges."""

    if configured_kg_api_url():
        try:
            graph = await kg_graph_get(
                "/integration/graph/paths",
                params={"start_key": start_key, "end_key": end_key, "limit": 3},
            )
            return response({**graph, "graph_source": "neo4j"})
        except (httpx.HTTPError, RuntimeError, ValueError):
            pass
    graph = _active_exploration_graph()
    nodes = {
        str(node.get("key") or node.get("id") or ""): node
        for node in graph.get("nodes") or []
    }
    if start_key not in nodes or end_key not in nodes:
        raise HTTPException(status_code=404, detail="图谱路径端点不存在")
    adjacency: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for relation in graph.get("relationships") or []:
        source = str((relation.get("from") or {}).get("key") or "")
        target = str((relation.get("to") or {}).get("key") or "")
        if source and target:
            adjacency.setdefault(source, []).append((target, relation))
            adjacency.setdefault(target, []).append((source, relation))
    queue = [start_key]
    previous: dict[str, str | None] = {start_key: None}
    previous_relation: dict[str, dict[str, Any]] = {}
    while queue and end_key not in previous:
        current = queue.pop(0)
        for neighbor, relation in adjacency.get(current, []):
            if neighbor in previous:
                continue
            previous[neighbor] = current
            previous_relation[neighbor] = relation
            queue.append(neighbor)
    if end_key not in previous:
        return response(
            {"schema_version": "1.0", "nodes": [], "relationships": [], "path_count": 0}
        )
    path_keys: list[str] = []
    path_relationships: list[dict[str, Any]] = []
    cursor: str | None = end_key
    while cursor is not None:
        path_keys.append(cursor)
        if cursor in previous_relation:
            path_relationships.append(previous_relation[cursor])
        cursor = previous[cursor]
    path_keys.reverse()
    path_relationships.reverse()
    return response(
        {
            "schema_version": "1.0",
            "nodes": [nodes[key] for key in path_keys],
            "relationships": path_relationships,
            "path_count": 1,
        }
    )


@app.get("/api/v1/graph/neighbors/{node_key}")
async def graph_neighbors(
    node_key: str,
    depth: int = Query(default=1, ge=1, le=2),
    max_nodes: int = Query(default=80, ge=2, le=200),
    run_id: str | None = Query(default=None, min_length=1, max_length=128),
) -> dict[str, Any]:
    """Return a bounded 1–2 hop neighborhood for progressive graph expansion."""

    if not run_id and configured_kg_api_url():
        try:
            graph = await kg_graph_get(
                f"/integration/graph/neighbors/{node_key}",
                params={"depth": depth, "max_nodes": max_nodes},
            )
            return response({**graph, "focus_node_key": node_key, "depth": depth, "graph_source": "neo4j"})
        except (httpx.HTTPError, RuntimeError, ValueError):
            pass
    if run_id:
        try:
            graph = PIPELINE_RUN_STORE.get(run_id)["result"].get("graph") or {}
        except PipelineRunNotFound as exc:
            raise HTTPException(status_code=404, detail="图谱分析快照不存在") from exc
    else:
        graph = _active_exploration_graph()
    nodes = graph.get("nodes") or []
    relationships = graph.get("relationships") or []
    node_by_key = {
        str(node.get("key") or node.get("id") or ""): node
        for node in nodes
        if isinstance(node, dict)
    }
    if node_key not in node_by_key:
        raise HTTPException(status_code=404, detail="图谱节点不存在")

    adjacency: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for relation in relationships:
        if not isinstance(relation, dict):
            continue
        source = str((relation.get("from") or {}).get("key") or "")
        target = str((relation.get("to") or {}).get("key") or "")
        if not source or not target:
            continue
        adjacency.setdefault(source, []).append((target, relation))
        adjacency.setdefault(target, []).append((source, relation))

    selected = {node_key}
    frontier = {node_key}
    for _ in range(depth):
        next_frontier: set[str] = set()
        for current in sorted(frontier):
            for neighbor, _relation in adjacency.get(current, []):
                if neighbor in selected:
                    continue
                if len(selected) >= max_nodes:
                    break
                selected.add(neighbor)
                next_frontier.add(neighbor)
        frontier = next_frontier
        if not frontier or len(selected) >= max_nodes:
            break

    neighborhood_relationships = [
        relation
        for relation in relationships
        if str((relation.get("from") or {}).get("key") or "") in selected
        and str((relation.get("to") or {}).get("key") or "") in selected
    ]
    return response(
        {
            "schema_version": "1.0",
            "focus_node_key": node_key,
            "run_id": run_id,
            "depth": depth,
            "nodes": [node_by_key[key] for key in selected if key in node_by_key],
            "relationships": neighborhood_relationships,
            "truncated": len(selected) >= max_nodes,
        }
    )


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


@app.post(
    "/api/v1/reviews/{item_id}/publish",
    status_code=201,
    dependencies=[Depends(require_review_token)],
)
async def publish_review(item_id: str) -> dict[str, Any]:
    """Publish an eligible approved item locally and optionally mirror to Neo4j."""

    try:
        item = REVIEW_STORE.get(item_id)
        preview = build_publication_preview(item)
    except ReviewNotFound as exc:
        raise HTTPException(status_code=404, detail="review item not found") from exc
    except (TypeError, ValueError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not preview["external_publish_eligible"]:
        raise HTTPException(
            status_code=409,
            detail={
                "message": "审核项仍包含候选关系或发布阻断项",
                "blockers": preview["publication_blockers"],
                "candidate_relationship_count": preview[
                    "candidate_relationship_count"
                ],
            },
        )

    graph_payload = preview["graph_payload"]
    kg_api_url = os.getenv("CAREER_KG_API_URL", "").strip().rstrip("/")
    reservation = GRAPH_STORE.reserve(
        review_item_id=item["item_id"],
        review_version=item["version"],
        graph_payload=graph_payload,
        remote_enabled=bool(kg_api_url),
    )
    publication = reservation
    if kg_api_url and reservation["remote_reserved"]:
        remote_status = "failed"
        remote_detail: dict[str, Any] = {}
        try:
            graph_import_token = os.getenv(
                "CAREER_GRAPH_IMPORT_TOKEN", ""
            ).strip()
            headers = (
                {"X-Graph-Import-Token": graph_import_token}
                if graph_import_token
                else None
            )
            async with httpx.AsyncClient(timeout=15) as client:
                remote = await client.post(
                    f"{kg_api_url}/integration/graph-payloads",
                    json=graph_payload,
                    headers=headers,
                )
                remote.raise_for_status()
                remote_status = "imported"
                remote_detail = remote.json()
        except (httpx.HTTPError, ValueError) as exc:
            remote_status = "failed"
            remote_detail = {"error_type": type(exc).__name__}
        publication = GRAPH_STORE.complete_remote(
            publication_id=reservation["publication_id"],
            remote_status=remote_status,
            remote_detail=remote_detail,
        )
        publication["created"] = reservation["created"]
        publication["remote_reserved"] = reservation["remote_reserved"]
    elif kg_api_url and reservation["remote_status"] == "pending":
        publication = await _wait_for_publication(item["item_id"], item["version"])
        if publication is None:
            raise HTTPException(
                status_code=409,
                detail="publication reservation disappeared during synchronization",
            )
    writes_performed = bool(
        reservation["created"] or reservation["remote_reserved"]
    )
    return response(
        {
            **preview,
            "publication_status": "published",
            "writes_performed": writes_performed,
            "local_publication": publication,
            "neo4j_status": publication["remote_status"],
            "notice": (
                "图谱已写入本地可审计存储；full profile 下同时尝试幂等写入 Neo4j。"
            ),
        },
        message="published",
        code=201,
    )
