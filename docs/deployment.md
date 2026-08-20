# 部署与运行指南

根目录提供两种 Docker Compose 运行方式：默认只启动统一平台，`full` profile 额外启动采集
基础设施和知识图谱。统一平台镜像包含七层闭环所需的轻量离线 RAG 路径；完整 RAG CLI 仍可独立运行。

> 本轮模块同步校验状态：根平台与三个服务的测试已在隔离导入上下文通过；本地 FastAPI
> 入口在 `127.0.0.1:8080` 完成桌面和移动浏览器 QA。该结果不覆盖 `full` 外部服务、真实
> LLM/Embedding/MinerU、Neo4j 往返或公网部署；这些运行时仍须在目标机器执行本文健康检查。

## 1. 运行模式

| 模式 | 启动内容 | 适用场景 |
|---|---|---|
| 本地离线 | 根 Python 环境、系统 Demo 或平台 API | 接口联调、简历匹配、学习路径和单元测试 |
| 默认 Compose | `platform-api` | 一条命令展示统一平台和离线七层闭环，端口 `8080` |
| Compose `full` | 平台、Neo4j、知识图谱 API、Source Hub API/worker/scheduler、自动清洗消费者、PostgreSQL、Redis、MinIO/建桶任务 | 本地持续采集与全组件联调 |
| 独立 RAG | `services/rag-job-definition` 的 CLI | 需要完整混合检索/外部模型时从招聘 CSV 生成带证据的岗位定义 |

`full` 表示进程和基础设施齐全，不表示已有采集来源、规范化 JD 或 Neo4j 图数据。

## 2. 前置条件

