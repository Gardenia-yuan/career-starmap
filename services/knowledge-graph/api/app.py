"""
知识图谱Web服务 - app.py
基于FastAPI框架搭建，将查询服务暴露为HTTP接口

功能：
1. RESTful API接口（30+端点）
2. 参数自动校验
3. 统一响应格式
4. 全局异常处理
5. Swagger-UI自动文档
6. CORS跨域支持
7. 请求日志记录
8. 健康检查
9. 接口限流
10. 服务统计

调用链路：
客户端HTTP请求 → app.py → query_service.py → cypher_templates.py → neo4j_connector.py → Neo4j

启动方式：
    uvicorn app:app --host 0.0.0.0 --port 8000 --reload

访问文档：
    http://localhost:8000/docs
    http://localhost:8000/redoc

Author: 知识图谱团队
Version: 1.0.0
"""

from __future__ import annotations

import logging
import os
import secrets
import time
from collections import defaultdict, deque
from math import ceil
from threading import RLock
from typing import Annotated, Dict, List, Optional, Any, Union
from datetime import datetime
from contextlib import asynccontextmanager

# FastAPI核心
from fastapi import FastAPI, Query, Path, Body, HTTPException, Request, Depends, Header
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.openapi.docs import get_swagger_ui_html
from fastapi.openapi.utils import get_openapi
from starlette.exceptions import HTTPException as StarletteHTTPException

# Pydantic数据模型（同时支持 requirements 允许的 v1/v2）
from pydantic import BaseModel, Field, constr

PYDANTIC_V2 = hasattr(BaseModel, "model_validate")
if PYDANTIC_V2:
    from pydantic import (
        BeforeValidator,
        ConfigDict,
        StringConstraints,
        field_validator,
        model_validator,
    )
    field_validator_compat = field_validator
else:  # pragma: no cover - 由使用 Pydantic v1 的部署执行
    from pydantic import root_validator, validator
    field_validator_compat = validator


def bounded_list_field(*, min_items: int, max_items: int, description: str):
    """创建在 Pydantic v1/v2 中都正确约束列表长度的字段。"""
    if PYDANTIC_V2:
        return Field(
            ...,
            min_length=min_items,
            max_length=max_items,
            description=description,
        )
    return Field(  # pragma: no cover - Pydantic v1
        ...,
        min_items=min_items,
        max_items=max_items,
        description=description,
    )


# FastAPI/Pydantic 会在调用路由之前去掉首尾空白并限制长度。
# 这不仅让精确匹配更符合用户预期，也避免空字符串或过大输入
# 触发昂贵的全图 CONTAINS 查询。
def _strip_text(value):
    return value.strip() if isinstance(value, str) else value


if PYDANTIC_V2:
    SkillName = Annotated[
        str,
        BeforeValidator(_strip_text),
        StringConstraints(min_length=1, max_length=200),
    ]
    JobName = Annotated[
        str,
        BeforeValidator(_strip_text),
        StringConstraints(min_length=1, max_length=300),
    ]
    CityName = Annotated[
        str,
        BeforeValidator(_strip_text),
        StringConstraints(min_length=1, max_length=100),
    ]
    CompanyName = Annotated[
        str,
        BeforeValidator(_strip_text),
        StringConstraints(min_length=1, max_length=300),
    ]
    EducationName = Annotated[
        str,
        BeforeValidator(_strip_text),
        StringConstraints(min_length=1, max_length=50),
    ]
    SearchTerm = Annotated[
        str,
        BeforeValidator(_strip_text),
        StringConstraints(min_length=1, max_length=200),
    ]
else:  # pragma: no cover - Pydantic v1
    SkillName = constr(strip_whitespace=True, min_length=1, max_length=200)
    JobName = constr(strip_whitespace=True, min_length=1, max_length=300)
    CityName = constr(strip_whitespace=True, min_length=1, max_length=100)
    CompanyName = constr(strip_whitespace=True, min_length=1, max_length=300)
    EducationName = constr(strip_whitespace=True, min_length=1, max_length=50)
    SearchTerm = constr(strip_whitespace=True, min_length=1, max_length=200)


SkillPath = Annotated[SkillName, Path(description="技能名称")]
JobPath = Annotated[JobName, Path(description="岗位名称")]
CityPath = Annotated[CityName, Path(description="城市名称")]
CompanyPath = Annotated[CompanyName, Path(description="企业名称")]
EducationPath = Annotated[EducationName, Path(description="学历要求")]
KeywordPath = Annotated[SearchTerm, Path(description="AI关键词")]
SkillQuery = Annotated[SkillName, Query(description="技能名称")]
SearchQuery = Annotated[SearchTerm, Query(description="搜索关键词")]

# 导入查询服务
try:
    from query.query_service import (
        QueryExecutionError,
        QueryService,
        ResultParser,
        create_query_service,
    )
    QUERY_SERVICE_AVAILABLE = True
    QUERY_SERVICE_IMPORT_ERROR = ""
except ImportError as exc:
    QueryService = None
    ResultParser = None
    create_query_service = None

    class QueryExecutionError(RuntimeError):
        """查询服务不可导入时的占位异常。"""

    QUERY_SERVICE_AVAILABLE = False
    QUERY_SERVICE_IMPORT_ERROR = str(exc)
    logging.warning("query_service.py 无法加载: %s", exc)

try:
    from integration_import import GraphExplorer, GraphPayloadImporter

    GRAPH_IMPORT_AVAILABLE = True
except ImportError as exc:
    GraphExplorer = None
    GraphPayloadImporter = None
    GRAPH_IMPORT_AVAILABLE = False
    logging.warning("integration_import.py 无法加载: %s", exc)

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger("knowledge_graph_api")


# ==================== 配置 ====================

class Config:
    """应用配置"""
    # 服务配置
    APP_TITLE = "AI招聘知识图谱API"
    APP_VERSION = "1.0.0"
    APP_DESCRIPTION = """
    ## 2020-2026年人工智能招聘知识图谱查询服务
    
    基于Neo4j图数据库构建的AI岗位能力知识图谱，
    提供岗位技能分析、技能趋势预测、薪资分析、城市分布等多维度查询接口。
    
    ### 主要功能
    - 🔍 **岗位技能查询** - 查询岗位所需技能及等级
    - 📈 **技能趋势分析** - 历年热门技能演变
    - 💰 **薪资分析** - 技能与薪资关联分析
    - 🏙️ **地域分析** - 城市AI岗位分布
    - 🏢 **企业分析** - 企业招聘偏好
    - 🎓 **学历经验分析** - 学历要求与薪资关系
    - 🔗 **技能网络分析** - 技能共现关系
    - ⏰ **时序分析** - 技能需求演变
    
    ### 使用说明
    1. 所有接口返回统一JSON格式
    2. GET请求参数通过URL查询字符串传递
    3. POST请求参数通过JSON Body传递
    """
    
    # Neo4j连接配置
    NEO4J_URI = os.getenv("NEO4J_URI", "bolt://localhost:7687")
    NEO4J_USERNAME = os.getenv("NEO4J_USERNAME", "neo4j")
    NEO4J_PASSWORD = os.getenv("NEO4J_PASSWORD", "")
    NEO4J_DATABASE = os.getenv("NEO4J_DATABASE", "neo4j")
    GRAPH_IMPORT_TOKEN = os.getenv("GRAPH_IMPORT_TOKEN", "").strip()
    
    # 缓存配置
    ENABLE_CACHE = True
    CACHE_TTL = 300  # 5分钟

    # 跨域配置（逗号分隔）
    CORS_ALLOW_ORIGINS = [
        origin.strip()
        for origin in os.getenv("CORS_ALLOW_ORIGINS", "*").split(",")
        if origin.strip()
    ] or ["*"]
    CORS_ALLOW_CREDENTIALS = "*" not in CORS_ALLOW_ORIGINS
    
    # 限流配置
    RATE_LIMIT_ENABLED = True
    RATE_LIMIT_REQUESTS = 100  # 每分钟请求数
    RATE_LIMIT_WINDOW = 60     # 窗口秒数


config = Config()


class IntegrationGraphPayload(BaseModel):
    schema_version: str = Field(pattern=r"^1\.0$") if PYDANTIC_V2 else Field(regex=r"^1\.0$")
    nodes: List[Dict[str, Any]] = bounded_list_field(
        min_items=1,
        max_items=20_000,
        description="受控图谱节点",
    )
    relationships: List[Dict[str, Any]] = bounded_list_field(
        min_items=1,
        max_items=50_000,
        description="受控图谱关系",
    )

    def to_payload(self) -> Dict[str, Any]:
        return self.model_dump(mode="python") if PYDANTIC_V2 else self.dict()


def require_graph_import_token(
    x_graph_import_token: Annotated[Optional[str], Header()] = None,
) -> None:
    expected = config.GRAPH_IMPORT_TOKEN
    if expected and not secrets.compare_digest(x_graph_import_token or "", expected):
        raise HTTPException(status_code=401, detail="图谱导入令牌无效")


# ==================== 全局服务实例 ====================

query_service: Optional[QueryService] = None
_service_lock = RLock()
_last_connection_attempt = 0.0


def _connector_is_connected(service: QueryService) -> bool:
    """安全检查连接状态。"""
    connector = getattr(service, "connector", None)
    if connector is None or not hasattr(connector, "is_connected"):
        return False
    try:
        return bool(connector.is_connected())
    except Exception:
        logger.exception("检查 Neo4j 连接状态失败")
        return False


def get_query_service(require_connection: bool = True) -> QueryService:
    """获取查询服务实例"""
    global query_service, _last_connection_attempt

    if not QUERY_SERVICE_AVAILABLE or create_query_service is None:
        raise HTTPException(status_code=503, detail="查询服务组件不可用")

    with _service_lock:
        if query_service is None:
            try:
                query_service = create_query_service(
                    uri=config.NEO4J_URI,
                    username=config.NEO4J_USERNAME,
                    password=config.NEO4J_PASSWORD,
                    database=config.NEO4J_DATABASE,
                    enable_cache=config.ENABLE_CACHE,
                    cache_ttl=config.CACHE_TTL,
                    raise_on_error=True,
                )
                _last_connection_attempt = time.monotonic()
                if _connector_is_connected(query_service):
                    logger.info("查询服务初始化成功")
                else:
                    logger.warning("查询服务已初始化，但 Neo4j 当前未连接")
            except Exception as e:
                logger.error(f"查询服务初始化失败: {e}")
                query_service = QueryService(raise_on_error=True)

        service = query_service

        # 数据库在 API 启动后恢复时，允许查询请求触发节流重连。
        if require_connection and not _connector_is_connected(service):
            connector = getattr(service, "connector", None)
            now = time.monotonic()
            if (
                connector is not None
                and hasattr(connector, "connect")
                and now - _last_connection_attempt >= 5.0
            ):
                _last_connection_attempt = now
                try:
                    connector.connect()
                except Exception:
                    logger.exception("Neo4j 重连失败")

            if not _connector_is_connected(service):
                raise HTTPException(
                    status_code=503,
                    detail="Neo4j 数据库未连接，请检查服务和凭据",
                )

        return service


# ==================== 应用生命周期 ====================

@asynccontextmanager
async def lifespan(app: FastAPI):
    """应用生命周期管理"""
    # 启动时
    logger.info("=" * 50)
    logger.info(f"启动 {config.APP_TITLE} v{config.APP_VERSION}")
    logger.info("=" * 50)
    
    # 初始化查询服务
    try:
        service = get_query_service(require_connection=False)
        if _connector_is_connected(service):
            logger.info("✅ Neo4j数据库连接成功")
        else:
            logger.warning("⚠️ Neo4j数据库未连接，查询接口将返回 503")
    except HTTPException as exc:
        logger.error("查询服务不可用: %s", exc.detail)
    
    yield
    
    # 关闭时
    logger.info("正在关闭服务...")
    if query_service and query_service.connector:
        query_service.connector.disconnect()
    logger.info("服务已关闭")


# ==================== FastAPI应用实例 ====================

app = FastAPI(
    title=config.APP_TITLE,
    version=config.APP_VERSION,
    description=config.APP_DESCRIPTION,
    docs_url="/docs",
    redoc_url="/redoc",
    openapi_url="/openapi.json",
    lifespan=lifespan,
)

