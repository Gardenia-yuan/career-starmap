# 职海星图（Job Constellation）— 多源 JD 数据采集层

本仓库实现七层业务架构的第一层，并提供前四层统一 Multi-Agent 契约。当前完整可运行的是 `DataAcquisitionAgent`；清洗可信度、能力抽取和岗位演化 Agent 会明确返回 `not_implemented`，不会伪造结果。本层不调用任何 LLM。

## 架构与边界

```mermaid
flowchart LR
 A[多源数据] --> B[清洗与可信度] --> C[岗位与能力抽取] --> D[岗位发现与演化] --> E[能力知识图谱] --> F[简历解析与匹配] --> G[展示与学习路径]
```

```mermaid
flowchart TB
 S[SystemSupervisorAgent] --> A[DataAcquisitionAgent 已实现]
 S --> B[CleaningTrustAgentStub]
 S --> C[JobSkillExtractionAgentStub]
 S --> D[JobEvolutionAgentStub]
```

本层只负责公开/授权来源的发现、获取、原始保存、浅层映射、采集校验、技术去重、版本、检查点、批次、死信和可靠事件。第二层只需认识 `RawJDCandidate` 与事件协议，不需知道网站 DOM；语义分段、技能抽取、岗位标准化、可信度评分、跨来源相似度和知识图谱均不在此层。

```mermaid
flowchart LR
 A[DataAcquisitionAgent] --> R[Adapter Registry]
 A --> C[CollectionService]
 C --> F[Fetcher]
 C --> O[ObjectStorage]
 C --> V[Validator]
 C --> P[VersioningService]
 P --> DB[(PostgreSQL)]
```

```mermaid
sequenceDiagram
 Adapter->>Fetcher: FetchRequest
 Fetcher-->>Storage: 原始 bytes
 Storage-->>Adapter: raw_payload_uri
 Adapter->>Validator: RawJDCandidate
 Validator->>Database: 候选数据
```

```mermaid
flowchart TD
 I{identity_hash 已存在?} -->|否| C[创建岗位 + version 1]
 I -->|是| H{content_hash 相同?}
 H -->|是| D[更新 last_seen，duplicate]
 H -->|否| U[创建不可变新版本]
 C --> E[同事务写 Outbox]
 U --> E
```

```mermaid
sequenceDiagram
 Versioning->>PostgreSQL: version + outbox，同事务
 Publisher->>Redis Streams: XADD jd.raw.events
Redis Streams-->>Cleaning Group: cleaning-trust-group
Cleaning Group-->>Root Consumer: 按版本 ID 读取并清洗
Root Consumer->>Redis Streams: 持久化成功后 XACK
Publisher->>PostgreSQL: 标记 published
```

```mermaid
flowchart LR
 B[run_source_batch] --> D[discover_source_targets]
 D --> T[fetch_and_process_target × N]
 T --> F[finalize_batch]
 P[publish_outbox_events 每分钟] --> R[(Redis Streams)]
```

```mermaid
flowchart TB
 API[FastAPI] --> PG[(PostgreSQL 16)]
 W[Celery Worker + Playwright] --> PG
 W --> M[(MinIO)]
 API --> R[(Redis)]
 W --> R
 BEAT[Celery Beat] --> R
```

## 技术栈与数据流

Python 3.12+、FastAPI、Pydantic v2、SQLAlchemy Async、PostgreSQL、Alembic、Redis Streams、Celery、MinIO/S3、httpx、Scrapling、BeautifulSoup、Playwright、LangGraph、pytest、Ruff、mypy、uv。

确定性数据流为：来源 → Agent → Adapter.discover → Fetcher → 原始对象存储 → Adapter.transform → `RawJDCandidate` → 采集校验 → identity/content hash → 版本事务与 Outbox → Redis Stream。消息只携带 ID、事件类型、Schema 版本和少量元数据，不携带完整 HTML/JSON。

## 本地启动

```bash
cp .env.example .env
# 本地无基础设施时，将 DATABASE_URL 改为 sqlite+aiosqlite:///./jd_source_hub.db，OBJECT_STORAGE_BACKEND 改为 local
uv sync --all-groups --extra scrapling
uv run alembic upgrade head
uv run uvicorn app.main:app --reload
```

API 文档位于 `http://localhost:8000/docs`。生产式一键启动：

```bash
cp .env.example .env
docker compose up --build
```

Docker API 启动时执行 migration，MinIO init 容器幂等创建 `raw-data` bucket。环境变量全集见 `.env.example`；密钥是 `SecretStr`，不要提交 `.env`。

仓库根 `full` Compose 还会运行 `scripts/seed_sources.py` 和外部
`cleaning-worker`。只有根 `.env` 中 `CAREER_ENABLE_PUBLIC_SOURCES=true` 时，内置的 5 个
公开来源才会启用；Celery Beat 每分钟检查到期来源，每个来源默认 24 小时执行一次。

## 迁移、种子、Demo 与测试

```bash
uv run alembic upgrade head
uv run python scripts/seed_sources.py
uv run python scripts/run_demo_collection.py
uv run pytest -m "not live" -q
uv run pytest -m "not live" --cov=app --cov-report=term-missing
uv run ruff check . && uv run ruff format --check .
uv run mypy app
```

