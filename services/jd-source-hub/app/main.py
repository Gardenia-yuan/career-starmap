import asyncio
from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text

from app.api.v1 import (
    agents,
    batches,
    dead_letters,
    events,
    jds,
    metrics,
    raw_jobs,
    signals,
    sources,
    stats,
    tasks,
    uploads,
)
from app.core.config import get_settings
from app.core.database import SessionFactory
from app.core.logging import configure_logging


@asynccontextmanager
async def lifespan(app: FastAPI):
    configure_logging(get_settings().log_level)
    yield


app = FastAPI(title="职海星图 - 多源 JD 数据采集层", version="0.1.0", lifespan=lifespan)
for router in (
    agents.router,
    sources.router,
    batches.router,
    tasks.router,
    raw_jobs.router,
    events.router,
    dead_letters.router,
    metrics.router,
    uploads.router,
    jds.router,
    signals.router,
    stats.router,
):
    app.include_router(router, prefix="/api/v1")


@app.exception_handler(RequestValidationError)
async def validation_error(_: Request, exc: RequestValidationError):
    return JSONResponse(
        status_code=422,
        content={
            "error": {
                "code": "validation_error",
                "message": "请求校验失败",
                "details": exc.errors(),
            }
        },
    )


@app.exception_handler(Exception)
async def unhandled(_: Request, exc: Exception):
    return JSONResponse(
        status_code=500, content={"error": {"code": "internal_error", "message": "内部服务错误"}}
    )


@app.get("/health/live", tags=["health"])
async def live():
    return {"status": "ok"}


@app.get("/health/ready", tags=["health"])
async def ready():
    checks: dict[str, Any] = {"postgresql": False, "redis": False, "object_storage": False}
    try:
        async with SessionFactory() as session:
            await session.execute(text("SELECT 1"))
            checks["postgresql"] = True
    except Exception:
        pass
    settings = get_settings()
    try:
        from redis.asyncio import from_url

        redis = from_url(settings.redis_url)
        await redis.ping()
        await redis.aclose()
        checks["redis"] = True
    except Exception:
        pass
    try:
        if settings.object_storage_backend.lower() == "minio":
            import boto3  # type: ignore[import-untyped]

            scheme = "https" if settings.minio_secure else "http"
            client = boto3.client(
                "s3",
                endpoint_url=f"{scheme}://{settings.minio_endpoint}",
                aws_access_key_id=settings.minio_access_key.get_secret_value(),
                aws_secret_access_key=settings.minio_secret_key.get_secret_value(),
            )
            await asyncio.to_thread(client.head_bucket, Bucket=settings.minio_bucket)
            checks["object_storage"] = True
        else:
            settings.local_storage_path.mkdir(parents=True, exist_ok=True)
            checks["object_storage"] = settings.local_storage_path.is_dir()
    except Exception:
        pass
    status = 200 if all(checks.values()) else 503
    return JSONResponse(
        status_code=status,
        content={"status": "ready" if status == 200 else "not_ready", "checks": checks},
    )