# CORS中间件
app.add_middleware(
    CORSMiddleware,
    allow_origins=config.CORS_ALLOW_ORIGINS,
    allow_credentials=config.CORS_ALLOW_CREDENTIALS,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ==================== 请求日志中间件 ====================

class InMemoryRateLimiter:
    """进程内滑动窗口限流器，适用于单实例或开发部署。"""

    def __init__(self, max_requests: int, window_seconds: int):
        if max_requests < 1 or window_seconds < 1:
            raise ValueError("限流请求数和时间窗口必须大于 0")
        self.max_requests = max_requests
        self.window_seconds = window_seconds
        self._requests = defaultdict(deque)
        self._lock = RLock()
        self._last_cleanup: Optional[float] = None
        # 清理是 O(客户数)，因此按固定间隔摊销，而不是每次请求都扫描。
        self._cleanup_interval = min(float(window_seconds), 60.0)

    def _cleanup_stale_buckets(self, now: float) -> None:
        """删除过期客户键，防止长时运行时字典无界增长。"""
        if (
            self._last_cleanup is not None
            and now - self._last_cleanup < self._cleanup_interval
        ):
            return

        cutoff = now - self.window_seconds
        stale_keys = []
        for client_key, bucket in self._requests.items():
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if not bucket:
                stale_keys.append(client_key)
        for client_key in stale_keys:
            del self._requests[client_key]
        self._last_cleanup = now

    def check(self, key: str, now: Optional[float] = None):
        """返回 (allowed, remaining, retry_after_seconds)。"""
        now = time.monotonic() if now is None else now
        cutoff = now - self.window_seconds
        with self._lock:
            self._cleanup_stale_buckets(now)
            bucket = self._requests[key]
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()

            if len(bucket) >= self.max_requests:
                retry_after = max(
                    1,
                    ceil(self.window_seconds - (now - bucket[0])),
                )
                return False, 0, retry_after

            bucket.append(now)
            return True, self.max_requests - len(bucket), 0


rate_limiter = InMemoryRateLimiter(
    config.RATE_LIMIT_REQUESTS,
    config.RATE_LIMIT_WINDOW,
)

@app.middleware("http")
async def log_requests(request: Request, call_next):
    """记录请求日志"""
    start_time = time.time()
    remaining = None

    if config.RATE_LIMIT_ENABLED and request.url.path != "/health":
        client_key = request.client.host if request.client else "unknown"
        allowed, remaining, retry_after = rate_limiter.check(client_key)
        if not allowed:
            response = JSONResponse(
                status_code=429,
                content=error_response(429, "请求过于频繁，请稍后重试"),
                headers={"Retry-After": str(retry_after)},
            )
        else:
            response = await call_next(request)
    else:
        response = await call_next(request)
    
    # 计算耗时
    process_time = (time.time() - start_time) * 1000
    
    # 记录日志
    logger.info(
        f"{request.method} {request.url.path} "
        f"状态={response.status_code} "
        f"耗时={process_time:.2f}ms"
    )
    
    # 添加响应头
    response.headers["X-Process-Time"] = f"{process_time:.2f}ms"
    if remaining is not None:
        response.headers["X-RateLimit-Limit"] = str(config.RATE_LIMIT_REQUESTS)
        response.headers["X-RateLimit-Remaining"] = str(remaining)
    
    return response


# ==================== 数据模型 ====================

class BaseResponse(BaseModel):
    """统一响应模型"""
    code: int = Field(200, description="状态码")
    message: str = Field("success", description="响应消息")
    data: Any = Field(None, description="响应数据")
    timestamp: str = Field(
        default_factory=lambda: datetime.now().isoformat(),
        description="响应时间"
    )
    
    if PYDANTIC_V2:
        model_config = ConfigDict(json_schema_extra={
            "example": {
                "code": 200,
                "message": "success",
                "data": ["Python", "SQL"],
                "timestamp": "2026-07-15T10:30:00"
            }
        })
    else:  # pragma: no cover - Pydantic v1
        class Config:
            schema_extra = {
                "example": {
                    "code": 200,
                    "message": "success",
                    "data": ["Python", "SQL"],
                    "timestamp": "2026-07-15T10:30:00"
                }
            }


class ErrorResponse(BaseModel):
    """错误响应模型"""
    code: int = Field(..., description="错误状态码")
    message: str = Field(..., description="错误消息")
    detail: Optional[str] = Field(None, description="错误详情")
    timestamp: str = Field(
        default_factory=lambda: datetime.now().isoformat(),
        description="响应时间"
    )


class PaginationParams(BaseModel):
    """分页参数"""
    page: int = Field(1, ge=1, description="页码")
    page_size: int = Field(20, ge=1, le=200, description="每页数量")


class SkillRequest(BaseModel):
    """技能查询请求"""
    skill_name: SkillName = Field(..., description="技能名称")
    
    @field_validator_compat("skill_name")
    def validate_skill_name(cls, v):
        if not v or not v.strip():
            raise ValueError("技能名称不能为空")
        return v.strip()


class JobRequest(BaseModel):
    """岗位查询请求"""
    job_name: JobName = Field(..., description="岗位名称")
    
    @field_validator_compat("job_name")
    def validate_job_name(cls, v):
        if not v or not v.strip():
            raise ValueError("岗位名称不能为空")
        return v.strip()


class YearRequest(BaseModel):
    """年份查询请求"""
    year: int = Field(..., ge=2020, le=2030, description="发布年份")


class CityRequest(BaseModel):
    """城市查询请求"""
    city: CityName = Field(..., description="城市名称")


class CompanyRequest(BaseModel):
    """企业查询请求"""
    company_name: CompanyName = Field(..., description="企业名称")


class EducationRequest(BaseModel):
    """学历查询请求"""
    education: EducationName = Field(..., description="学历要求")


class SalaryRequest(BaseModel):
    """薪资查询请求"""
    min_salary: int = Field(..., ge=0, description="最低薪资阈值")


class SearchRequest(BaseModel):
    """搜索请求"""
    keyword: SearchTerm = Field(..., description="搜索关键词")
    limit: int = Field(50, ge=1, le=200, description="返回数量")


class BatchSkillRequest(BaseModel):
    """批量技能查询请求"""
    skill_names: List[SkillName] = bounded_list_field(
        min_items=1, max_items=50, description="技能名称列表"
    )
    limit: int = Field(100, ge=1, le=500, description="每个技能返回数量")

    @field_validator_compat("skill_names")
    def validate_skill_names(cls, values):
        cleaned = list(dict.fromkeys(
            value.strip() for value in values
            if isinstance(value, str) and value.strip()
        ))
        if not cleaned:
            raise ValueError("技能名称列表不能为空")
        if len(cleaned) > 50:
            raise ValueError("技能名称最多 50 个")
        return cleaned


class BatchJobRequest(BaseModel):
    """批量岗位查询请求"""
    job_names: List[JobName] = bounded_list_field(
        min_items=1, max_items=50, description="岗位名称列表"
    )

    @field_validator_compat("job_names")
    def validate_job_names(cls, values):
        cleaned = list(dict.fromkeys(
            value.strip() for value in values
            if isinstance(value, str) and value.strip()
        ))
        if not cleaned:
            raise ValueError("岗位名称列表不能为空")
        if len(cleaned) > 50:
            raise ValueError("岗位名称最多 50 个")
        return cleaned


class TrendRequest(BaseModel):
    """趋势查询请求"""
    start_year: int = Field(2020, ge=2020, le=2030, description="起始年份")
    end_year: int = Field(2026, ge=2020, le=2030, description="结束年份")
    limit: int = Field(20, ge=1, le=100, description="返回数量")
    
    if PYDANTIC_V2:
        @model_validator(mode="after")
        def validate_years(self):
            if self.start_year > self.end_year:
                raise ValueError("起始年份不能大于结束年份")
            return self
    else:  # pragma: no cover - Pydantic v1
        @root_validator(skip_on_failure=True)
        def validate_years(cls, values):
            if values.get("start_year") > values.get("end_year"):
                raise ValueError("起始年份不能大于结束年份")
            return values


class SkillCombinationRequest(BaseModel):
    """技能组合查询请求"""
    skills: List[SkillName] = bounded_list_field(
        min_items=1, max_items=20, description="技能列表"
    )
    match_all: bool = Field(True, description="是否必须全部匹配")

    @field_validator_compat("skills")
    def validate_skills(cls, values):
        cleaned = list(dict.fromkeys(
            value.strip() for value in values
            if isinstance(value, str) and value.strip()
        ))
        if not cleaned:
            raise ValueError("技能列表不能为空")
        if len(cleaned) > 20:
            raise ValueError("技能最多 20 个")
        return cleaned


# ==================== 辅助函数 ====================

def success_response(data: Any = None, message: str = "success") -> Dict[str, Any]:
    """构建成功响应"""
    return {
        "code": 200,
        "message": message,
        "data": data,
        "timestamp": datetime.now().isoformat(),
    }


def error_response(code: int, message: str, detail: Optional[str] = None) -> Dict[str, Any]:
    """构建错误响应"""
    return {
        "code": code,
        "message": message,
        "detail": detail,
        "timestamp": datetime.now().isoformat(),
    }


def handle_result(result, error_msg: str = "查询失败"):
    """处理查询结果"""
    if result is None:
        raise HTTPException(status_code=404, detail=error_msg)
    return result


# ==================== 全局异常处理器 ====================

@app.exception_handler(StarletteHTTPException)
async def http_exception_handler(request: Request, exc: StarletteHTTPException):
    """HTTP异常处理（包括框架产生的 404/405）。"""
    logger.warning(f"HTTP异常: {exc.status_code} - {exc.detail}")
    return JSONResponse(
        status_code=exc.status_code,
        content=error_response(exc.status_code, str(exc.detail)),
        headers=exc.headers,
    )


@app.exception_handler(ValueError)
async def value_error_handler(request: Request, exc: ValueError):
    """参数验证异常处理"""
    logger.warning(f"参数错误: {exc}")
    return JSONResponse(
        status_code=400,
        content=error_response(400, "参数错误", str(exc)),
    )


@app.exception_handler(RequestValidationError)
async def request_validation_error_handler(request: Request, exc: RequestValidationError):
    """将 FastAPI/Pydantic 校验错误纳入统一响应格式。"""
    details = []
    for error in exc.errors():
        location = ".".join(str(part) for part in error.get("loc", ()))
        details.append(f"{location}: {error.get('msg', '参数无效')}")
    detail = "; ".join(details)
    logger.warning("请求校验失败: %s", detail)
    return JSONResponse(
        status_code=422,
        content=error_response(422, "请求参数校验失败", detail),
    )


@app.exception_handler(QueryExecutionError)
async def query_execution_error_handler(request: Request, exc: QueryExecutionError):
    """数据库查询失败不应伪装成空的 200 响应。"""
    logger.error("数据库查询失败 [%s]: %s", exc.query_name, exc)
    return JSONResponse(
        status_code=500,
        content=error_response(500, "数据库查询失败"),
    )


@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    """全局异常处理"""
    logger.error(f"未捕获异常: {exc}", exc_info=True)
    return JSONResponse(
        status_code=500,
        content=error_response(500, "服务器内部错误"),
    )


# ==================== 根路径与健康检查 ====================

@app.get("/", tags=["系统"], summary="根路径")
def root():
    """API根路径"""
    return success_response(
        data={
            "name": config.APP_TITLE,
            "version": config.APP_VERSION,
            "docs": "/docs",
            "dashboard": "/dashboard",
            "status": "running",
        },
        message="AI招聘知识图谱API服务运行中"
    )


@app.get("/dashboard", response_class=HTMLResponse, include_in_schema=False)
def dashboard():
    """Human-friendly API explorer requiring no separate frontend build."""
    return HTMLResponse("""<!doctype html>
<html lang="zh-CN">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <meta name="theme-color" content="#07120f">
  <meta name="description" content="探索 2020—2026 年 AI 招聘岗位、技能、薪资与地域趋势。">
  <title>AI 招聘知识图谱 · 洞察工作台</title>
  <style>
    :root {
      color-scheme: dark;
      --bg: #07120f;
      --bg-soft: #0b1814;
      --surface: rgba(17, 34, 28, .86);
      --surface-solid: #11221c;
      --surface-raised: #172d25;
      --line: rgba(190, 224, 207, .14);
      --line-strong: rgba(190, 224, 207, .24);
      --text: #f2f7f3;
      --muted: #9db1a6;
      --muted-strong: #c6d3cc;
      --accent: #baf36a;
      --accent-strong: #8fd53b;
      --accent-ink: #132107;
      --cyan: #75e6d2;
      --danger: #ff8e86;
      --danger-bg: rgba(129, 39, 37, .22);
      --warning: #f1c86a;
      --shadow: 0 26px 80px rgba(0, 0, 0, .28);
      --radius-lg: 28px;
      --radius-md: 18px;
      --radius-sm: 12px;
      --shell: 1180px;
    }

    * { box-sizing: border-box; }

    html { scroll-behavior: smooth; }

    body {
      min-width: 320px;
      margin: 0;
      color: var(--text);
      background:
        radial-gradient(circle at 78% -12%, rgba(83, 177, 139, .18), transparent 31rem),
        radial-gradient(circle at -8% 28%, rgba(186, 243, 106, .08), transparent 28rem),
        var(--bg);
      font: 400 16px/1.6 Inter, ui-sans-serif, system-ui, -apple-system,
        BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif;
      -webkit-font-smoothing: antialiased;
    }

    button, input, select { font: inherit; }
    button, a { -webkit-tap-highlight-color: transparent; }
    button { color: inherit; }
    a { color: inherit; }

    :focus-visible {
      outline: 3px solid rgba(186, 243, 106, .72);
      outline-offset: 3px;
    }

    .skip-link {
      position: fixed;
      z-index: 100;
      top: 10px;
      left: 10px;
      padding: 10px 14px;
      border-radius: 10px;
      color: var(--accent-ink);
      background: var(--accent);
      font-weight: 750;
      transform: translateY(-160%);
      transition: transform .2s ease;
    }

    .skip-link:focus { transform: translateY(0); }

    .shell {
      width: min(calc(100% - 40px), var(--shell));
      margin-inline: auto;
    }

    .site-header {
      position: sticky;
      z-index: 20;
      top: 0;
      border-bottom: 1px solid transparent;
      background: rgba(7, 18, 15, .76);
      backdrop-filter: blur(18px);
    }

    .nav {
      min-height: 74px;
      display: flex;
      align-items: center;
      gap: 26px;
    }

    .brand {
      display: inline-flex;
      align-items: center;
      gap: 11px;
      min-width: max-content;
      text-decoration: none;
      font-size: .95rem;
      font-weight: 760;
      letter-spacing: -.01em;
    }

    .brand-mark {
      width: 34px;
      height: 34px;
      display: grid;
      place-items: center;
      border: 1px solid rgba(186, 243, 106, .35);
      border-radius: 11px;
      color: var(--accent);
      background: rgba(186, 243, 106, .08);
      font-size: .72rem;
      letter-spacing: .06em;
      box-shadow: inset 0 0 18px rgba(186, 243, 106, .05);
    }

    .nav-links {
      display: flex;
      align-items: center;
      gap: 4px;
      margin-left: auto;
    }

    .nav-link {
      padding: 8px 11px;
      border-radius: 9px;
      color: var(--muted-strong);
      text-decoration: none;
      font-size: .88rem;
      font-weight: 620;
    }

    .nav-link:hover { color: var(--text); background: rgba(255, 255, 255, .045); }

    .health {
      min-height: 38px;
      display: inline-flex;
      align-items: center;
      gap: 8px;
      margin-left: 8px;
      padding: 7px 12px;
      border: 1px solid var(--line);
      border-radius: 999px;
      color: var(--muted-strong);
      background: rgba(255, 255, 255, .025);
      cursor: pointer;
      font-size: .78rem;
      font-weight: 690;
      white-space: nowrap;
      transition: border-color .2s ease, background .2s ease;
    }

    .health:hover { border-color: var(--line-strong); background: rgba(255, 255, 255, .05); }

    .health-dot {
      width: 7px;
      height: 7px;
      flex: 0 0 auto;
      border-radius: 50%;
      background: var(--muted);
      box-shadow: 0 0 0 4px rgba(157, 177, 166, .1);
    }

    .health[data-state="checking"] .health-dot { animation: pulse 1.2s infinite; }
    .health[data-state="online"] .health-dot { background: var(--accent); box-shadow: 0 0 0 4px rgba(186, 243, 106, .11); }
    .health[data-state="degraded"] .health-dot { background: var(--warning); box-shadow: 0 0 0 4px rgba(241, 200, 106, .11); }
    .health[data-state="offline"] .health-dot { background: var(--danger); box-shadow: 0 0 0 4px rgba(255, 142, 134, .11); }

    main { overflow-x: clip; }

    .hero {
      min-height: 590px;
      display: grid;
      grid-template-columns: minmax(0, 1.08fr) minmax(330px, .72fr);
      align-items: center;
      gap: clamp(42px, 8vw, 100px);
      padding-block: clamp(74px, 11vw, 132px) 92px;
    }

    .eyebrow {
      display: inline-flex;
      align-items: center;
      gap: 9px;
      margin: 0 0 20px;
      color: var(--accent);
      font-size: .78rem;
      font-weight: 780;
      letter-spacing: .16em;
      text-transform: uppercase;
    }

    .eyebrow::before {
      content: "";
      width: 24px;
      height: 1px;
      background: currentColor;
    }

    h1, h2, h3, p { margin-top: 0; }

    h1 {
      max-width: 780px;
      margin-bottom: 24px;
      font-size: clamp(3rem, 7vw, 6.2rem);
      font-weight: 720;
      letter-spacing: -.065em;
      line-height: .98;
    }

    .hero-highlight { color: var(--accent); }

    .hero-copy {
      max-width: 680px;
      margin-bottom: 30px;
      color: var(--muted-strong);
      font-size: clamp(1rem, 1.7vw, 1.15rem);
      line-height: 1.8;
    }

    .actions { display: flex; flex-wrap: wrap; gap: 12px; }

    .button {
      min-height: 46px;
      display: inline-flex;
      align-items: center;
      justify-content: center;
      gap: 9px;
      padding: 10px 17px;
      border: 1px solid transparent;
      border-radius: 12px;
      text-decoration: none;
      font-size: .9rem;
      font-weight: 760;
      cursor: pointer;
      transition: transform .18s ease, background .18s ease, border-color .18s ease;
    }

    .button:hover { transform: translateY(-1px); }
    .button-primary { color: var(--accent-ink); background: var(--accent); box-shadow: 0 12px 30px rgba(143, 213, 59, .13); }
    .button-primary:hover { background: #c9ff7e; }
    .button-secondary { border-color: var(--line); color: var(--text); background: rgba(255, 255, 255, .035); }
    .button-secondary:hover { border-color: var(--line-strong); background: rgba(255, 255, 255, .065); }
    .button svg { width: 17px; height: 17px; }

    .coverage-card {
      position: relative;
      min-height: 390px;
      overflow: hidden;
      padding: 26px;
      border: 1px solid var(--line);
      border-radius: var(--radius-lg);
      background:
        linear-gradient(145deg, rgba(117, 230, 210, .07), transparent 45%),
        var(--surface);
      box-shadow: var(--shadow);
      isolation: isolate;
    }

    .coverage-card::after {
      content: "";
      position: absolute;
      z-index: -1;
      right: -90px;
      bottom: -120px;
      width: 300px;
      height: 300px;
      border: 1px solid rgba(186, 243, 106, .08);
      border-radius: 50%;
      box-shadow: 0 0 0 45px rgba(186, 243, 106, .025), 0 0 0 90px rgba(186, 243, 106, .018);
    }

    .coverage-top {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 14px;
      margin-bottom: 42px;
      color: var(--muted);
      font-size: .76rem;
      font-weight: 700;
      letter-spacing: .09em;
      text-transform: uppercase;
    }

    .live-label { display: inline-flex; align-items: center; gap: 7px; color: var(--cyan); }
    .live-label::before { content: ""; width: 6px; height: 6px; border-radius: 50%; background: currentColor; }

    .coverage-years {
      margin-bottom: 40px;
      color: var(--text);
      font-size: clamp(2.6rem, 5vw, 4.6rem);
      font-weight: 680;
      letter-spacing: -.065em;
      line-height: 1;
    }

    .coverage-years span {
      display: block;
      margin-top: 11px;
      color: var(--muted);
      font-size: .78rem;
      font-weight: 650;
      letter-spacing: .02em;
    }

    .relation-map { display: grid; gap: 10px; }

    .relation-row {
      display: grid;
      grid-template-columns: 1fr 28px 1fr;
      align-items: center;
      gap: 7px;
    }

    .relation-node {
      padding: 11px 12px;
      border: 1px solid var(--line);
      border-radius: 11px;
      background: rgba(4, 12, 9, .34);
      font-size: .83rem;
      font-weight: 660;
      text-align: center;
    }

    .relation-line { height: 1px; background: linear-gradient(90deg, var(--line), var(--accent), var(--line)); }

    .trust-strip {
      display: grid;
      grid-template-columns: repeat(3, 1fr);
      gap: 1px;
      margin-top: 18px;
      overflow: hidden;
      border: 1px solid var(--line);
      border-radius: 15px;
      background: var(--line);
    }

    .trust-item { padding: 14px 16px; background: rgba(7, 18, 15, .88); }
    .trust-value { display: block; color: var(--text); font-size: .95rem; font-weight: 750; }
    .trust-label { display: block; margin-top: 2px; color: var(--muted); font-size: .73rem; }

    .workspace-section {
      position: relative;
      scroll-margin-top: 82px;
      padding-block: 82px 104px;
    }

    .workspace-section::before {
      content: "";
      position: absolute;
      z-index: -1;
      inset: 0 50% 0 -50vw;
      width: 150vw;
      border-block: 1px solid rgba(190, 224, 207, .08);
      background: rgba(8, 21, 17, .72);
    }

    .section-heading {
      max-width: 680px;
      margin-bottom: 32px;
    }

    .section-heading h2 {
      margin-bottom: 12px;
      font-size: clamp(2rem, 4vw, 3.45rem);
      font-weight: 690;
      letter-spacing: -.05em;
      line-height: 1.08;
    }

    .section-heading p:last-child { margin-bottom: 0; color: var(--muted); }

    .workspace {
      display: grid;
      grid-template-columns: minmax(0, .82fr) minmax(380px, 1.18fr);
      gap: 18px;
      align-items: start;
    }

    .panel {
      border: 1px solid var(--line);
      border-radius: var(--radius-lg);
      background: var(--surface);
      box-shadow: 0 18px 55px rgba(0, 0, 0, .16);
    }

    .query-panel { overflow: hidden; }

    .panel-head {
      display: flex;
      align-items: flex-start;
      justify-content: space-between;
      gap: 16px;
      padding: 23px 24px 18px;
      border-bottom: 1px solid var(--line);
    }

    .panel-kicker {
      display: block;
      margin-bottom: 3px;
      color: var(--muted);
      font-size: .71rem;
      font-weight: 740;
      letter-spacing: .1em;
      text-transform: uppercase;
    }

    .panel-title { margin: 0; font-size: 1.02rem; font-weight: 730; letter-spacing: -.01em; }

    .query-tabs {
      display: grid;
      grid-template-columns: repeat(5, 1fr);
      gap: 7px;
      padding: 14px 14px 0;
    }

    .query-tab {
      min-width: 0;
      min-height: 66px;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      gap: 3px;
      padding: 7px 4px;
      border: 1px solid transparent;
      border-radius: 12px;
      color: var(--muted);
      background: transparent;
      cursor: pointer;
      font-size: .7rem;
      font-weight: 690;
      transition: color .18s ease, border-color .18s ease, background .18s ease;
    }

    .query-tab:hover { color: var(--text); background: rgba(255, 255, 255, .035); }
    .query-tab[aria-selected="true"] { border-color: rgba(186, 243, 106, .18); color: var(--accent); background: rgba(186, 243, 106, .075); }

    .tab-mark {
      display: grid;
      width: 25px;
      height: 25px;
      place-items: center;
      border-radius: 8px;
      color: currentColor;
      background: rgba(255, 255, 255, .045);
      font-size: .75rem;
      font-weight: 800;
    }

    .query-tab[aria-selected="true"] .tab-mark { background: rgba(186, 243, 106, .11); }

    .query-form { padding: 28px 24px 24px; }
    .query-form[hidden] { display: none; }

    .query-form h3 {
      margin-bottom: 7px;
      font-size: 1.35rem;
      font-weight: 680;
      letter-spacing: -.025em;
    }

    .form-intro { min-height: 52px; margin-bottom: 24px; color: var(--muted); font-size: .88rem; }

    .field-label {
      display: inline-block;
      margin-bottom: 8px;
      color: var(--muted-strong);
      font-size: .8rem;
      font-weight: 720;
    }

    .field-row { display: flex; gap: 9px; }

    .field {
      width: 100%;
      min-width: 0;
      min-height: 48px;
      padding: 11px 13px;
      border: 1px solid var(--line-strong);
      border-radius: var(--radius-sm);
      color: var(--text);
      background: rgba(3, 12, 8, .48);
      box-shadow: inset 0 1px 0 rgba(255, 255, 255, .02);
      transition: border-color .18s ease, box-shadow .18s ease;
    }

    .field:hover { border-color: rgba(190, 224, 207, .34); }
    .field:focus { border-color: rgba(186, 243, 106, .62); outline: none; box-shadow: 0 0 0 3px rgba(186, 243, 106, .09); }
    .field::placeholder { color: #71867b; }
    select.field { appearance: none; cursor: pointer; }

    .submit-button { min-width: 94px; }
    .submit-button:disabled { opacity: .62; cursor: wait; transform: none; }

    .suggestions {
      display: flex;
      flex-wrap: wrap;
      gap: 7px;
      margin-top: 12px;
    }

    .suggestion {
      padding: 5px 9px;
      border: 1px solid var(--line);
      border-radius: 999px;
      color: var(--muted);
      background: transparent;
      cursor: pointer;
      font-size: .71rem;
    }

    .suggestion:hover { border-color: var(--line-strong); color: var(--text); background: rgba(255, 255, 255, .035); }

    .endpoint {
      display: flex;
      align-items: center;
      gap: 8px;
      margin-top: 24px;
      padding-top: 17px;
      border-top: 1px solid var(--line);
      color: var(--muted);
      font-size: .71rem;
    }

    .method {
      padding: 2px 6px;
      border-radius: 5px;
      color: var(--cyan);
      background: rgba(117, 230, 210, .09);
      font-size: .64rem;
      font-weight: 800;
      letter-spacing: .05em;
    }

    .endpoint code { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; }

    .result-panel {
      position: sticky;
      top: 92px;
      min-height: 518px;
      overflow: hidden;
    }

    .result-actions { display: flex; gap: 6px; }

    .icon-button {
      min-height: 34px;
      padding: 6px 9px;
      border: 1px solid var(--line);
      border-radius: 9px;
      color: var(--muted-strong);
      background: transparent;
      cursor: pointer;
      font-size: .73rem;
      font-weight: 680;
    }

    .icon-button:hover:not(:disabled) { border-color: var(--line-strong); color: var(--text); background: rgba(255, 255, 255, .035); }
    .icon-button:disabled { opacity: .38; cursor: not-allowed; }

    .result-meta {
      min-height: 44px;
      display: flex;
      align-items: center;
      gap: 8px;
      padding: 8px 24px;
      border-bottom: 1px solid var(--line);
      color: var(--muted);
      background: rgba(2, 10, 7, .18);
      font-size: .72rem;
    }

    .result-state {
      display: inline-flex;
      align-items: center;
      gap: 6px;
      margin-left: auto;
      white-space: nowrap;
    }

    .result-state::before { content: ""; width: 6px; height: 6px; border-radius: 50%; background: currentColor; }
    .result-state[data-state="success"] { color: var(--accent); }
    .result-state[data-state="empty"] { color: var(--warning); }
    .result-state[data-state="error"] { color: var(--danger); }

    .result-body {
      min-height: 428px;
      max-height: min(64vh, 670px);
      overflow: auto;
      padding: 24px;
      scrollbar-color: var(--line-strong) transparent;
    }

    .empty-state, .error-state {
      min-height: 355px;
      display: grid;
      place-items: center;
      text-align: center;
    }

    .state-inner { max-width: 330px; }

    .state-icon {
      width: 52px;
      height: 52px;
      display: grid;
      place-items: center;
      margin: 0 auto 17px;
      border: 1px solid var(--line);
      border-radius: 17px;
      color: var(--accent);
      background: rgba(186, 243, 106, .06);
      font-size: 1.25rem;
      font-weight: 780;
    }

    .state-title { margin-bottom: 7px; font-size: 1rem; font-weight: 720; }
    .state-copy { margin: 0; color: var(--muted); font-size: .82rem; line-height: 1.7; }
    .error-state .state-icon { border-color: rgba(255, 142, 134, .2); color: var(--danger); background: var(--danger-bg); }
    .error-state .button { margin-top: 17px; }

    .loading-state { padding-top: 4px; }

    .skeleton {
      height: 13px;
      margin-bottom: 13px;
      border-radius: 7px;
      background: linear-gradient(90deg, rgba(255, 255, 255, .04), rgba(255, 255, 255, .09), rgba(255, 255, 255, .04));
      background-size: 220% 100%;
      animation: shimmer 1.4s infinite linear;
    }

    .skeleton:nth-child(2) { width: 76%; }
    .skeleton:nth-child(3) { width: 91%; }
    .skeleton-card { height: 104px; margin-top: 26px; border: 1px solid var(--line); border-radius: 14px; }

    .result-view[hidden], .loading-state[hidden], .error-state[hidden], .empty-state[hidden] { display: none; }

    .notice-empty {
      margin-bottom: 18px;
      padding: 11px 13px;
      border: 1px solid rgba(241, 200, 106, .17);
      border-radius: 11px;
      color: #e7cf95;
      background: rgba(241, 200, 106, .06);
      font-size: .78rem;
    }

    .facts {
      display: grid;
      grid-template-columns: repeat(2, minmax(0, 1fr));
      gap: 9px;
      margin: 0 0 20px;
    }

    .fact {
      min-width: 0;
      padding: 12px 13px;
      border: 1px solid var(--line);
      border-radius: 12px;
      background: rgba(4, 13, 9, .3);
    }

    .fact dt { margin-bottom: 3px; color: var(--muted); font-size: .68rem; font-weight: 680; }
    .fact dd { overflow-wrap: anywhere; margin: 0; color: var(--text); font-size: .9rem; font-weight: 660; }

    .result-group + .result-group { margin-top: 22px; }
    .result-group-title { margin: 0 0 10px; color: var(--muted-strong); font-size: .78rem; font-weight: 720; }

    .tag-list { display: flex; flex-wrap: wrap; gap: 8px; }

    .data-tag {
      padding: 6px 10px;
      border: 1px solid rgba(117, 230, 210, .14);
      border-radius: 9px;
      color: #bdece3;
      background: rgba(117, 230, 210, .055);
      font-size: .78rem;
    }

    .table-wrap {
      overflow: auto;
      border: 1px solid var(--line);
      border-radius: 13px;
    }

    table { width: 100%; border-collapse: collapse; font-size: .76rem; }
    th, td { min-width: 100px; padding: 10px 11px; border-bottom: 1px solid var(--line); text-align: left; vertical-align: top; }
    th { position: sticky; z-index: 1; top: 0; color: var(--muted); background: var(--surface-solid); font-size: .66rem; font-weight: 730; white-space: nowrap; }
    td { max-width: 230px; color: var(--muted-strong); overflow-wrap: anywhere; }
    tr:last-child td { border-bottom: 0; }
    tbody tr:hover { background: rgba(255, 255, 255, .02); }

    .inline-empty {
      padding: 15px;
      border: 1px dashed var(--line-strong);
      border-radius: 12px;
      color: var(--muted);
      font-size: .78rem;
      text-align: center;
    }

    .raw-details { margin-top: 22px; border-top: 1px solid var(--line); padding-top: 15px; }
    .raw-details summary { color: var(--muted); cursor: pointer; font-size: .75rem; font-weight: 680; }
    .raw-json {
      max-height: 330px;
      overflow: auto;
      margin: 13px 0 0;
      padding: 14px;
      border: 1px solid var(--line);
      border-radius: 11px;
      color: #beeadd;
      background: rgba(1, 8, 5, .6);
      font: 12px/1.65 ui-monospace, SFMono-Regular, Menlo, Consolas, monospace;
      white-space: pre-wrap;
      overflow-wrap: anywhere;
    }

    .deep-dive {
      display: grid;
      grid-template-columns: minmax(0, 1fr) auto;
      align-items: center;
      gap: 32px;
      padding-block: 72px 76px;
    }

    .deep-dive h2 { margin-bottom: 8px; font-size: clamp(1.65rem, 3vw, 2.45rem); letter-spacing: -.04em; }
    .deep-dive p { max-width: 650px; margin-bottom: 0; color: var(--muted); }

    footer { border-top: 1px solid var(--line); }

    .footer-inner {
      min-height: 82px;
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 18px;
      color: var(--muted);
      font-size: .76rem;
    }

    .footer-links { display: flex; gap: 18px; }
    .footer-links a { text-decoration: none; }
    .footer-links a:hover { color: var(--text); }

    .sr-only {
      position: absolute;
      width: 1px;
      height: 1px;
      padding: 0;
      margin: -1px;
      overflow: hidden;
      clip: rect(0, 0, 0, 0);
      white-space: nowrap;
      border: 0;
    }

    @keyframes pulse { 50% { opacity: .35; transform: scale(.82); } }
    @keyframes shimmer { to { background-position: -220% 0; } }

    @media (max-width: 940px) {
      .hero { min-height: auto; grid-template-columns: 1fr; gap: 50px; padding-top: 84px; }
      .coverage-card { min-height: 340px; }
      .workspace { grid-template-columns: 1fr; }
      .result-panel { position: static; min-height: 480px; }
      .result-body { max-height: none; }
    }

    @media (max-width: 680px) {
      .shell { width: min(calc(100% - 28px), var(--shell)); }
      .site-header { position: relative; }
      .nav { min-height: 66px; gap: 12px; }
      .brand-name { display: none; }
      .nav-links { gap: 0; }
      .nav-link { padding-inline: 8px; font-size: .78rem; }
      .health { max-width: 38px; justify-content: center; margin-left: 2px; padding-inline: 10px; }
      .health-text { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0, 0, 0, 0); }
      .hero { padding-block: 70px 70px; }
      h1 { font-size: clamp(2.7rem, 15vw, 4.4rem); }
      .coverage-card { min-height: auto; padding: 21px; }
      .coverage-top { margin-bottom: 32px; }
      .coverage-years { margin-bottom: 30px; }
      .trust-item { padding: 11px 10px; }
      .trust-value { font-size: .78rem; }
      .trust-label { font-size: .64rem; }
      .workspace-section { padding-block: 68px 78px; }
      .query-tabs { display: flex; overflow-x: auto; padding-bottom: 2px; scrollbar-width: none; }
      .query-tabs::-webkit-scrollbar { display: none; }
      .query-tab { min-width: 70px; }
      .query-form { padding: 25px 18px 20px; }
      .form-intro { min-height: auto; }
      .field-row { flex-direction: column; }
      .submit-button { width: 100%; }
      .panel-head, .result-meta { padding-inline: 18px; }
      .result-body { padding: 18px; }
      .facts { grid-template-columns: 1fr; }
      .deep-dive { grid-template-columns: 1fr; }
      .deep-dive .actions { width: 100%; }
      .deep-dive .button { flex: 1; }
      .footer-inner { align-items: flex-start; flex-direction: column; padding-block: 22px; }
    }

    @media (prefers-reduced-motion: reduce) {
      html { scroll-behavior: auto; }
      *, *::before, *::after { animation-duration: .01ms !important; animation-iteration-count: 1 !important; transition-duration: .01ms !important; }
    }
  </style>
</head>
<body>
  <a class="skip-link" href="#explorer">跳到快速查询</a>

  <header class="site-header">
    <div class="shell nav">
      <a class="brand" href="/dashboard" aria-label="AI 招聘知识图谱首页">
        <span class="brand-mark" aria-hidden="true">KG</span>
        <span class="brand-name">AI 招聘知识图谱</span>
      </a>
      <nav class="nav-links" aria-label="主要导航">
        <a class="nav-link" href="#explorer">快速查询</a>
        <a class="nav-link" href="/docs">API 文档</a>
      </nav>
      <button class="health" id="health-button" type="button" data-state="checking" aria-live="polite" aria-label="正在检查服务状态，点击重新检查" title="点击重新检查">
        <span class="health-dot" aria-hidden="true"></span>
        <span class="health-text" id="health-text">检查服务中</span>
      </button>
    </div>
  </header>

  <main>
    <section class="shell hero" aria-labelledby="page-title">
      <div>
        <p class="eyebrow">Talent intelligence graph</p>
        <h1 id="page-title">读懂 AI 人才市场的<span class="hero-highlight">连接</span></h1>
        <p class="hero-copy">从岗位与技能的关联出发，快速查看需求趋势、薪资画像与城市分布。无需编写 Cypher，输入一个关键词就能开始探索。</p>
        <div class="actions">
          <a class="button button-primary" href="#explorer">
            开始查询
            <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><path d="m5 12 14 0m-5-5 5 5-5 5"/></svg>
          </a>
          <a class="button button-secondary" href="/docs">浏览全部接口</a>
        </div>
      </div>

      <aside aria-label="图谱数据覆盖范围">
        <div class="coverage-card">
          <div class="coverage-top">
            <span>数据覆盖</span>
            <span class="live-label">Knowledge graph</span>
          </div>
          <div class="coverage-years">2020—2026<span>跨年度 AI 招聘市场数据</span></div>
          <div class="relation-map" aria-label="图谱关系示例">
            <div class="relation-row"><span class="relation-node">岗位</span><span class="relation-line"></span><span class="relation-node">技能</span></div>
            <div class="relation-row"><span class="relation-node">企业</span><span class="relation-line"></span><span class="relation-node">城市</span></div>
            <div class="relation-row"><span class="relation-node">薪资</span><span class="relation-line"></span><span class="relation-node">趋势</span></div>
          </div>
        </div>
        <div class="trust-strip" aria-label="平台能力概览">
          <div class="trust-item"><span class="trust-value">7 年</span><span class="trust-label">时间跨度</span></div>
          <div class="trust-item"><span class="trust-value">30+</span><span class="trust-label">分析接口</span></div>
          <div class="trust-item"><span class="trust-value">实时</span><span class="trust-label">图谱查询</span></div>
        </div>
      </aside>
    </section>

    <section class="workspace-section" id="explorer" aria-labelledby="explorer-title">
      <div class="shell">
        <header class="section-heading">
          <p class="eyebrow">Quick explorer</p>
          <h2 id="explorer-title">从一个问题开始</h2>
          <p>选择常用分析场景，查询结果会以可读结构展示；需要完整响应时可展开原始 JSON。</p>
        </header>

        <div class="workspace">
          <section class="panel query-panel" aria-labelledby="query-panel-title">
            <header class="panel-head">
              <div>
                <span class="panel-kicker">Query</span>
                <h3 class="panel-title" id="query-panel-title">选择分析方式</h3>
              </div>
            </header>

            <div class="query-tabs" role="tablist" aria-label="查询类型">
              <button class="query-tab" id="tab-job-skills" type="button" role="tab" aria-selected="true" aria-controls="form-job-skills" data-tab="job-skills"><span class="tab-mark" aria-hidden="true">岗</span><span>岗位技能</span></button>
              <button class="query-tab" id="tab-skill-trend" type="button" role="tab" aria-selected="false" aria-controls="form-skill-trend" tabindex="-1" data-tab="skill-trend"><span class="tab-mark" aria-hidden="true">趋</span><span>技能趋势</span></button>
              <button class="query-tab" id="tab-search" type="button" role="tab" aria-selected="false" aria-controls="form-search" tabindex="-1" data-tab="search"><span class="tab-mark" aria-hidden="true">搜</span><span>全图搜索</span></button>
              <button class="query-tab" id="tab-salary" type="button" role="tab" aria-selected="false" aria-controls="form-salary" tabindex="-1" data-tab="salary"><span class="tab-mark" aria-hidden="true">薪</span><span>岗位薪资</span></button>
              <button class="query-tab" id="tab-city" type="button" role="tab" aria-selected="false" aria-controls="form-city" tabindex="-1" data-tab="city"><span class="tab-mark" aria-hidden="true">城</span><span>城市排名</span></button>
            </div>

            <form class="query-form" id="form-job-skills" role="tabpanel" aria-labelledby="tab-job-skills" data-query="job-skills">
              <h3>岗位需要哪些技能？</h3>
              <p class="form-intro">查看目标岗位关联的技能清单，快速梳理能力要求。</p>
              <label class="field-label" for="job-skills-value">岗位名称</label>
              <div class="field-row">
                <input class="field" id="job-skills-value" name="value" value="算法工程师" placeholder="例如：算法工程师" maxlength="80" autocomplete="off" required>
                <button class="button button-primary submit-button" type="submit">查询技能</button>
              </div>
              <div class="suggestions" aria-label="岗位示例">
                <button class="suggestion" type="button" data-fill="算法工程师">算法工程师</button>
                <button class="suggestion" type="button" data-fill="数据分析师">数据分析师</button>
                <button class="suggestion" type="button" data-fill="机器学习工程师">机器学习工程师</button>
              </div>
              <div class="endpoint"><span class="method">GET</span><code>/job/{岗位名称}/skills</code></div>
            </form>

            <form class="query-form" id="form-skill-trend" role="tabpanel" aria-labelledby="tab-skill-trend" data-query="skill-trend" hidden>
              <h3>技能需求如何变化？</h3>
              <p class="form-intro">按年份查看技能需求量，识别增长、稳定或降温趋势。</p>
              <label class="field-label" for="skill-trend-value">技能名称</label>
              <div class="field-row">
                <input class="field" id="skill-trend-value" name="value" value="Python" placeholder="例如：Python" maxlength="80" autocomplete="off" required>
                <button class="button button-primary submit-button" type="submit">查看趋势</button>
              </div>
              <div class="suggestions" aria-label="技能示例">
                <button class="suggestion" type="button" data-fill="Python">Python</button>
                <button class="suggestion" type="button" data-fill="机器学习">机器学习</button>
                <button class="suggestion" type="button" data-fill="大语言模型">大语言模型</button>
              </div>
              <div class="endpoint"><span class="method">GET</span><code>/skill/{技能名称}/trend</code></div>
            </form>

            <form class="query-form" id="form-search" role="tabpanel" aria-labelledby="tab-search" data-query="search" hidden>
              <h3>搜索整个知识图谱</h3>
              <p class="form-intro">同时匹配岗位、企业与技能名称，适合从模糊线索开始。</p>
              <label class="field-label" for="search-value">搜索关键词</label>
              <div class="field-row">
                <input class="field" id="search-value" name="value" placeholder="岗位、技能或企业" maxlength="80" autocomplete="off" required>
                <button class="button button-primary submit-button" type="submit">全图搜索</button>
              </div>
              <div class="suggestions" aria-label="搜索示例">
                <button class="suggestion" type="button" data-fill="自然语言处理">自然语言处理</button>
                <button class="suggestion" type="button" data-fill="推荐算法">推荐算法</button>
                <button class="suggestion" type="button" data-fill="北京">北京</button>
              </div>
              <div class="endpoint"><span class="method">GET</span><code>/search?keyword={关键词}</code></div>
            </form>

            <form class="query-form" id="form-salary" role="tabpanel" aria-labelledby="tab-salary" data-query="salary" hidden>
              <h3>岗位薪资水平如何？</h3>
              <p class="form-intro">查看岗位关联的薪资范围与统计信息，辅助横向比较。</p>
              <label class="field-label" for="salary-value">岗位名称</label>
              <div class="field-row">
                <input class="field" id="salary-value" name="value" value="算法工程师" placeholder="例如：算法工程师" maxlength="80" autocomplete="off" required>
                <button class="button button-primary submit-button" type="submit">分析薪资</button>
              </div>
              <div class="suggestions" aria-label="岗位示例">
                <button class="suggestion" type="button" data-fill="算法工程师">算法工程师</button>
                <button class="suggestion" type="button" data-fill="数据科学家">数据科学家</button>
                <button class="suggestion" type="button" data-fill="AI产品经理">AI 产品经理</button>
              </div>
              <div class="endpoint"><span class="method">GET</span><code>/job/{岗位名称}/salary</code></div>
            </form>

            <form class="query-form" id="form-city" role="tabpanel" aria-labelledby="tab-city" data-query="city" hidden>
              <h3>AI 岗位集中在哪些城市？</h3>
              <p class="form-intro">选择年份，查看城市 AI 岗位数量排名与地域分布。</p>
              <label class="field-label" for="city-value">数据年份</label>
              <div class="field-row">
                <select class="field" id="city-value" name="value" required>
                  <option value="2026" selected>2026 年</option>
                  <option value="2025">2025 年</option>
                  <option value="2024">2024 年</option>
                  <option value="2023">2023 年</option>
                  <option value="2022">2022 年</option>
                  <option value="2021">2021 年</option>
                  <option value="2020">2020 年</option>
                </select>
                <button class="button button-primary submit-button" type="submit">查看排名</button>
              </div>
              <div class="endpoint"><span class="method">GET</span><code>/cities/ranking/{年份}?limit=20</code></div>
            </form>
          </section>

          <section class="panel result-panel" aria-labelledby="result-panel-title" aria-busy="false">
            <header class="panel-head">
              <div>
                <span class="panel-kicker">Result</span>
                <h3 class="panel-title" id="result-panel-title">查询结果</h3>
              </div>
              <div class="result-actions">
                <button class="icon-button" id="copy-result" type="button" disabled>复制 JSON</button>
                <button class="icon-button" id="clear-result" type="button" disabled>清空</button>
              </div>
            </header>
            <div class="result-meta">
              <span id="result-endpoint">等待查询</span>
              <span class="result-state" id="result-state" data-state="idle">就绪</span>
            </div>
            <div class="result-body" id="result-body">
              <div class="empty-state" id="initial-state">
                <div class="state-inner">
                  <div class="state-icon" aria-hidden="true">↗</div>
                  <p class="state-title">结果会显示在这里</p>
                  <p class="state-copy">选择左侧场景并提交。我们会保留结构化视图，也可以随时查看或复制原始响应。</p>
                </div>
              </div>
              <div class="loading-state" id="loading-state" hidden aria-label="正在加载查询结果">
                <div class="skeleton"></div><div class="skeleton"></div><div class="skeleton"></div><div class="skeleton skeleton-card"></div><div class="skeleton skeleton-card"></div>
              </div>
              <div class="error-state" id="error-state" hidden>
                <div class="state-inner">
                  <div class="state-icon" aria-hidden="true">!</div>
                  <p class="state-title" id="error-title">查询未完成</p>
                  <p class="state-copy" id="error-message">请稍后重试。</p>
                  <button class="button button-secondary" id="retry-button" type="button">重新查询</button>
                </div>
              </div>
              <div class="result-view" id="result-view" hidden>
                <div id="result-preview"></div>
                <details class="raw-details">
                  <summary>查看原始 JSON</summary>
                  <pre class="raw-json" id="raw-result"></pre>
                </details>
              </div>
              <p class="sr-only" id="result-announcement" role="status" aria-live="polite"></p>
            </div>
          </section>
        </div>
      </div>
    </section>

    <section class="shell deep-dive" aria-labelledby="deep-dive-title">
      <div>
        <h2 id="deep-dive-title">需要更细的筛选？</h2>
        <p>交互式文档覆盖批量查询、技能网络、学历经验、企业画像与年度报告等完整能力，并提供可直接执行的参数示例。</p>
      </div>
      <div class="actions">
        <a class="button button-primary" href="/docs">打开 Swagger UI</a>
        <a class="button button-secondary" href="/redoc">阅读 API 参考</a>
      </div>
    </section>
  </main>

  <footer>
    <div class="shell footer-inner">
      <span>AI 招聘知识图谱 · FastAPI + Neo4j</span>
      <nav class="footer-links" aria-label="页脚导航">
        <a href="/health">健康检查</a>
        <a href="/openapi.json">OpenAPI JSON</a>
      </nav>
    </div>
  </footer>

  <script>
    (() => {
      "use strict";

      const tabs = Array.from(document.querySelectorAll("[data-tab]"));
      const forms = Array.from(document.querySelectorAll(".query-form"));
      const resultPanel = document.querySelector(".result-panel");
      const initialState = document.querySelector("#initial-state");
      const loadingState = document.querySelector("#loading-state");
      const errorState = document.querySelector("#error-state");
      const resultView = document.querySelector("#result-view");
      const resultPreview = document.querySelector("#result-preview");
      const rawResult = document.querySelector("#raw-result");
      const resultEndpoint = document.querySelector("#result-endpoint");
      const resultState = document.querySelector("#result-state");
      const announcement = document.querySelector("#result-announcement");
      const copyButton = document.querySelector("#copy-result");
      const clearButton = document.querySelector("#clear-result");
      const retryButton = document.querySelector("#retry-button");
      const errorTitle = document.querySelector("#error-title");
      const errorMessage = document.querySelector("#error-message");
      const healthButton = document.querySelector("#health-button");
      const healthText = document.querySelector("#health-text");

      const state = {
        controller: null,
        requestId: 0,
        lastRequest: null,
        rawPayload: null
      };

      const labels = {
        job_name: "岗位名称",
        skill_name: "技能名称",
        keyword: "关键词",
        year: "年份",
        count: "结果数量",
        skill_count: "技能数量",
        job_count: "岗位数量",
        city: "城市",
        company: "企业",
        skills: "技能",
        trend: "需求趋势",
        results: "搜索结果",
        salary: "薪资统计",
        salary_stats: "薪资统计",
        city_ranking: "城市排名",
        avg_salary: "平均薪资",
        min_salary: "最低薪资",
        max_salary: "最高薪资",
        job_title: "岗位",
        job_count_value: "岗位数",
        demand_count: "需求量"
      };

      const queryBuilders = {
        "job-skills": value => `/job/${encodeURIComponent(value)}/skills`,
        "skill-trend": value => `/skill/${encodeURIComponent(value)}/trend`,
        search: value => `/search?keyword=${encodeURIComponent(value)}&limit=50`,
        salary: value => `/job/${encodeURIComponent(value)}/salary`,
        city: value => `/cities/ranking/${encodeURIComponent(value)}?limit=20`
      };

      function activateTab(name, moveFocus = false) {
        tabs.forEach(tab => {
          const active = tab.dataset.tab === name;
          tab.setAttribute("aria-selected", String(active));
          tab.tabIndex = active ? 0 : -1;
          if (active && moveFocus) tab.focus();
        });
        forms.forEach(form => {
          const active = form.dataset.query === name;
          form.hidden = !active;
        });
      }

      tabs.forEach((tab, index) => {
        tab.addEventListener("click", () => activateTab(tab.dataset.tab));
        tab.addEventListener("keydown", event => {
          if (!["ArrowLeft", "ArrowRight", "Home", "End"].includes(event.key)) return;
          event.preventDefault();
          let nextIndex = index;
          if (event.key === "ArrowRight") nextIndex = (index + 1) % tabs.length;
          if (event.key === "ArrowLeft") nextIndex = (index - 1 + tabs.length) % tabs.length;
          if (event.key === "Home") nextIndex = 0;
          if (event.key === "End") nextIndex = tabs.length - 1;
          activateTab(tabs[nextIndex].dataset.tab, true);
        });
      });

      document.querySelectorAll("[data-fill]").forEach(button => {
        button.addEventListener("click", () => {
          const form = button.closest("form");
          const field = form.elements.value;
          field.value = button.dataset.fill;
          field.focus();
        });
      });

      forms.forEach(form => {
        form.addEventListener("submit", event => {
          event.preventDefault();
          if (!form.reportValidity()) return;
          const value = String(form.elements.value.value).trim();
          if (!value) {
            form.elements.value.setCustomValidity("请输入查询内容");
            form.elements.value.reportValidity();
            return;
          }
          form.elements.value.setCustomValidity("");
          const url = queryBuilders[form.dataset.query](value);
          executeQuery({ url, label: form.querySelector("h3").textContent, form });
        });
        form.elements.value.addEventListener("input", () => form.elements.value.setCustomValidity(""));
      });

      function showOnly(target) {
        [initialState, loadingState, errorState, resultView].forEach(view => {
          view.hidden = view !== target;
        });
      }

      function setResultStatus(text, status) {
        resultState.textContent = text;
        resultState.dataset.state = status;
      }

      function setLoading(request) {
        showOnly(loadingState);
        resultPanel.setAttribute("aria-busy", "true");
        resultEndpoint.textContent = request.url;
        setResultStatus("查询中", "idle");
        announcement.textContent = `正在执行${request.label}`;
        copyButton.disabled = true;
        clearButton.disabled = false;
        forms.forEach(form => form.querySelector("[type=submit]").disabled = false);
        request.form.querySelector("[type=submit]").disabled = true;
      }

      function finishLoading(request) {
        resultPanel.setAttribute("aria-busy", "false");
        request.form.querySelector("[type=submit]").disabled = false;
      }

      async function executeQuery(request) {
        if (state.controller) state.controller.abort();
        const controller = new AbortController();
        const requestId = ++state.requestId;
        const started = performance.now();
        let timedOut = false;
        state.controller = controller;
        state.lastRequest = request;
        state.rawPayload = null;
        setLoading(request);

        const timeout = window.setTimeout(() => {
          timedOut = true;
          controller.abort();
        }, 20000);

        try {
          const response = await fetch(request.url, {
            headers: { Accept: "application/json" },
            signal: controller.signal
          });
          const contentType = response.headers.get("content-type") || "";
          let payload;
          if (contentType.includes("application/json")) {
            payload = await response.json();
          } else {
            const text = await response.text();
            payload = text ? { message: text } : null;
          }

          if (!response.ok) {
            const message = payload?.detail || payload?.message || `服务返回 ${response.status}`;
            const failure = new Error(message);
            failure.status = response.status;
            throw failure;
          }
          if (requestId !== state.requestId) return;

          state.rawPayload = payload;
          const elapsed = Math.max(1, Math.round(performance.now() - started));
          renderSuccess(payload, elapsed);
        } catch (error) {
          if (requestId !== state.requestId) return;
          if (error.name === "AbortError" && !timedOut) return;
          renderError(error, timedOut);
        } finally {
          window.clearTimeout(timeout);
          if (requestId === state.requestId) {
            finishLoading(request);
            state.controller = null;
          }
        }
      }

      function renderSuccess(payload, elapsed) {
        const data = payload && Object.prototype.hasOwnProperty.call(payload, "data") ? payload.data : payload;
        const empty = isEmptyResult(data);
        showOnly(resultView);
        resultPreview.replaceChildren();
        rawResult.textContent = JSON.stringify(payload, null, 2);

        if (empty) {
          const notice = element("div", "notice-empty", "查询已完成，但当前条件下没有匹配数据。可以换一个关键词或年份重试。");
          resultPreview.append(notice);
        }
        renderValue(data, resultPreview, "查询数据", 0);

        setResultStatus(empty ? `暂无数据 · ${elapsed} ms` : `完成 · ${elapsed} ms`, empty ? "empty" : "success");
        announcement.textContent = empty ? "查询完成，暂无匹配数据" : "查询完成，结果已显示";
        copyButton.disabled = false;
        clearButton.disabled = false;
      }

      function renderError(error, timedOut) {
        showOnly(errorState);
        const status = Number(error.status || 0);
        if (timedOut) {
          errorTitle.textContent = "查询超时";
          errorMessage.textContent = "服务在 20 秒内没有响应，请检查数据库状态后重试。";
        } else if (status === 503) {
          errorTitle.textContent = "图数据库尚未连接";
          errorMessage.textContent = "API 服务在线，但 Neo4j 当前不可用。请检查连接配置后重试。";
        } else if (status === 429) {
          errorTitle.textContent = "请求过于频繁";
          errorMessage.textContent = "已触发接口限流，请稍候再试。";
        } else {
          errorTitle.textContent = status ? `查询失败 · ${status}` : "无法连接服务";
          errorMessage.textContent = error.message || "请检查网络连接后重试。";
        }
        setResultStatus("未完成", "error");
        announcement.textContent = `${errorTitle.textContent}。${errorMessage.textContent}`;
        copyButton.disabled = true;
        clearButton.disabled = false;
      }

      function isPlainObject(value) {
        return value !== null && typeof value === "object" && !Array.isArray(value);
      }

      function isEmptyStructure(value) {
        if (value === null || value === undefined || value === "") return true;
        if (Array.isArray(value)) return value.length === 0;
        if (isPlainObject(value)) {
          const values = Object.values(value);
          return values.length === 0 || values.every(isEmptyStructure);
        }
        return false;
      }

      function isEmptyResult(data) {
        if (isEmptyStructure(data)) return true;
        if (!isPlainObject(data)) return false;
        const collections = Object.values(data).filter(value => Array.isArray(value) || isPlainObject(value));
        return collections.length > 0 && collections.every(isEmptyStructure);
      }

      function prettyKey(key) {
        return labels[key] || String(key).replaceAll("_", " ");
      }

      function formatValue(value) {
        if (value === null || value === undefined || value === "") return "—";
        if (typeof value === "boolean") return value ? "是" : "否";
        if (typeof value === "number") return new Intl.NumberFormat("zh-CN", { maximumFractionDigits: 2 }).format(value);
        return String(value);
      }

      function shorten(value, maxLength = 160) {
        const text = formatValue(value);
        return text.length > maxLength ? `${text.slice(0, maxLength)}…` : text;
      }

      function element(tag, className, text) {
        const node = document.createElement(tag);
        if (className) node.className = className;
        if (text !== undefined) node.textContent = text;
        return node;
      }

      function appendFacts(entries, container) {
        if (!entries.length) return;
        const list = element("dl", "facts");
        entries.forEach(([key, value]) => {
          const item = element("div", "fact");
          item.append(element("dt", "", prettyKey(key)), element("dd", "", shorten(value)));
          list.append(item);
        });
        container.append(list);
      }

      function appendTable(items, container, label) {
        const allColumns = [];
        items.forEach(item => Object.keys(item).forEach(key => {
          if (!allColumns.includes(key)) allColumns.push(key);
        }));
        const columns = allColumns.slice(0, 7);
        const wrap = element("div", "table-wrap");
        const table = document.createElement("table");
        const caption = element("caption", "sr-only", label);
        const thead = document.createElement("thead");
        const headRow = document.createElement("tr");
        columns.forEach(column => headRow.append(element("th", "", prettyKey(column))));
        thead.append(headRow);
        const tbody = document.createElement("tbody");
        items.slice(0, 60).forEach(item => {
          const row = document.createElement("tr");
          columns.forEach(column => {
            const raw = item[column];
            const value = isPlainObject(raw) || Array.isArray(raw) ? JSON.stringify(raw) : raw;
            const cell = element("td", "", shorten(value));
            if (formatValue(value).length > 160) cell.title = formatValue(value);
            row.append(cell);
          });
          tbody.append(row);
        });
        table.append(caption, thead, tbody);
        wrap.append(table);
        container.append(wrap);
        if (items.length > 60 || allColumns.length > 7) {
          const omitted = [];
          if (items.length > 60) omitted.push(`仅展示前 60 / ${items.length} 行`);
          if (allColumns.length > 7) omitted.push(`仅展示前 7 / ${allColumns.length} 列`);
          container.append(element("p", "state-copy", `${omitted.join("；")}，完整内容见原始 JSON。`));
        }
      }

      function renderValue(value, container, label, depth) {
        if (value === null || value === undefined) {
          container.append(element("div", "inline-empty", "暂无数据"));
          return;
        }

        if (Array.isArray(value)) {
          if (!value.length) {
            container.append(element("div", "inline-empty", "暂无匹配记录"));
          } else if (value.every(item => !isPlainObject(item) && !Array.isArray(item))) {
            const tags = element("div", "tag-list");
            value.forEach(item => tags.append(element("span", "data-tag", shorten(item, 90))));
            container.append(tags);
          } else if (value.every(isPlainObject)) {
            appendTable(value, container, label);
          } else {
            container.append(element("pre", "raw-json", JSON.stringify(value, null, 2)));
          }
          return;
        }

        if (isPlainObject(value)) {
          const entries = Object.entries(value);
          if (!entries.length) {
            container.append(element("div", "inline-empty", "暂无数据"));
            return;
          }
          appendFacts(entries.filter(([, item]) => !isPlainObject(item) && !Array.isArray(item)), container);
          entries.filter(([, item]) => isPlainObject(item) || Array.isArray(item)).forEach(([key, item]) => {
            const group = element("section", "result-group");
            group.append(element("h4", "result-group-title", prettyKey(key)));
            if (depth < 3) renderValue(item, group, prettyKey(key), depth + 1);
            else group.append(element("pre", "raw-json", JSON.stringify(item, null, 2)));
            container.append(group);
          });
          return;
        }

        appendFacts([[label, value]], container);
      }

      retryButton.addEventListener("click", () => {
        if (state.lastRequest) executeQuery(state.lastRequest);
      });

      clearButton.addEventListener("click", () => {
        if (state.controller) state.controller.abort();
        state.requestId += 1;
        state.controller = null;
        state.lastRequest = null;
        state.rawPayload = null;
        resultPanel.setAttribute("aria-busy", "false");
        forms.forEach(form => form.querySelector("[type=submit]").disabled = false);
        showOnly(initialState);
        resultEndpoint.textContent = "等待查询";
        setResultStatus("就绪", "idle");
        copyButton.disabled = true;
        clearButton.disabled = true;
        announcement.textContent = "查询结果已清空";
      });

      copyButton.addEventListener("click", async () => {
        if (state.rawPayload === null) return;
        const text = JSON.stringify(state.rawPayload, null, 2);
        try {
          if (navigator.clipboard && window.isSecureContext) {
            await navigator.clipboard.writeText(text);
          } else {
            const helper = document.createElement("textarea");
            helper.value = text;
            helper.setAttribute("readonly", "");
            helper.style.position = "fixed";
            helper.style.opacity = "0";
            document.body.append(helper);
            helper.select();
            const copied = document.execCommand("copy");
            helper.remove();
            if (!copied) throw new Error("copy failed");
          }
          copyButton.textContent = "已复制";
          announcement.textContent = "原始 JSON 已复制";
          window.setTimeout(() => { copyButton.textContent = "复制 JSON"; }, 1600);
        } catch (_) {
          copyButton.textContent = "复制失败";
          window.setTimeout(() => { copyButton.textContent = "复制 JSON"; }, 1600);
        }
      });

      async function checkHealth() {
        healthButton.dataset.state = "checking";
        healthText.textContent = "检查服务中";
        healthButton.setAttribute("aria-label", "正在检查服务状态");
        const controller = new AbortController();
        const timeout = window.setTimeout(() => controller.abort(), 8000);
        try {
          const response = await fetch("/health", {
            headers: { Accept: "application/json" },
            signal: controller.signal
          });
          if (!response.ok) throw new Error(`health ${response.status}`);
          const payload = await response.json();
          const data = payload?.data || payload || {};
          if (data.database === "connected") {
            healthButton.dataset.state = "online";
            healthText.textContent = "图数据库已连接";
            healthButton.setAttribute("aria-label", "服务在线，图数据库已连接。点击重新检查");
          } else if (data.query_service === "unavailable") {
            healthButton.dataset.state = "offline";
            healthText.textContent = "查询组件不可用";
            healthButton.setAttribute("aria-label", "API 在线，查询组件不可用。点击重新检查");
          } else {
            healthButton.dataset.state = "degraded";
            healthText.textContent = "等待数据库";
            healthButton.setAttribute("aria-label", "API 在线，图数据库未连接。点击重新检查");
          }
        } catch (_) {
          healthButton.dataset.state = "offline";
          healthText.textContent = "服务不可用";
          healthButton.setAttribute("aria-label", "服务不可用。点击重新检查");
        } finally {
          window.clearTimeout(timeout);
        }
      }

      healthButton.addEventListener("click", checkHealth);
      checkHealth();
    })();
  </script>
</body>
</html>""")


@app.get("/health", tags=["系统"], summary="健康检查")
def health_check():
    """服务健康检查"""
    db_status = "disconnected"
    component_status = "available" if QUERY_SERVICE_AVAILABLE else "unavailable"
    try:
        service = get_query_service(require_connection=False)
        db_status = "connected" if _connector_is_connected(service) else "disconnected"
    except HTTPException:
        component_status = "unavailable"
    
    return success_response(
        data={
            "status": "healthy" if db_status == "connected" else "degraded",
            "database": db_status,
            "query_service": component_status,
            "uptime": "running",
        }
    )


@app.get("/stats", tags=["系统"], summary="服务统计")
def service_stats():
    """获取服务统计信息"""
    service = get_query_service(require_connection=False)
    stats = service.get_service_stats()
    return success_response(data=stats)


@app.post(
    "/integration/graph-payloads",
    status_code=201,
    tags=["系统"],
    summary="幂等导入统一平台图谱载荷",
    dependencies=[Depends(require_graph_import_token)],
)
def import_integration_graph(payload: IntegrationGraphPayload):
    """Import an approved graph payload through the controlled allow-list importer."""

    if not GRAPH_IMPORT_AVAILABLE or GraphPayloadImporter is None:
        raise HTTPException(status_code=503, detail="图谱导入组件不可用")
    service = get_query_service()
    try:
        imported = GraphPayloadImporter(service.connector).import_payload(
            payload.to_payload()
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=502, detail="Neo4j 图谱导入失败") from exc
    if hasattr(service, "clear_cache"):
        service.clear_cache()
    return success_response(
        data={**imported, "idempotent": True},
        message="图谱载荷已导入",
    )


@app.get(
    "/integration/graph/explore",
    tags=["岗位能力图谱"],
    summary="获取岗位为焦点的初始图谱",
)
def explore_integration_graph(
    depth: int = Query(default=2, ge=1, le=2),
    max_nodes: int = Query(default=80, ge=2, le=200),
):
    service = get_query_service()
    try:
        graph = GraphExplorer(service.connector).explore(
            depth=depth,
            max_nodes=max_nodes,
        )
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=502, detail="Neo4j 图谱查询失败") from exc
    return success_response(data=graph)