- 根 Python 项目：Python 3.12+、[`uv`](https://docs.astral.sh/uv/)；
- 容器运行：Docker Engine/Desktop 与 Docker Compose v2；
- 原生知识图谱 CSV：Git LFS 和足够磁盘空间；
- 独立 RAG：Python 3.13+ 和当前 CLI 所需的 Embedding 接口；建议使用它自己的 `uv` 环境，不与根 Python 3.12 环境混装。

所有命令除特别说明外都在仓库根目录执行。

## 3. 本地快速启动

安装根项目与测试依赖：

```bash
uv sync --extra test
```

先做可重复产物检查，再生成完整离线案例：

```bash
uv run python scripts/verify_artifacts.py
uv run python scripts/build_submission_evidence.py
uv run python scripts/export_competition_demo.py
```

`verify_artifacts.py` 只核对词典及 200 行 development 评测集的哈希/行数；它不验证 LFS
原始数据、模型效果或外部服务。后两条命令生成 600 条回归用例和一新一旧两个完整案例，
不访问外部服务，也不能替代独立盲测。

运行测试和覆盖率：

```bash
make test
make coverage
```

本机仅访问时，建议只绑定回环地址：

```bash
uv run uvicorn src.platform.api:app --host 127.0.0.1 --port 8080
```

打开：

- 平台仪表盘：`http://localhost:8080/`
- 平台 API 文档：`http://localhost:8080/docs`
- 健康端点：`http://localhost:8080/health`

根 Python 应用不会自动读取根 `.env`；本地覆盖配置时应在启动进程的环境中显式设置变量。Docker Compose 则会自动读取根 `.env`。

### 3.1 同步能力与本地回退

当前 `8080` 入口承载从以下固定来源提交迁入的能力：

- `candidate-main-pipeline-v1@686350c`：证据治理、语义发现和既有岗位能力更新；
- `feat/rag-module@c1ac0c4`：JSON/Markdown 简历、来源对齐、技能依赖和阶段化学习路径。

二者是源码溯源点，不是部署依赖或分支合并结果。旧 `app/` 后端和 Streamlit 页面不作为
部署入口。

| 可选能力缺失 | 已验证的本地行为 |
|---|---|
| 外部 LLM / 语义 Embedding | 候选语义使用结构规则和无状态字符 n-gram，保留请求内审计轨迹 |
| 学习路径完整 Embedding | 对完整路径采用确定性的拓扑/阶段分组，不用部分向量产生混合阶段 |
| 依赖、说明或资源目录 | 返回稳定的空边界或已有字段，不因可选资产缺失而中断诊断 |
| MinerU（且 `CAREER_MINERU_REQUIRED=false`） | PDF/DOCX 回退内置解析器；必需模式仍返回明确错误 |

JSON 简历可携带 `raw_text` 做来源一致性检查，但原文只存在于该次请求中，不进入
`resume_profile`、图谱、运行记录或审核数据库。不要把请求日志、中间件抓包或外部代理
配置成持久化简历正文。

### 3.2 测试隔离与浏览器验收

根 `pyproject.toml` 已把无参数 pytest 限定为根 `tests/`，并排除 `.git`、`.venv`、
`.worktrees`、`career-starmap-agent-jd-data-acquisition` 与 `services`。不要删除同名模块来
规避导入冲突；根平台和服务应分别运行：

```bash
.venv/bin/pytest tests -q
```

```bash
cd services/jd-source-hub
uv sync --locked --all-groups
.venv/bin/pytest tests -q
cd ../..
```

```bash
cd services/rag-job-definition
PYTHONPATH=. ../../.venv/bin/pytest tests -q
cd ../..
```

```bash
cd services/knowledge-graph
PYTHONPATH=. ../../.venv/bin/pytest tests -q
cd ../..
```

本轮浏览器验收在 `1586×992` 和 `390×844` 执行 JSON 简历导入、诊断、阶段分组、技能
依赖和四个工作区导航。桌面使用 SVG 依赖图，移动端使用同一响应的可读 DOM 列表；两种
尺寸均无横向溢出，控制台/页面异常为零。此项只验证本地 Chrome 路径，不等于多浏览器、
外部服务或生产安全验收。

## 4. Docker Compose

### 4.1 环境文件

为本地 Compose 创建未跟踪的配置：

```bash
cp .env.example .env
```

提交前确认 `.env` 仍被 Git 忽略。示例密码只用于单机开发；在局域网、答辩网络或云主机上启动前，至少更换 Neo4j 和 MinIO 密钥。

静态校验：

```bash
docker compose config --quiet
docker compose --profile full config --quiet
```

### 4.2 只启动统一平台

```bash
docker compose up --build platform-api
```

平台镜像包含根 Python 包、前端静态页、词典目录和 RAG 服务的轻量 Python 包；不包含三个
完整服务运行时、原始 CSV、脚本、评测数据、模型、向量库或外部密钥。

### 4.3 启动 `full` profile

如需启用内置公开来源，先在 `.env` 中设置：

```dotenv
CAREER_ENABLE_PUBLIC_SOURCES=true
```

默认 `false`，表示只注册来源定义而不访问公网。

```bash
docker compose --profile full up --build -d
docker compose --profile full ps
```

`full` profile 会：

- 等待 Neo4j 能通过 `cypher-shell` 执行查询后启动图谱 API；
- 等待 PostgreSQL、Redis 和 MinIO 健康；
- 由一次性 `minio-init` 幂等创建 `${MINIO_BUCKET:-raw-data}`；
- 启动 Source Hub 前执行 Alembic migration 并幂等种入来源定义；
- 启动 Celery worker 与 beat scheduler，每分钟检查哪些来源到期；
- 启动 `cleaning-worker`，消费 Redis `cleaning.requested`，调用根项目既有清洗/抽取方法，
  将结果幂等保存到共享 SQLite。

当 `CAREER_ENABLE_PUBLIC_SOURCES=true` 时，5 个内置来源按 24 小时周期增量采集；否则只可
在页面/API 手工启用。跨年岗位发现与 RAG 由“七层闭环”显式触发；Neo4j 只有在审核批准并
点击发布后写入，不会由采集消费者自动升级候选事实。

### 4.4 健康检查

```bash
curl -fsS http://localhost:8080/health
curl -fsS http://localhost:8002/health/live
curl -fsS http://localhost:8002/health/ready
curl -fsS http://localhost:8001/health
curl -fsS http://localhost:8080/api/v1/sources/pipeline/status
docker compose --profile full ps
```

判断标准：

- Source Hub `/health/ready` 必须同时显示 PostgreSQL、Redis、对象存储就绪；
- 知识图谱 `/health` 的 JSON 应显示数据库已连接，HTTP 200 本身不足以排除 `degraded`；
- 平台 `/health` 不探测下游网络，只能证明平台自身可响应。
- 管道状态中的 `source_hub.reachable=true` 表示采集 API 可达；`normalized_store.consumers`
  中应出现状态为 `idle` 或 `running` 的消费者心跳。

排错日志：

```bash
docker compose --profile full logs -f platform-api jd-source-hub jd-worker jd-scheduler cleaning-worker
```

停止容器并保留数据卷：

```bash
docker compose --profile full down
```

`docker compose --profile full down -v` 会删除 Neo4j、PostgreSQL、Redis、MinIO、审核库和原始数据卷，只能在确认无需恢复时使用。

## 5. `full` profile 的端口和持久化

| 组件 | 宿主入口 | 持久化卷 |
|---|---|---|
| 统一平台 | `8080` | `platform-runtime`（审核库、规范化 JD、消费事件和心跳） |
| 知识图谱 API | `8001` | 通过 Neo4j 持久化 |
| Neo4j Browser / Bolt | `7474` / `7687` | `neo4j-data` |
| Source Hub API | `8002` | PostgreSQL、MinIO/`raw-data` |
| MinIO S3 / Console | `9000` / `9001` | `minio-data` |
| PostgreSQL、Redis | 仅容器网络 | `postgres-data`、`redis-data` |
| worker、scheduler、cleaning-worker、minio-init | 无宿主端口 | 使用上述共享卷/服务 |

知识图谱仪表盘位于 `http://localhost:8001/dashboard`，Source Hub API 文档位于 `http://localhost:8002/docs`，Neo4j Browser 位于 `http://localhost:7474`，MinIO Console 位于 `http://localhost:9001`。

## 6. 数据初始化与图谱导入

### 6.1 Git LFS 原始 CSV

`services/knowledge-graph/.gitattributes` 将 `data/raw/*.csv` 交给 Git LFS。普通 `git clone` 后若看到约百字节的文本文件，实际只是指针，不是数据集。

```bash
git lfs install
git lfs pull --include="services/knowledge-graph/data/raw/*.csv"
git lfs ls-files
head -n 1 services/knowledge-graph/data/raw/2026_ai_jobs.csv
```

如果最后一条命令仍输出 `version https://git-lfs.github.com/spec/v1`，说明 LFS 没有拉取成功。应先解决权限、网络或磁盘空间问题，再构建知识图谱镜像；Docker 不会把 LFS 指针自动还原成 CSV。

仅启动空图谱 API 不依赖这些 CSV；运行原生 2020–2026 CSV 构建流程时必须先完成 LFS 拉取，并在拉取后重新构建 `knowledge-graph-api` 镜像。

### 6.2 导入统一 `graph_payload`

仓库级导出脚本可合并规范化 JD JSONL、RAG 岗位定义和能力变化。三个输入至少提供一个：

```bash
uv run python scripts/export_graph_payload.py \
  --normalized-jsonl path/to/normalized_jd.jsonl \
  --job-definition path/to/job_definition.json \
  --ability-changes path/to/ability_changes.json \
  --output outputs/graph_payload.json
```

该命令只生成 JSON，不写 Neo4j。`full` profile 启动后，可把 payload 复制进图谱容器并调用受控导入器：

```bash
docker compose --profile full cp outputs/graph_payload.json knowledge-graph-api:/tmp/graph_payload.json
docker compose --profile full exec knowledge-graph-api sh -lc \
  'python integration_import.py /tmp/graph_payload.json --uri "$NEO4J_URI" --username "$NEO4J_USERNAME" --password "$NEO4J_PASSWORD" --database "$NEO4J_DATABASE"'
```

导入器仅接受允许列表中的节点标签和关系类型，并用 `integration_key` 做 `MERGE`。它不会清空已有图；导入前仍应备份重要数据库并检查 payload。

### 6.3 使用知识图谱原生 CSV 构建器

先完成 LFS 拉取并重建镜像，然后在运行中的图谱容器内执行：

```bash
docker compose --profile full build knowledge-graph-api
docker compose --profile full up -d knowledge-graph-api
docker compose --profile full exec knowledge-graph-api sh -lc \
  'python main.py --mode build --data-dir data/raw --uri "$NEO4J_URI" --username "$NEO4J_USERNAME" --password "$NEO4J_PASSWORD" --database "$NEO4J_DATABASE"'
```

原生构建器使用知识图谱分支已有的清洗、实体映射、关系抽取和批量写入逻辑。大数据运行前先备份 Neo4j，并确认未传入 `--clear-db`；该参数会扩大写入影响范围。

## 7. 独立运行岗位定义 RAG

RAG 的 `pyproject.toml` 要求 Python 3.13+，依赖较重，建议在服务目录单独同步：

```bash
cd services/rag-job-definition
uv sync
uv run python -m rag.run_rag --help
uv run python -m rag.run_rag \
  --input path/to/jobs.csv \
  --requirement "目标岗位要求描述" \
  --role-name "目标岗位名称" \
  --max-rows 5000 \
  --output data/job_definition.json \
  --skills-csv data/skill_evidence.csv
```

当前 CLI 即使不传 `--use-llm`，也会初始化 `ChromaRetriever`，因此必须设置 `EMBEDDING_API_BASE` 与 `EMBEDDING_API_KEY`；此模式只表示不调用岗位定义生成 LLM，并非完全离线。库调用和单元测试可以向 `EvidenceStore` 注入本地 retriever，但当前 CLI 没有暴露这个选项。

启用 `--use-llm` 前，还要按当前实现设置 `MODELSCOPE_BASE_URL` 与 `MODELSCOPE_API_KEY`。可选重排模型路径使用 `BGE_RERANKER_MODEL`。这些变量属于 RAG 的独立环境，不应加入根 `.env.example` 或提交到仓库。

启用远程模型或嵌入接口时，选中的 JD 文本/片段可能发送到外部服务。部署方必须确认数据授权、服务商条款和跨境/留存要求；不要把简历原文接入该流程。

## 8. 环境变量

### 8.1 根平台与 Compose

| 变量 | 当前用途 | 本地默认/说明 |
|---|---|---|
| `CAREER_DICTIONARY_VERSION` | 平台解析使用的词典版本 | `production`；必须是 registry 中存在的版本 |
| `CAREER_CORS_ORIGINS` | 平台允许的浏览器来源，逗号分隔 | `http://localhost:8080`；CORS 不是身份认证 |
| `CAREER_REVIEW_DB` | 非容器运行时的 SQLite 审核库路径 | Compose 内固定为 `/data/runtime/reviews.db` |
| `CAREER_PIPELINE_RUN_DB` | 七层运行记录 SQLite | Compose 内固定为 `/data/runtime/pipeline_runs.db` |
| `CAREER_GRAPH_DB` | 已发布本地图谱 SQLite | Compose 内固定为 `/data/runtime/published_graph.db` |
| `CAREER_ENABLE_PUBLIC_SOURCES` | 是否在启动时启用 5 个内置公开来源 | 默认 `false`；联网持续采集需显式设为 `true` |
| `CAREER_NORMALIZED_JD_DB` | 规范化 JD、消费事件状态和消费者心跳 | Compose 内固定为 `/data/runtime/normalized_jds.db` |
| `CAREER_SOURCE_HUB_URL` | 平台/消费者访问采集 API 的地址 | Compose 内为 `http://jd-source-hub:8000` |
| `CAREER_SOURCE_STREAM` | Source Hub 与消费者共享的 Redis Stream | 默认 `jd.raw.events` |
| `CAREER_CLEANING_GROUP` | Redis 消费者组 | 默认 `cleaning-trust-group` |
| `CAREER_CLEANING_MAX_ATTEMPTS` | 单个清洗事件最大尝试次数 | 默认 `5`；达到后记录死信并 ACK |
| `CAREER_MINERU_API_URL` | 可选 MinerU PDF/DOCX 解析服务 | 空值禁用；优先使用本地或私有服务 |
| `CAREER_KG_API_URL` | 审核发布同步的知识图谱 API | `full` 内为 `http://knowledge-graph-api:8000` |
| `CAREER_GRAPH_IMPORT_TOKEN` | 图谱导入共享令牌 | 平台与知识图谱服务必须一致 |
| `CAREER_MINERU_BACKEND` | MinerU 解析后端 | 默认 `pipeline` |
| `CAREER_MINERU_EFFORT` | Hybrid 解析强度 | 默认 `medium` |
| `CAREER_MINERU_TIMEOUT_SECONDS` | 单文件请求超时 | 默认 `120` 秒 |
| `CAREER_MINERU_REQUIRED` | MinerU 失败时是否禁止回退 | 默认 `false` |
| `CAREER_MINERU_ALLOW_REMOTE` | 是否允许向公网 MinerU 主机发送简历 | 默认 `false`；启用前必须完成隐私审查 |
| `CAREER_NEO4J_PASSWORD` | Neo4j 与图谱 API 的共享密码 | 示例值只适合本地 |
| `MINIO_ACCESS_KEY` | MinIO 用户名与 Source Hub 访问键 | 示例值只适合本地 |
| `MINIO_SECRET_KEY` | MinIO 密钥 | 示例值只适合本地 |
| `MINIO_BUCKET` | Source Hub bucket 与 init 目标 | 可选，Compose 默认 `raw-data` |

`DATABASE_URL`、`REDIS_URL`、Celery 和 Neo4j 连接变量由根 Compose 注入容器。根 Compose 中 PostgreSQL 口令目前是固定的开发值，且多个管理端口直接发布到宿主机，因此 `full` profile 是本地联调配置，不是可直接暴露到互联网的生产模板。

### 8.2 RAG 可选变量

| 变量 | 用途 |
|---|---|
| `MODELSCOPE_BASE_URL` / `MODELSCOPE_API_KEY` | `--use-llm` 的岗位定义与验证模型 |
| `EMBEDDING_API_BASE` / `EMBEDDING_API_KEY` | 向量检索或语义验证接口 |
| `BGE_RERANKER_MODEL` | 本地 BGE 重排模型路径 |
| `BGE_RERANKER_USE_FP16` | 是否使用 FP16，默认 `false` |
| `RAG_DEBUG_LOG_DIR` | 可选调试输出目录；可能包含证据片段 |

密钥必须通过本地 `.env`、部署平台 Secret 或进程环境注入；不得写进代码、日志、截图、评测产物或 Git 历史。

## 9. 隐私与安全边界

- Source Hub 只允许采集公开可访问或已获合法授权的数据。遇到登录、验证码、401/403 或访问控制必须停止，不能绕过。
- 原始 JD/HTML 存入 MinIO 和持久卷，PostgreSQL 保存索引与版本。部署前应明确保留期限、备份、删除和访问审计策略。
- 简历上传限制为 10 MB；PDF 最多 50 页，DOCX 解压上限 30 MB。解析器不主动持久化原文，但请求内容会进入进程内存。
- 配置 `CAREER_MINERU_API_URL` 后，完整 PDF/DOCX 会发送给该 MinerU 实例。平台默认
  禁止公网地址、环境代理和 HTTP 重定向，并在失败时回退；每个平台进程最多并发 4 个
  文件解析，排队超时返回 429，解析墙钟超时返回 504。MinerU 同步 API 默认仍会把任务输出保留 24 小时，部署方须隔离输出目录并
  设置其 retention/cleanup 环境变量。详见 [`integrations/mineru.md`](integrations/mineru.md)。
- 返回证据会遮盖常见邮箱、中国大陆手机号和身份证号，但这不是完整 DLP。姓名、地址、项目机密等仍可能出现在输入或未覆盖字段。
- `profile_id` 是规范化简历文本的确定性哈希前缀，仍具有可关联性，应按个人数据处理，避免写日志或跨场景复用。
- 审核 API 可以保存任意 JSON；禁止把简历原文、身份证、联系方式或模型 API Key 放入 review payload。
- 当前平台、Source Hub 和知识图谱 API 没有统一认证、租户隔离或 TLS。只应绑定回环/受信任内网，正式部署需在反向代理或 API Gateway 层增加 HTTPS、认证、授权、限流和审计。
- CORS 仅限制浏览器跨域请求，不能阻止 curl、脚本或同网段直接访问。
- Docker 卷会在容器停止后保留；销毁、迁移或提交机器前应按数据分级安全清理。

## 10. 常见问题

| 现象 | 检查项 |
|---|---|
| Source Hub `/health/ready` 返回 503 | 查看 `minio-init`、PostgreSQL、Redis 日志，确认 bucket 名和密钥一致 |
| 数据管道一直显示“等待消费者” | 查看 `cleaning-worker` 日志；确认 Stream、消费者组和共享 SQLite 路径与 Compose 一致 |
| 来源已启用但没有数据 | 先点“立即运行”，再查看 `jd-worker`；标题不在四领域范围、robots/访问拒绝或重复版本都可能使规范化数量不增长 |
| `retrying` 持续增加 | Source Hub 读取或清洗失败；查看消费者日志中的错误类型，修复后 pending 消息会被自动认领重试 |
| 出现 `dead_letter` | 已达到最大清洗尝试次数；修复原因后调用 `/api/v1/sources/reprocess` 为原始版本生成新事件 |
| 图谱 `/health` 为 `degraded` | 确认 Neo4j healthcheck、URI、用户名/密码和数据库名；再看图谱 API 日志 |
| 图谱 API 正常但查询为空 | API 启动不会自动建图；执行统一 payload 导入或原生 CSV 构建 |
| CSV 只有百余字节 | Git LFS 未拉取；检查首行是否为 LFS pointer |
| 平台 `/health` 正常但下游不可用 | 平台健康检查不覆盖下游，分别请求 `8001` 和 `8002` 的健康端点 |
| 返回 `增强解析不可用，已回退到内置解析器` | 检查 MinerU `/health`、`CAREER_MINERU_API_URL`、网络和超时；未设 `REQUIRED=true` 时业务仍可继续 |
| RAG 依赖、Embedding 或模型加载失败 | 使用独立 Python 3.13+ 环境；先确认 Embedding 变量，再检查可选 LLM/重排变量和外部服务授权 |

七层代码、契约和运行边界见 [`docs/architecture/INTEGRATED_SYSTEM.md`](architecture/INTEGRATED_SYSTEM.md)。