离线 Demo 依次演示 `created → duplicate → updated`、完整版本历史、Outbox 和内存实现的 Redis Stream 兼容消息，不访问招聘网站。真实 smoke test 只在 `RUN_LIVE_SOURCE_TESTS=true` 或 `RUN_LIVE_BOSS_TESTS=true` 时启用。

## 扩展来源

普通来源实现 `SourceAdapter.discover/build_fetch_request/transform` 后注册到 `AdapterRegistry` 或 factory；通用 HTTP 请求必须留在 Fetcher。YAML HTML 来源复制 `configs/sources/example_company.yaml`，填写公开列表页、备用选择器、分页与移除 DOM 配置，配置由 Pydantic 校验。`fetcher_type: scrapling` 会使用 Scrapling 静态抓取，但项目包装层固定关闭 stealth headers 和浏览器指纹模拟，使用可识别 User-Agent、`safe` 重定向、robots.txt、频率/并发/响应大小限制；遇到登录、验证码、401/403 立即停止。

15 类候选来源、数据用途和接入状态集中在 `configs/source_catalog.yaml`。其中只有 `data_kind: jd` 会进入 JD 清洗；职业标准进入词典基线，论文/GitHub/版本记录进入趋势分析，课程和认证进入学习路径，不能把它们混成招聘 JD。Greenhouse/Lever 优先使用公开 API；Sitemap、JSON-LD 和经逐站审查的公开 HTML 才使用 Scrapling。商业招聘平台默认标记为 `authorization_required`，不会由种子脚本启用。

内置公开种子包括 Figure AI Greenhouse、RIVR/Field AI/Burro Lever API 和 Shield AI
Scrapling HTML。它们都有标题范围过滤、单次目标上限、低并发和频率限制，并默认关闭。
种子只是可运行起点，不代表已经覆盖国内主流平台，也不能据此宣称拥有万级 JD。

采集候选接入根清洗模块可调用统一平台 `POST /api/v1/sources/normalize`，或在仓库根目录执行：

```bash
uv run python scripts/normalize_source_hub_export.py \
  data/runtime/source_hub/candidates.jsonl \
  data/processed/source_hub/normalized_jds.jsonl \
  --rejected data/processed/source_hub/rejected.jsonl
```

该桥接层只做字段转换、四领域范围过滤和血缘附加，继续调用原有岗位、技能、职责和场景标准化方法，不重写核心算法。

候选模型示例：

```json
{"schema_version":"1.0","source_name":"example","source_type":"html","source_job_id":"42","source_url":"https://example.test/jobs/42","fetched_at":"2026-07-24T00:00:00Z","fetch_batch_id":"batch_x","adapter_version":"1.0","fetch_status":"success","title_raw":"Backend Engineer","full_text":"raw public description","raw_payload_uri":"s3://raw-data/raw-data/example/.../payload.html","identity_hash":"sha256...","content_hash":"sha256..."}
```

Agent 任务与结果：

```json
{"task_id":"task_x","agent_name":"DataAcquisitionAgent","action":"collect_source","parameters":{"source_id":"src_x"},"created_at":"2026-07-24T00:00:00Z"}
```

```json
{"task_id":"task_x","agent_name":"DataAcquisitionAgent","status":"queued","result":{"source_id":"src_x"},"errors":[]}
```

Outbox/Stream 事件：

```json
{"event_id":"evt_x","event_type":"raw_job.created","raw_jd_id":"version_x","raw_job_id":"job_x","source_name":"example","schema_version":"1.0","fetched_at":"2026-07-24T00:00:00Z"}
```

Redis 字段包含 `outbox_event_id` 作为消费者幂等键。只有成功 XADD 后才标记 published；数据库更新失败可重复发布。duplicate 不产生 created/updated/cleaning 事件。原始内容按 `raw-data/{source}/{yyyy}/{mm}/{dd}/{batch}/{sha256}.{ext}` 保存，并附 content-type、大小和 SHA-256 元数据。

## 错误、限制与合规

网络超时/5xx 可有限重试，429 使用 `Retry-After`；401/403、登录、验证码和访问拒绝会结构化终止，不绕过。来源有频率、并发、超时、大小和锁限制。BOSS Adapter 默认禁用，仅处理公开页面，不登录、不沟通、不采集招聘者个人信息、不反检测。

只采集公开可访问或用户合法授权内容，必须尊重 robots.txt、服务条款与法律。禁止验证码绕过、访问控制绕过、账号池、凭据提取或个人信息采集。当前限制：本服务内部 Cleaning/Extraction/Evolution Agent 仍是契约桩；根项目已提供 `cleaning-trust-group` 消费者，但跨年演化仍是离线流程；更多真实来源需逐站配置；生产数据保留/备份/告警策略由部署方确认；根消费者的 SQLite 适合单机开发与比赛演示，不是分布式数据仓库。

更多内容见 [架构](docs/architecture.md)、[Adapter](docs/adapters.md)、[版本](docs/versioning.md)、[部署](docs/deployment.md)、[合规](docs/compliance.md) 与 [API](docs/api.md)。