@app.get(
    "/integration/graph/search",
    tags=["岗位能力图谱"],
    summary="模糊搜索统一图谱实体",
)
def search_integration_graph(
    query: Annotated[str, Query(min_length=1, max_length=200)],
    limit: int = Query(default=20, ge=1, le=50),
):
    service = get_query_service()
    try:
        nodes = GraphExplorer(service.connector).search(query, limit=limit)
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=502, detail="Neo4j 图谱查询失败") from exc
    return success_response(data=nodes)


@app.get(
    "/integration/graph/neighbors/{node_key}",
    tags=["岗位能力图谱"],
    summary="查询实体一至二跳邻居",
)
def integration_graph_neighbors(
    node_key: Annotated[str, Path(min_length=1, max_length=256)],
    depth: int = Query(default=1, ge=1, le=2),
    max_nodes: int = Query(default=80, ge=2, le=200),
):
    service = get_query_service()
    try:
        graph = GraphExplorer(service.connector).neighbors(
            node_key,
            depth=depth,
            max_nodes=max_nodes,
        )
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=502, detail="Neo4j 图谱查询失败") from exc
    return success_response(data={**graph, "focus_node_key": node_key, "depth": depth})


@app.get(
    "/integration/graph/paths",
    tags=["岗位能力图谱"],
    summary="查询实体之间的最短推理路径",
)
def integration_graph_paths(
    start_key: Annotated[str, Query(min_length=1, max_length=256)],
    end_key: Annotated[str, Query(min_length=1, max_length=256)],
    limit: int = Query(default=3, ge=1, le=5),
):
    service = get_query_service()
    try:
        graph = GraphExplorer(service.connector).paths(
            start_key,
            end_key,
            limit=limit,
        )
    except (ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=502, detail="Neo4j 图谱查询失败") from exc
    return success_response(data=graph)


# ==================== 第一部分：岗位-技能关联接口 ====================

@app.get("/job/{job_name}/skills", tags=["岗位-技能"], summary="查询岗位所需技能")
def get_job_skills(
    job_name: JobPath,
):
    """
    查询某个岗位要求掌握的所有技能
    
    - **job_name**: 岗位名称（URL路径参数）
    """
    service = get_query_service()
    skills = service.get_skills_by_job(job_name)
    return success_response(
        data={
            "job_name": job_name,
            "skills": skills,
            "skill_count": len(skills),
        }
    )


@app.get("/job/{job_name}/skills/detail", tags=["岗位-技能"], summary="查询岗位技能详情")
def get_job_skills_detail(
    job_name: JobPath,
):
    """
    查询岗位技能详情（含技能等级、优先级）
    
    - **job_name**: 岗位名称
    """
    service = get_query_service()
    details = service.get_skills_by_job_with_detail(job_name)
    return success_response(
        data={
            "job_name": job_name,
            "skills": details,
            "skill_count": len(details),
        }
    )


@app.get("/skill/{skill_name}/jobs", tags=["岗位-技能"], summary="查询需要某技能的岗位")
def get_skill_jobs(
    skill_name: SkillPath,
    year: Optional[int] = Query(None, ge=2020, le=2030, description="筛选年份"),
    limit: int = Query(100, ge=1, le=500, description="返回数量"),
):
    """
    查询需要某个技能的所有岗位
    
    - **skill_name**: 技能名称
    - **year**: 可选，筛选特定年份
    - **limit**: 返回数量上限
    """
    service = get_query_service()
    jobs = service.get_jobs_by_skill(skill_name, year=year, limit=limit)
    return success_response(
        data={
            "skill_name": skill_name,
            "year": year,
            "jobs": jobs,
            "job_count": len(jobs),
        }
    )


@app.post("/skills/jobs/batch", tags=["岗位-技能"], summary="批量查询技能对应岗位")
def batch_get_skill_jobs(request: BatchSkillRequest):
    """
    批量查询多个技能对应的岗位
    
    - **skill_names**: 技能名称列表
    """
    service = get_query_service()
    result = {}
    for skill_name in request.skill_names:
        jobs = service.get_jobs_by_skill(skill_name, limit=request.limit)
        result[skill_name] = {
            "jobs": jobs,
            "count": len(jobs),
        }
    return success_response(data=result)


@app.post("/jobs/skills/batch", tags=["岗位-技能"], summary="批量查询岗位技能")
def batch_get_job_skills(request: BatchJobRequest):
    """
    批量查询多个岗位的技能
    
    - **job_names**: 岗位名称列表
    """
    service = get_query_service()
    skills_map = service.get_skills_batch(request.job_names)
    return success_response(data=skills_map)


# ==================== 第二部分：技能趋势接口 ====================

@app.get("/skill/{skill_name}/trend", tags=["技能趋势"], summary="查询技能需求趋势")
def get_skill_trend(
    skill_name: SkillPath,
):
    """
    查询某个技能历年需求趋势
    
    - **skill_name**: 技能名称
    """
    service = get_query_service()
    trend = service.get_skill_trend(skill_name)
    return success_response(
        data={
            "skill_name": skill_name,
            "trend": trend,
        }
    )


@app.get("/skills/top/{year}", tags=["技能趋势"], summary="查询年度热门技能")
def get_top_skills(
    year: int = Path(..., ge=2020, le=2030, description="发布年份"),
    limit: int = Query(20, ge=1, le=100, description="返回数量"),
):
    """
    查询某年最热门技能Top N
    
    - **year**: 发布年份
    - **limit**: 返回数量
    """
    service = get_query_service()
    skills = service.get_top_skills_by_year(year, limit=limit)
    return success_response(
        data={
            "year": year,
            "top_skills": skills,
        }
    )


@app.get("/skill/{skill_name}/growth", tags=["技能趋势"], summary="查询技能增长率")
def get_skill_growth(
    skill_name: SkillPath,
):
    """
    查询某个技能的年度增长率
    
    - **skill_name**: 技能名称
    """
    service = get_query_service()
    growth = service.get_skill_growth_rate(skill_name)
    return success_response(
        data={
            "skill_name": skill_name,
            "growth_rate": growth,
        }
    )


@app.post("/skills/emerging", tags=["技能趋势"], summary="查询新兴技能")
def get_emerging_skills(request: TrendRequest):
    """
    查询在时间范围内快速增长的新兴技能
    
    - **start_year**: 起始年份
    - **end_year**: 结束年份
    """
    service = get_query_service()
    skills = service.get_emerging_skills(
        request.start_year, request.end_year, limit=request.limit
    )
    return success_response(
        data={
            "start_year": request.start_year,
            "end_year": request.end_year,
            "emerging_skills": skills,
        }
    )


@app.post("/skills/declining", tags=["技能趋势"], summary="查询衰退技能")
def get_declining_skills(request: TrendRequest):
    """
    查询在时间范围内需求下降的衰退技能
    
    - **start_year**: 起始年份
    - **end_year**: 结束年份
    """
    service = get_query_service()
    skills = service.get_declining_skills(
        request.start_year, request.end_year, limit=request.limit
    )
    return success_response(
        data={
            "start_year": request.start_year,
            "end_year": request.end_year,
            "declining_skills": skills,
        }
    )


@app.get("/skills/distribution/{year}", tags=["技能趋势"], summary="查询技能类型分布")
def get_skill_distribution(
    year: int = Path(..., ge=2020, le=2030, description="发布年份"),
):
    """
    查询某年技能类型分布
    
    - **year**: 发布年份
    """
    service = get_query_service()
    distribution = service.get_skill_type_distribution(year)
    return success_response(
        data={
            "year": year,
            "distribution": distribution,
        }
    )


# ==================== 第三部分：薪资分析接口 ====================

@app.get("/job/{job_name}/salary", tags=["薪资分析"], summary="查询岗位薪资")
def get_job_salary(
    job_name: JobPath,
):
    """
    查询某个岗位的薪资范围
    
    - **job_name**: 岗位名称
    """
    service = get_query_service()
    salary = service.get_salary_by_job(job_name)
    return success_response(
        data={
            "job_name": job_name,
            "salary": salary,
        }
    )


@app.get("/skill/{skill_name}/salary", tags=["薪资分析"], summary="查询技能薪资统计")
def get_skill_salary(
    skill_name: SkillPath,
):
    """
    查询需要某个技能的岗位薪资统计
    
    - **skill_name**: 技能名称
    """
    service = get_query_service()
    salary = service.get_salary_by_skill(skill_name)
    return success_response(
        data={
            "skill_name": skill_name,
            "salary_stats": salary,
        }
    )


@app.post("/skills/salary/combination", tags=["薪资分析"], summary="查询技能组合薪资")
def get_skill_combination_salary(request: SkillCombinationRequest):
    """
    查询需要特定技能组合的岗位薪资
    
    - **skills**: 技能列表
    - **match_all**: 是否必须全部匹配
    """
    service = get_query_service()
    salary = service.get_salary_by_skill_combination(
        request.skills, match_all=request.match_all
    )
    return success_response(
        data={
            "skills": request.skills,
            "match_all": request.match_all,
            "salary_stats": salary,
        }
    )


@app.get("/skill/{skill_name}/salary/trend", tags=["薪资分析"], summary="查询技能薪资趋势")
def get_skill_salary_trend(
    skill_name: SkillPath,
):
    """
    查询需要某技能的岗位薪资年度变化
    
    - **skill_name**: 技能名称
    """
    service = get_query_service()
    trend = service.get_salary_trend_by_skill(skill_name)
    return success_response(
        data={
            "skill_name": skill_name,
            "salary_trend": trend,
        }
    )


@app.get("/skills/high-salary", tags=["薪资分析"], summary="查询高薪技能")
def get_high_salary_skills(
    min_salary: int = Query(30000, ge=0, description="最低薪资阈值"),
    year: Optional[int] = Query(None, ge=2020, le=2030, description="筛选年份"),
    limit: int = Query(20, ge=1, le=100, description="返回数量"),
):
    """
    查询高薪岗位最常要求的技能
    
    - **min_salary**: 最低薪资阈值
    - **year**: 可选年份
    - **limit**: 返回数量
    """
    service = get_query_service()
    skills = service.get_high_salary_skills(
        min_salary=min_salary, year=year, limit=limit
    )
    return success_response(
        data={
            "min_salary": min_salary,
            "year": year,
            "high_salary_skills": skills,
        }
    )


# ==================== 第四部分：地域分析接口 ====================

@app.get("/city/{city}/jobs", tags=["地域分析"], summary="查询城市AI岗位")
def get_city_jobs(
    city: CityPath,
    year: Optional[int] = Query(None, ge=2020, le=2030, description="筛选年份"),
    limit: int = Query(100, ge=1, le=500, description="返回数量"),
):
    """
    查询某个城市的AI岗位
    
    - **city**: 城市名称
    - **year**: 可选年份
    - **limit**: 返回数量
    """
    service = get_query_service()
    jobs = service.get_jobs_by_city(city, year=year, limit=limit)
    return success_response(
        data={
            "city": city,
            "year": year,
            "jobs": jobs,
            "job_count": len(jobs),
        }
    )


@app.get("/cities/ranking/{year}", tags=["地域分析"], summary="查询城市AI岗位排名")
def get_city_ranking(
    year: int = Path(..., ge=2020, le=2030, description="发布年份"),
    limit: int = Query(20, ge=1, le=100, description="返回城市数量"),
):
    """
    查询某年城市AI岗位数量排名
    
    - **year**: 发布年份
    - **limit**: 返回数量
    """
    service = get_query_service()
    ranking = service.get_city_job_count(year, limit=limit)
    return success_response(
        data={
            "year": year,
            "city_ranking": ranking,
        }
    )


@app.get("/skill/{skill_name}/cities", tags=["地域分析"], summary="查询技能城市分布")
def get_skill_cities(
    skill_name: SkillPath,
    limit: int = Query(20, ge=1, le=50, description="返回城市数量"),
):
    """
    查询需要某个技能的城市分布
    
    - **skill_name**: 技能名称
    - **limit**: 返回数量
    """
    service = get_query_service()
    cities = service.get_skill_by_city(skill_name, limit=limit)
    return success_response(
        data={
            "skill_name": skill_name,
            "city_distribution": cities,
        }
    )


@app.get("/city/{city}/skill-profile", tags=["地域分析"], summary="查询城市技能画像")
def get_city_skill_profile(
    city: CityPath,
    year: Optional[int] = Query(None, ge=2020, le=2030, description="筛选年份"),
    limit: int = Query(30, ge=1, le=100, description="返回技能数量"),
):
    """
    查询某个城市的AI技能需求画像
    
    - **city**: 城市名称
    - **year**: 可选年份
    - **limit**: 返回数量
    """
    service = get_query_service()
    profile = service.get_city_skill_profile(city, year=year, limit=limit)
    return success_response(
        data={
            "city": city,
            "year": year,
            "skill_profile": profile,
        }
    )


@app.get("/skill/{skill_name}/cities/salary", tags=["地域分析"], summary="查询城市薪资对比")
def get_city_salary_comparison(
    skill_name: SkillPath,
    limit: int = Query(15, ge=1, le=50, description="返回城市数量"),
):
    """
    查询不同城市对同一技能的薪资对比
    
    - **skill_name**: 技能名称
    - **limit**: 返回数量
    """
    service = get_query_service()
    comparison = service.get_city_salary_comparison(skill_name, limit=limit)
    return success_response(
        data={
            "skill_name": skill_name,
            "city_salary_comparison": comparison,
        }
    )


# ==================== 第五部分：企业分析接口 ====================

@app.get("/company/{company_name}/jobs", tags=["企业分析"], summary="查询企业AI岗位")
def get_company_jobs(
    company_name: CompanyPath,
    limit: int = Query(50, ge=1, le=200, description="返回数量"),
):
    """
    查询某个企业发布的所有AI岗位
    
    - **company_name**: 企业名称
    - **limit**: 返回数量
    """
    service = get_query_service()
    jobs = service.get_jobs_by_company(company_name, limit=limit)
    return success_response(
        data={
            "company_name": company_name,
            "jobs": jobs,
            "job_count": len(jobs),
        }
    )


@app.get("/company/{company_name}/skill-profile", tags=["企业分析"], summary="查询企业技能画像")
def get_company_skill_profile(
    company_name: CompanyPath,
    limit: int = Query(30, ge=1, le=100, description="返回技能数量"),
):
    """
    查询企业的技能需求画像
    
    - **company_name**: 企业名称
    - **limit**: 返回数量
    """
    service = get_query_service()
    profile = service.get_company_skill_profile(company_name, limit=limit)
    return success_response(
        data={
            "company_name": company_name,
            "skill_profile": profile,
        }
    )


@app.get("/company/{company_name}/trend", tags=["企业分析"], summary="查询企业招聘趋势")
def get_company_trend(
    company_name: CompanyPath,
):
    """
    查询企业历年AI岗位招聘趋势
    
    - **company_name**: 企业名称
    """
    service = get_query_service()
    trend = service.get_company_recruitment_trend(company_name)
    return success_response(
        data={
            "company_name": company_name,
            "recruitment_trend": trend,
        }
    )


@app.get("/companies/top/{year}", tags=["企业分析"], summary="查询AI岗位最多企业")
def get_top_companies(
    year: int = Path(..., ge=2020, le=2030, description="发布年份"),
    limit: int = Query(20, ge=1, le=100, description="返回企业数量"),
):
    """
    查询某年发布AI岗位最多的企业
    
    - **year**: 发布年份
    - **limit**: 返回数量
    """
    service = get_query_service()
    companies = service.get_top_companies_by_ai_jobs(year, limit=limit)
    return success_response(
        data={
            "year": year,
            "top_companies": companies,
        }
    )


# ==================== 第六部分：学历与经验接口 ====================

@app.get("/education/{education}/jobs", tags=["学历经验"], summary="查询学历要求岗位")
def get_education_jobs(
    education: EducationPath,
    year: Optional[int] = Query(None, ge=2020, le=2030, description="筛选年份"),
    limit: int = Query(100, ge=1, le=500, description="返回数量"),
):
    """
    查询要求特定学历的岗位
    
    - **education**: 学历要求（如"本科"、"硕士"）
    - **year**: 可选年份
    - **limit**: 返回数量
    """
    service = get_query_service()
    jobs = service.get_jobs_by_education(education, year=year, limit=limit)
    return success_response(
        data={
            "education": education,
            "year": year,
            "jobs": jobs,
            "job_count": len(jobs),
        }
    )


@app.get("/education/salary/{year}", tags=["学历经验"], summary="查询学历薪资对比")
def get_education_salary(
    year: int = Path(..., ge=2020, le=2030, description="发布年份"),
):
    """
    查询不同学历要求的薪资对比
    
    - **year**: 发布年份
    """
    service = get_query_service()
    salary = service.get_salary_by_education(year)
    return success_response(
        data={
            "year": year,
            "education_salary": salary,
        }
    )


@app.get("/education/distribution/{year}", tags=["学历经验"], summary="查询学历分布")
def get_education_distribution(
    year: int = Path(..., ge=2020, le=2030, description="发布年份"),
):
    """
    查询某年学历要求分布
    
    - **year**: 发布年份
    """
    service = get_query_service()
    distribution = service.get_education_distribution(year)
    return success_response(
        data={
            "year": year,
            "distribution": distribution,
        }
    )


@app.get("/experience/jobs", tags=["学历经验"], summary="查询经验要求岗位")
def get_experience_jobs(
    min_exp: float = Query(..., ge=0, le=50, description="最低经验年限"),
    max_exp: Optional[float] = Query(None, ge=0, le=50, description="最高经验年限"),
    limit: int = Query(100, ge=1, le=500, description="返回数量"),
):
    """
    查询要求特定经验年限的岗位
    
    - **min_exp**: 最低经验年限
    - **max_exp**: 最高经验年限（可选）
    - **limit**: 返回数量
    """
    if max_exp is not None and max_exp < min_exp:
        raise HTTPException(status_code=422, detail="最高经验年限不能小于最低年限")
    service = get_query_service()
    jobs = service.get_jobs_by_experience(
        min_exp=min_exp, max_exp=max_exp, limit=limit
    )
    return success_response(
        data={
            "min_exp": min_exp,
            "max_exp": max_exp,
            "jobs": jobs,
            "job_count": len(jobs),
        }
    )


# ==================== 第七部分：技能网络接口 ====================

@app.get("/skill/{skill_name}/cooccurrence", tags=["技能网络"], summary="查询技能共现")
def get_skill_cooccurrence(
    skill_name: SkillPath,
    min_cooccurrence: int = Query(2, ge=1, description="最小共现次数"),
    limit: int = Query(30, ge=1, le=100, description="返回数量"),
):
    """
    查询与某个技能共同出现的其他技能
    
    - **skill_name**: 目标技能名称
    - **min_cooccurrence**: 最小共现次数
    - **limit**: 返回数量
    """
    service = get_query_service()
    cooccurrence = service.get_skill_cooccurrence(
        skill_name, min_cooccurrence=min_cooccurrence, limit=limit
    )
    return success_response(
        data={
            "skill_name": skill_name,
            "cooccurrence": cooccurrence,
        }
    )


@app.get("/skills/centrality", tags=["技能网络"], summary="查询技能中心性")
def get_skill_centrality(
    limit: int = Query(30, ge=1, le=100, description="返回数量"),
):
    """
    查询技能中心性排名（与其他技能共现最多的技能）
    
    - **limit**: 返回数量
    """
    service = get_query_service()
    centrality = service.get_skill_centrality(limit=limit)
    return success_response(
        data={
            "skill_centrality": centrality,
        }
    )


@app.get("/skills/transition", tags=["技能网络"], summary="查询技能迁移")
def get_skill_transition(
    prev_skill: SkillQuery,
    next_skill: SkillQuery,
):
    """
    查询同时需要两个技能的岗位（技能迁移路径）
    
    - **prev_skill**: 前置技能
    - **next_skill**: 目标技能
    """
    service = get_query_service()
    transition = service.get_skill_transition(prev_skill, next_skill)
    return success_response(
        data={
            "prev_skill": prev_skill,
            "next_skill": next_skill,
            "transition_jobs": transition,
        }
    )


# ==================== 第八部分：时序分析接口 ====================

@app.post("/skills/evolution", tags=["时序分析"], summary="查询技能时序演变")
def get_skill_evolution(request: TrendRequest):
    """
    查询技能在时间范围内的演变
    
    - **start_year**: 起始年份
    - **end_year**: 结束年份
    """
    service = get_query_service()
    evolution = service.get_temporal_skill_evolution(
        request.start_year, request.end_year, limit=request.limit
    )
    return success_response(
        data={
            "start_year": request.start_year,
            "end_year": request.end_year,
            "skill_evolution": evolution,
        }
    )


@app.get("/skills/new/{year}", tags=["时序分析"], summary="查询年度新技能")
def get_new_skills(
    year: int = Path(..., ge=2021, le=2030, description="目标年份"),
):
    """
    查询某年首次出现的新技能
    
    - **year**: 目标年份
    """
    service = get_query_service()
    new_skills = service.get_new_skills_by_year(year)
    return success_response(
        data={
            "year": year,
            "new_skills": new_skills,
        }
    )


# ==================== 第九部分：AI关键词接口 ====================

@app.get("/keyword/{keyword}/jobs", tags=["AI关键词"], summary="查询关键词对应岗位")
def get_keyword_jobs(
    keyword: KeywordPath,
    limit: int = Query(100, ge=1, le=500, description="返回数量"),
):
    """
    查询属于某个AI关键词赛道的岗位
    
    - **keyword**: AI关键词
    - **limit**: 返回数量
    """
    service = get_query_service()
    jobs = service.get_jobs_by_keyword(keyword, limit=limit)
    return success_response(
        data={
            "keyword": keyword,
            "jobs": jobs,
            "job_count": len(jobs),
        }
    )


@app.get("/keyword/{keyword}/trend", tags=["AI关键词"], summary="查询关键词热度趋势")
def get_keyword_trend(
    keyword: KeywordPath,
):
    """
    查询AI关键词赛道热度趋势
    
    - **keyword**: AI关键词
    """
    service = get_query_service()
    trend = service.get_keyword_trend(keyword)
    return success_response(
        data={
            "keyword": keyword,
            "trend": trend,
        }
    )


# ==================== 第十部分：综合查询接口 ====================

@app.get("/graph/stats", tags=["综合查询"], summary="查询图谱统计")
def get_graph_stats():
    """查询知识图谱整体统计信息"""
    service = get_query_service()
    stats = service.get_graph_statistics()
    return success_response(data=stats)


@app.get("/yearly/{year}/summary", tags=["综合查询"], summary="查询年度综合统计")
def get_yearly_summary(
    year: int = Path(..., ge=2020, le=2030, description="发布年份"),
):
    """
    查询某年度综合统计摘要
    
    - **year**: 发布年份
    """
    service = get_query_service()
    summary = service.get_yearly_summary(year)
    return success_response(
        data={
            "year": year,
            "summary": summary,
        }
    )


@app.get("/search", tags=["综合查询"], summary="全文搜索")
def search(
    keyword: SearchQuery,
    limit: int = Query(50, ge=1, le=200, description="返回数量"),
):
    """
    全文搜索岗位（匹配岗位名称、企业名称、技能名称）
    
    - **keyword**: 搜索关键词
    - **limit**: 返回数量
    """
    service = get_query_service()
    results = service.search(keyword, limit=limit)
    return success_response(
        data={
            "keyword": keyword,
            "results": results,
            "count": len(results),
        }
    )


@app.get("/yearly/{year}/report", tags=["综合查询"], summary="查询年度综合报告")
def get_yearly_report(
    year: int = Path(..., ge=2020, le=2030, description="发布年份"),
):
    """
    获取年度综合分析报告
    
    - **year**: 发布年份
    """
    service = get_query_service()
    report = service.get_yearly_report(year)
    return success_response(
        data={
            "year": year,
            "report": report,
        }
    )


@app.get("/job/{job_name}/analysis", tags=["综合查询"], summary="查询岗位综合分析")
def get_job_comprehensive_analysis(
    job_name: JobPath,
):
    """
    获取岗位综合分析（技能、薪资、企业、地点）
    
    - **job_name**: 岗位名称
    """
    service = get_query_service()
    analysis = service.get_comprehensive_job_analysis(job_name)
    return success_response(data=analysis)


@app.get("/skill/{skill_name}/analysis", tags=["综合查询"], summary="查询技能综合分析")
def get_skill_comprehensive_analysis(
    skill_name: SkillPath,
):
    """
    获取技能综合分析（趋势、薪资、城市分布、共现）
    
    - **skill_name**: 技能名称
    """
    service = get_query_service()
    analysis = service.get_comprehensive_skill_analysis(skill_name)
    return success_response(data=analysis)


# ==================== 自定义OpenAPI文档 ====================

def custom_openapi():
    """自定义OpenAPI文档"""
    if app.openapi_schema:
        return app.openapi_schema
    
    openapi_schema = get_openapi(
        title=config.APP_TITLE,
        version=config.APP_VERSION,
        description=config.APP_DESCRIPTION,
        routes=app.routes,
    )
    
    # 添加自定义扩展
    openapi_schema["info"]["x-logo"] = {
        "url": "https://fastapi.tiangolo.com/img/logo-margin/logo-teal.png"
    }
    
    app.openapi_schema = openapi_schema
    return app.openapi_schema


app.openapi = custom_openapi


# ==================== 启动入口 ====================

if __name__ == "__main__":
    import uvicorn
    
    print("=" * 60)
    print(f"启动 {config.APP_TITLE} v{config.APP_VERSION}")
    print("=" * 60)
    print(f"API文档: http://localhost:8000/docs")
    print(f"ReDoc文档: http://localhost:8000/redoc")
    print(f"OpenAPI规范: http://localhost:8000/openapi.json")
    print("-" * 60)
    
    uvicorn.run(
        "api.app:app",
        host="0.0.0.0",
        port=8000,
        reload=True,
        log_level="info",
    )
