# 职海星图 Career StarMap

面向挑战杯题目 XH-202621“多源异构数据驱动岗位和能力图谱构建与动态演化分析”的研究与演示系统。

仓库已把多源采集、清洗与抽取、新岗位发现、既有岗位能力演化、证据约束 RAG、
Neo4j 知识图谱、简历解析、人岗匹配和学习路径等模块整合到同一主线。集成保留各模块
既有的核心方法，新增内容主要是版本化契约、ID 血缘、状态门禁、服务适配器和统一演示页。

## JD 解析候选主流程（2026-08-08）

`candidate-main-pipeline-v1` 的最新工程资产已汇入主线，当前工程候选入口升级为
`main_pipeline_candidate_v2`，但仍不替代 `production` / `formal` 当前指向的
`v3_frozen`。V2 提供两条通道：`precision` 用于 200 条回归集和小样本高精度解析，
`batch-local` 用于数十万 JD 的确定性规则、词典、本地 BGE 与证据门控处理，不调用外部 LLM。

V2 字典位于 `data/dictionaries/versions/main_pipeline_candidate_v2/`，包含 126 个标准岗位、
5,897 个标准技能、49 类场景及默认关闭的 213 类职责兼容资产。已揭示的 200 条回归集参与过
规则和金标修正，因此相关指标只能作为回归证据，不能当作未知盲测成绩。配置与运行入口见
[`config/main_pipeline_candidate_v2.json`](config/main_pipeline_candidate_v2.json) 和
[`docs/project_docs/current/12_双通道端到端跑通指南.md`](docs/project_docs/current/12_双通道端到端跑通指南.md)。

## 简历匹配与学习路径模块

`feat/rag-module` 的 FastAPI 后端、Streamlit 页面、简历解析、人岗匹配、能力差距和学习路径
代码已汇入 `app/` 与 `frontend/`，并复用 `services/rag-job-definition/` 的 JD 证据库。默认可
使用规则解析与 ATS 降级路径；调用聊天模型、Embedding 或 MinerU 前，需要在本机 `.env`
配置对应服务，真实密钥不得提交。

```bash
uv sync --extra test
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000
# 另一个终端
uv run streamlit run frontend/main.py --server.address 127.0.0.1 --server.port 8501
```

后端文档位于 <http://127.0.0.1:8000/docs>，前端位于 <http://127.0.0.1:8501>。本地 Chroma
索引、上传简历和 SQLite 状态位于 `data/chroma_db/`、`data/resume_uploads/`、
`data/pjf_baseline.db`，均不会提交 Git。

> **当前定位**：七层已由统一编排器接成可重复闭环。统一页面可一键执行多源输入、清洗
> 与可信度、岗位能力抽取、新岗位发现、既有岗位演化、证据约束 RAG、技能级图谱、简历
> 匹配和学习路径，并自动创建两个待人工审核项。批准内容会幂等写入本地可审计图谱；使用
> `full` profile 时还会尝试同步写入 Neo4j。运行成功不等于独立盲测准确率已经达标。

## 可以直接演示什么

根平台提供四条本地闭环：

1. **七层一键闭环**：30 条离线双来源 JD → 清洗/可信度 → 抽取 → 新岗位与既有岗位变化
   → 岗位定义与图谱 → 简历匹配 → 学习路径 → 待审核项。
2. **求职者诊断**：简历文本或文件 → 结构化画像 → 人岗匹配 → 能力差距 → 学习路径。
3. **岗位全景图**：按技术栈、能力级别和关键词筛选，查看节点、关系、年份、证据和审核状态。
4. **人工复核与发布**：版本化审核 → 审计时间线 → 批准 → 本地图谱；`full` 模式可同步 Neo4j。

离线演示不访问招聘网站、大模型、Embedding、MinerU 或 Neo4j，因此可直接在答辩机器运行。
真实采集和 Neo4j 联调需启动 `full` profile；任何算法候选都不会绕过人工审核门禁。

## 当前完成度

这里把“有代码”“通过组件测试”和“完成生产验收”分开描述：

| 层 / 能力 | 实现状态 | 当前验证 | 明确边界 |
|---|---|---|---|
| 多源数据 | 已实现 | Source Hub 的 Adapter、Scrapling 合规抓取、15 类来源目录、5 个可选公开种子、版本、检查点、Outbox、Redis Streams、任务和死信；闭环另带 30 条离线双来源输入 | 公开种子数量仍小；受限商业平台仍需正式授权 |
| 采集到清洗 | 自动链路已实现 | `cleaning-worker` 消费 `cleaning.requested`，调用原有四领域过滤与标准化，按事件/原始版本幂等落库，失败重试后进入本地死信 | 已通过离线集成测试和 Compose 静态检查；干净机器长时间运行与故障恢复仍待验收 |
| 清洗与可信度 | 已实现 | 自动消费者复用生产词典；闭环聚合多源完整性、时效性、来源多样性、交叉印证和重复独立性 | 近重复、模板抄袭治理效果仍待独立量化 |
| 岗位与能力抽取 | 已实现 | 岗位、技能、职责、场景抽取和 200 条开发回归集；离线 RAG 已接入根 API/Compose | 当前开发集不是独立盲测；技能 F1 尚未达到题面 90% |
| 新岗位与能力演化 | 已实现 | 能力簇、三分类、证据约束完整定义、跨年画像、能力变化和历史遮罩均进入闭环 | 候选必须经人工复核，不能称为官方认定的新职业 |
| 岗位能力知识图谱 | 已实现 | 技术栈/级别筛选的交互图、本地幂等发布、受控 Neo4j 导入 API、审核门禁 | Neo4j 同步需 `full` profile；大 CSV 可能仍是 Git LFS pointer |
| 简历与人岗匹配 | 本地演示可用 | PDF、DOCX、TXT、Markdown、技能/学历/经验解析、多维匹配和回退逻辑有自动化测试 | 旧 `.doc` 不支持；MinerU 目前只有模拟 HTTP 测试；简历提取和匹配没有独立金标准 |
| 可视化、推荐与审核 | 已实现 | 七层进度、指标、新旧岗位结果、交互全景图、诊断、学习路径、审核、审计和发布均接入统一页 | 共享 Token 只是本地保护，不是生产身份系统 |

系统既支持“定时采集 → 自动清洗 → 持久化查询”，也支持通过统一 API/UI 显式触发后续
七层分析。发布必须人工批准；实时采集不会擅自把候选写成正式图谱。

## 七层架构

```mermaid
flowchart TD
    A[1 多源数据<br/>JD Source Hub] --> R[(Redis Streams)]
    R --> W[自动清洗消费者]
    W --> B[2 清洗与可信度]
    B --> C[3 岗位与能力抽取]
    C --> D[4 新岗位发现与能力演化]
    D --> Q[证据约束 RAG 岗位定义]
    Q --> E[5 岗位能力图谱]
    E --> L[(本地可审计图谱)]
    E -. full profile .-> N[(Neo4j)]
    E --> F[6 简历解析与人岗匹配]
    F --> G[7 可视化与学习路径]
    H[人工审核] --> P[正式发布]
    P --> L
    P -. full profile .-> N
```

闭环由用户显式触发并在数十毫秒级完成离线小样本分析；采集、审核和发布状态都持久化。
虚线表示 Neo4j 是可选外部运行时，不表示算法主线缺失。

跨模块使用四个版本化 JSON Schema：

- `normalized_jd.schema.json`：规范化 JD 与原始记录血缘；
- `job_definition.schema.json`：必备/加分能力、证据和审核状态；
- `graph_payload.schema.json`：受控节点和关系增量；
- `resume_profile.schema.json`：不包含简历原文的结构化画像。

统一血缘保留 `raw_job_id → raw_job_version_id → normalized_jd_id → evidence_id →
graph_job_key`。展示名可以变化，稳定 ID 和 evidence 才是追溯与幂等导入依据。完整架构
见 [`docs/architecture/INTEGRATED_SYSTEM.md`](docs/architecture/INTEGRATED_SYSTEM.md)。

## 快速开始

### 1. 本地轻量运行

要求 Python 3.12+ 和 [uv](https://docs.astral.sh/uv/)。以下演示不访问外部招聘网站、
Neo4j、MinerU、Embedding 或大模型服务：

```bash
uv sync --extra test
uv run python scripts/verify_artifacts.py
uv run python scripts/export_competition_demo.py
uv run uvicorn src.platform.api:app --host 127.0.0.1 --port 8080
```

然后访问：

- 系统入口：<http://127.0.0.1:8080/>
- OpenAPI 文档：<http://127.0.0.1:8080/docs>
- 平台自身健康信息：<http://127.0.0.1:8080/health>

打开“新岗位发现”并点击“运行岗位分析”即可完成岗位发现、演化和图谱主线；“职业诊断”
可继续演示简历解析、匹配、差距和学习路径。`verify_artifacts.py` 只检查已跟踪
词典和开发集的哈希/行数；`export_competition_demo.py` 生成可携带的新旧岗位输入输出案例。

### 1.1 公开 JD 抓取到清洗小样本（需要联网）

先安装 Source Hub 的 Scrapling 可选依赖，再运行最多 3 条的合规小样本：

```bash
cd services/jd-source-hub
uv sync --extra scrapling --group dev
cd ../..
services/jd-source-hub/.venv/bin/python \
  scripts/run_scrapling_cleaning_pilot.py --limit 3 --rate-limit 30
```

输出位于 `data/runtime/source_pilot/`，包含原始 HTML 与 SHA-256 元数据、采集候选、
规范化 JD、拒绝记录和运行清单。该目录不会提交 Git；可复核结果与已知问题见
[`docs/verification/2026-07-29_scrapling_pilot.md`](docs/verification/2026-07-29_scrapling_pilot.md)。
脚本只读取公开页面并尊重 robots.txt，不应用于需要登录、验证码或未获授权的平台。

根 Python 应用不会自动读取 `.env`。本地需要覆盖配置时，请在启动进程的环境中显式
设置变量；Docker Compose 会自动读取根 `.env`。

### 1.2 自动定时采集与清洗（推荐，需要 Docker 和联网）

先复制配置，并明确打开内置公开来源。默认值是 `false`，所以误启动不会访问外部网站：

```bash
cp .env.example .env
# 编辑 .env：CAREER_ENABLE_PUBLIC_SOURCES=true
docker compose --profile full up --build -d
docker compose --profile full ps
```

Source Hub 的来源、批次和采集结果通过 <http://localhost:8002/docs> 管理；统一平台的
`/api/v1/sources/*` 接口提供消费者状态、规范化数量、失败/死信和来源控制代理。若设置了
`CAREER_REVIEW_ADMIN_TOKEN`，调用来源控制接口时需传入同一令牌。

内置来源每天检查一次。只有首次出现或正文改变的岗位才创建不可变版本并发出清洗事件；
完全相同的岗位只更新 `last_seen_at`，不会重复保存规范化记录。这是“持续增量采集”，不是
无限频率循环，也不是自动保证几万条数据。完整操作、数据位置和排错方法见
[`docs/integrations/continuous-ingestion.md`](docs/integrations/continuous-ingestion.md)，本次验证
边界见 [`docs/verification/2026-07-30_continuous-ingestion.md`](docs/verification/2026-07-30_continuous-ingestion.md)。

### 2. Docker

先创建本地配置，并在启动前修改示例密码：

```bash
cp .env.example .env
docker compose config --quiet
docker compose --profile full config --quiet
```

只启动统一平台：

```bash
docker compose up --build platform-api
```

启动平台、Source Hub、PostgreSQL、Redis、MinIO、Neo4j 和知识图谱 API：

```bash
docker compose --profile full up --build -d
docker compose --profile full ps
```

| 服务 | 本地入口 | 说明 |
|---|---|---|
| 统一平台 | <http://localhost:8080> | 新岗位发现、岗位演化、能力图谱和职业诊断 |
| 知识图谱 API / Dashboard | <http://localhost:8001/docs> / <http://localhost:8001/dashboard> | 需要先向 Neo4j 导入数据 |
| JD Source Hub | <http://localhost:8002/docs> | 启动服务不等于已经配置并运行真实来源 |
| Neo4j Browser | <http://localhost:7474> | 数据库管理入口 |
| MinIO Console | <http://localhost:9001> | 原始采集载荷对象存储 |

`full` 会种入来源定义、启动定时器和自动清洗消费者；只有
`CAREER_ENABLE_PUBLIC_SOURCES=true` 时才启用 5 个内置公开来源。它不会自动运行跨年岗位
发现或绕过人工批准自动发布；用户可在“新岗位发现”显式运行分析，审核与发布继续通过
`/api/v1/reviews*` 管理接口完成，并可在批准后同步 Neo4j。
健康检查、LFS 拉取、数据导入及关闭步骤见
[`docs/deployment.md`](docs/deployment.md)。

## 页面操作

统一页面按四个正式业务工作区组织：

1. **新岗位发现**：点击“运行岗位分析”，查看新岗位候选列表、证据置信度、核心职责、
   必备/加分技能和典型应用场景；搜索框可按岗位名或关键技能过滤。
2. **岗位演化**：复用最近一次岗位分析，按新增/增强、持续核心和弱化/删除查看既有岗位
   的跨年度变化、频率差异与代表性证据数量。
3. **能力图谱**：按技术栈、能力等级和关键词筛选岗位技能图谱；点击节点可查看类别、
   稳定标识、关系数量和证据状态。虚线关系表示仍待核验。
4. **职业诊断**：上传 PDF/DOCX/TXT/Markdown 或粘贴简历，选择目标岗位并维护必备、
   加分技能，一次生成结构化画像、多维匹配分、能力缺口和阶段化学习路径。

页面会自动读取最近一次持久化分析；没有历史结果时可从“新岗位发现”启动离线演示分析。
人工审核、证据评估、数据管道和发布属于管理接口，不进入普通用户一级导航，仍可通过
OpenAPI 文档 <http://127.0.0.1:8080/docs> 调用。

审核项只能创建为 `draft` 或 `pending`。支持的流转是：

```text
draft    → draft | pending
pending  → pending | approved | rejected
rejected → rejected | draft | pending
approved → approved | pending
```

批准或驳回必须填写审核说明；更新请求带 `expected_version`，过期页面会收到 `409`，不会
静默覆盖较新的审核结果。

## 根平台 API

所有响应使用 `code/message/data/timestamp` 外壳。请求和响应细节以 `/docs` 生成的 OpenAPI
为准。

| 方法与路径 | 用途 | 边界 |
|---|---|---|
| `GET /health` | 平台进程、词典和本地模块信息 | 不是 Source Hub、Neo4j、MinIO 或 MinerU 的 readiness 探针 |
| `GET /api/v1/platform/overview` | 演示目录、字典/数据边界、审核统计 | 数据来自已跟踪 manifest，不是实时生产监控 |
| `POST /api/v1/system/closed-loop` | 一次运行全部七层并创建两个审核项 | 默认使用 30 条离线双来源演示 JD；也可提交自己的候选记录 |
| `GET /api/v1/system/runs` / `{run_id}` | 查询已持久化的闭环运行 | SQLite 持久化，默认最多列出 20 次 |
| `GET /api/v1/graph/explore` | 读取最新预览图和已发布图 | 未批准候选只出现在预览图 |
| `POST /api/v1/resumes/parse-text` | 解析简历文本 | 文本长度和内容受校验 |
| `POST /api/v1/resumes/upload` | 解析 PDF/DOCX/TXT/Markdown | 限制大小、页数、并发与超时；不支持旧 `.doc` |
| `POST /api/v1/matches/diagnose` | 多维匹配和能力差距 | 只有已验证能力进入正式分数 |
| `POST /api/v1/learning-paths` | 根据缺口和显式先修关系生成路径 | 不虚构外部课程或认证 |
| `POST /api/v1/sources/normalize` | 手工提交 Source Hub 候选并同步标准化 | 调试/批量导出兼容入口；常驻链路使用 Redis 消费者 |
| `GET /api/v1/sources/pipeline/status` | 消费者、规范化库和 Source Hub 实时摘要 | Source Hub 不可达时仍返回本地状态 |
| `GET /api/v1/sources/registry` | 通过平台读取 Source Hub 来源目录 | 需要 `full` profile 中的 Source Hub |
| `POST /api/v1/sources/registry/{id}/{action}` | 启用、停用或立即运行来源 | `action` 仅允许 `enable/disable/run`；可选审核 Token |
| `GET /api/v1/sources/normalized-jds` | 分页查询自动清洗结果 | SQLite 按原始版本幂等保存；支持 `source_name` 筛选 |
| `GET /api/v1/sources/normalized-jds/{version_id}` | 查询单个原始版本的规范化结果 | 不返回 MinIO 原始 HTML |
| `GET /api/v1/sources/ingestion-events` | 查询消费、重试、拒绝和死信记录 | `problem_only=true` 只返回需要处理的事件 |
| `POST /api/v1/sources/reprocess` | 为指定原始版本重新发送清洗事件 | 可选审核 Token；不会重新访问来源网站 |
| `POST /api/v1/trust/assess` | 多源证据可信度分项 | 当前是规则评分，不代表来源真实性已人工确认 |
| `POST /api/v1/graph/preview` | 岗位定义图谱预览 | 不写 Neo4j |
| `POST /api/v1/graph/preview/normalized-jds` | 规范化 JD 图谱预览 | 不写 Neo4j |
| `POST /api/v1/graph/preview/ability-changes` | 能力变化图谱预览 | 未批准变化仍保持候选状态 |
| `/api/v1/reviews*` | 创建、查询、修改、审计审核项 | 可选共享 Token；SQLite 会持久化 payload |
| `GET /api/v1/reviews/{item_id}/publication-preview` | 将已批准审核项转为发布 payload | 只预览，`writes_performed=false` |
| `POST /api/v1/reviews/{item_id}/publish` | 发布已批准且无阻断项的图谱 | 本地幂等写入；配置 KG API 后同步 Neo4j |

## 配置与 MinerU

常用根平台配置：

| 变量 | 默认 / 作用 |
|---|---|
| `CAREER_DICTIONARY_VERSION` | `production`；必须在字典 registry 中存在 |
| `CAREER_CORS_ORIGINS` | 默认 `http://localhost:8080`；CORS 不是身份认证 |
| `CAREER_REVIEW_DB` | 审核 SQLite 路径 |
| `CAREER_PIPELINE_RUN_DB` | 七层运行记录 SQLite 路径 |
| `CAREER_GRAPH_DB` | 已发布本地图谱 SQLite 路径 |
| `CAREER_REVIEW_ADMIN_TOKEN` | 空值禁用审核 Token；设置后审核接口要求 `X-Review-Token` |
| `CAREER_ENABLE_PUBLIC_SOURCES` | 默认 `false`；`true` 时启用 5 个经核验的内置公开来源 |
| `CAREER_NORMALIZED_JD_DB` | 自动清洗结果、事件状态与消费者心跳 SQLite 路径 |
| `CAREER_SOURCE_HUB_URL` | 平台/消费者访问 Source Hub 的服务地址 |
| `CAREER_SOURCE_STREAM` / `CAREER_CLEANING_GROUP` | Redis Stream 与消费者组名称 |
| `CAREER_CLEANING_MAX_ATTEMPTS` | 自动清洗最大尝试次数，默认 5，达到后记录死信并 ACK |
| `CAREER_KG_DASHBOARD_URL` | 可选的知识图谱 Dashboard 地址；配置后统一页显示跳转入口 |
| `CAREER_KG_API_URL` | 可选 Neo4j 图谱 API；Compose `full` 内为 `http://knowledge-graph-api:8000` |
| `CAREER_GRAPH_IMPORT_TOKEN` | 平台与 KG 导入端点共享的导入令牌 |
| `CAREER_MINERU_API_URL` | 空值使用内置文档解析器；设置后调用独立 MinerU 服务 |
| `CAREER_MINERU_BACKEND` | 默认 `pipeline` |
| `CAREER_MINERU_EFFORT` | 默认 `medium` |
| `CAREER_MINERU_TIMEOUT_SECONDS` | 默认 120 秒 |
| `CAREER_MINERU_REQUIRED` | 默认 `false`，MinerU 失败时允许回退内置解析器 |
| `CAREER_MINERU_ALLOW_REMOTE` | 默认 `false`，禁止向公网 MinerU 主机发送简历 |

PDF/DOCX 默认由轻量内置解析器处理。MinerU 只增强 OCR、复杂多栏和表格到正文的恢复，
后续技能、学历、经验抽取与匹配仍使用本项目原有方法。启用后，完整文件会发送给所配置的
MinerU 实例；应优先使用受控私有服务并配置其输出保留/清理策略。

当前只用模拟 HTTP 服务验证了 MinerU 的成功、空结果、失败回退、超时和网络门禁，尚未
用真实 MinerU 模型完成扫描简历、复杂版面和性能验收，不能据此宣称 OCR 或简历准确率
已经提升。部署与许可说明见 [`docs/integrations/mineru.md`](docs/integrations/mineru.md)。

## 验证方法与口径

根平台：

```bash
make test
make coverage
make compose-check
uv run python scripts/verify_artifacts.py
uv run python scripts/build_submission_evidence.py
uv run python scripts/export_competition_demo.py
```

三个独立服务还有各自的环境、测试和静态检查。最终提交应在同一冻结版本上分别运行根
平台、Source Hub、知识图谱和 RAG 的测试，并保存原始输出。当前 README 不写死正在变化的
commit、测试总数或覆盖率；以最终验证命令输出和
[`docs/verification/2026-07-25.md`](docs/verification/2026-07-25.md) 更新后的记录为准。

根 `pyproject.toml` 的 coverage 范围只包括集成、简历、匹配、推荐和平台包；即使这个
范围超过题目门槛，也不能外推成三个独立服务和全部旧算法的统一覆盖率。目前尚无覆盖全部
生产路径的多服务合并 coverage 报告。

## 已完成

- 原分支中的采集、抽取、发现、演化、RAG 和 Neo4j 模块已整合，核心算法未因接口统一而重写。
- 四类跨模块契约、稳定 ID、证据血缘、候选/正式状态门禁和适配器已经建立。
- 本地简历解析、人岗匹配、差距解释和学习路径闭环已经接入统一 API 与页面。
- 七层统一编排器、运行记录库、一键演示页、新岗位定义和既有岗位变化时间轴已经接通。
- 可信度评估以及三类图谱 payload 可以从统一页面/API 生成预览。
- 岗位定义 RAG 的轻量离线路径复用原模块方法，不调用外部模型，并已打入根 Docker 镜像。
- 岗位定义和能力变化具备 SQLite 审核队列、状态机、乐观锁、审计历史、本地发布和可选 Neo4j 同步。
- Source Hub、知识图谱服务及其基础设施已进入根 Compose 的 `full` profile。
- Source Hub 已接入受约束的 Scrapling 抓取、15 类来源目录和显式清洗桥，并用 3 条公开岗位完成一次可复核小样本。
- `full` profile 已增加 Celery Beat 定时增量采集、Redis Streams 自动清洗消费者、过期消息
  认领、失败重试/死信、事件幂等和规范化 JD 持久化；统一页面可查看并控制数据管道。
- 已配置 5 个默认关闭的公开招聘种子：Figure AI Greenhouse、RIVR/Field AI/Burro Lever
  API 和 Shield AI Scrapling HTML；开启前仍应复核当前条款和 robots.txt。
- 内置解析器具备大小、页数和 DOCX 解压边界；MinerU 适配器具备回退、超时、并发和网络门禁。
- 已生成 200 条 JD、100 条简历解析和 300 条配对回归用例，以及一新一旧两个便携案例包。
- 根项目 102 项、Source Hub 55 项、知识图谱 74 项、RAG 15 项测试通过，共 246 项；根配置范围覆盖率 82%。平台 Docker 镜像已实际构建并通过健康和闭环 API 验收。

## 仍待实现或验收

### 生产功能与部署

- 真实持续采集默认止于清洗持久化；后续跨年分析由用户/API 显式触发，避免候选自动成为事实。
- 扩充经过逐站合规核验的公开/授权来源；当前 5 个种子不足以自然形成“几万条”中文 JD，
  商业招聘平台不能在没有开放 API 或授权时强行接入。
- `full` profile 的 Neo4j 导入端点已接通，但仍需保存一次完整 Neo4j 往返截图与恢复演练证据。
- 拉取或合规提供知识图谱大 CSV 与主跨年原始数据；当前 Git 检出可能只有 LFS pointer，
  且主原始数据不随普通 Git 分发。
- 当前已实际验证默认平台镜像；`full` 多服务镜像构建、浏览器截图和关闭恢复仍需最终答辩机验收。
- 增加平台对外部服务的独立 readiness 展示；当前 `/health` 只代表平台自身。
- 用真实 MinerU 服务验收扫描 PDF、复杂多栏、表格、失败回退率和资源消耗；旧 `.doc` 仍需转换或另建解析器。
- 增加生产级 HTTPS、身份认证、角色权限、租户隔离、限流和安全审计。现有共享 Token 只保护审核接口且默认可不配置。

### 竞赛与效果验收

- 建立隔离的 JD、简历和人岗配对金标准；当前没有证据证明三项准确率均达到 90%。
- 生成覆盖根平台和三个独立服务全部生产路径的统一 coverage 报告。
- 完成 RAG 检索/生成消融、幻觉对抗、近重复与能力通胀治理效果对照。
- 完成大数据/大图性能、并发、错误恢复、桌面与移动浏览器、无障碍和目标用户任务测试。
- 已有一个新岗位和一个既有岗位的可携带数据源与输入输出；仍需在最终答辩机补图谱截图。
- 完成与最终代码和数字一致的总方案、PPT、10 分钟内演示视频及报名/云盘提交材料。

评分逐项证据见
[`docs/competition/2026-07-25_scorecard.md`](docs/competition/2026-07-25_scorecard.md)，
独立标注、防泄漏和指标口径见
[`docs/competition/TEST_PLAN.md`](docs/competition/TEST_PLAN.md)。

## 数据与准确率边界

历史正式运行文档记录：2022—2026 原始记录 309,437 条，精确去重后 277,213 条；
V3 冻结字典包含 94 个岗位、182 个技能、63 类职责和 13 类场景；形成“智能驾驶系统
工程师”和“机器人系统工程师”两个潜在独立岗位候选，以及既有岗位能力变化候选。

这些数字有重要限制：

- 主跨年原始数据和正式全量输出没有完整提交到普通 Git；
- 知识图谱年度大 CSV 在当前检出中可能只是 Git LFS pointer；
- `data/evaluation/development/` 的 200 条记录参与过开发，`blind_test=false`；
- V3 岗位大类准确率 92.67% 不能代替完整 JD 解析准确率；
- 历史开发集上的 V3 核心技能 F1 为 69.52%，V4 候选核心技能 F1 为 71.86%；
- 简历提取和人岗匹配尚无独立人工金标准结果。

因此，目前不得宣称 JD 解析、简历提取或人岗匹配达到题目要求的 90%，也不得把两个
新岗位候选写成官方认定的新职业。数据可用性与授权边界记录在
[`data/manifests/raw_sources.json`](data/manifests/raw_sources.json)。

## 安全与隐私

- 本地运行默认绑定 `127.0.0.1`。不要把当前演示 API 直接暴露到互联网。
- 平台没有生产级统一认证、租户隔离或 TLS。`CAREER_REVIEW_ADMIN_TOKEN` 是可选共享
  Token，不提供用户身份、角色权限或细粒度授权。
- CORS 只约束浏览器跨域请求，不能阻止脚本或同网段访问。
- 简历原文默认只在请求内存中解析，输出证据会遮盖常见邮箱、手机号和身份证号，但这
  不是完整 DLP；姓名、地址和项目机密仍可能泄露。
- 审核数据库会持久化审核 payload。不要将简历原文、联系方式、身份证号或 API Key 放入审核项。
- 启用 MinerU 后，完整 PDF/DOCX 会发送到该服务，且服务端可能留存任务输出。不得把真实
  简历发给未经审核的公网 Demo。
- Source Hub 只应采集公开可访问或已获合法授权的数据，遇到登录、验证码或访问控制必须停止。

## 目录与文档

| 路径 | 内容 |
|---|---|
| `src/preprocessing/` | 字典自举、JD 清洗、规则抽取和受控 LLM 复核 |
| `src/discovery/`、`src/analytics/`、`src/evaluation/` | 新岗位发现、热度、能力演化和历史回测 |
| `src/integration/` | Source Hub、RAG、知识图谱、可信度与 lineage 适配 |
| `src/resume/`、`src/matching/`、`src/recommendation/` | 简历—匹配—学习路径闭环 |
| `src/platform/` | 七层编排、FastAPI、静态演示页、运行/审核/发布存储和图谱浏览 |
| `services/jd-source-hub/` | 多源采集服务 |
| `services/rag-job-definition/` | 证据约束岗位定义 RAG |
| `services/knowledge-graph/` | Neo4j 构建、导入、查询与独立 Dashboard |
| `contracts/` | 跨模块 JSON Schema |
| `data/dictionaries/registry.json` | 唯一字典版本登记；`production` 当前指向 V3 |
| `docs/project_docs/current/` | 主线正式运行、开发评测和历史回测报告 |

主要文档：

- [七层集成架构](docs/architecture/INTEGRATED_SYSTEM.md)
- [成品使用与验收说明](docs/competition/SUBMISSION_READY.md)
- [部署与运行指南](docs/deployment.md)
- [MinerU 接入说明](docs/integrations/mineru.md)
- [挑战杯评分证据卡](docs/competition/2026-07-25_scorecard.md)
- [独立评测方案](docs/competition/TEST_PLAN.md)
- [本地验证记录](docs/verification/2026-07-25.md)

## 第三方与许可

第三方组件及 MinerU 归属说明见
[`THIRD_PARTY_NOTICES.md`](THIRD_PARTY_NOTICES.md)。MinerU 使用带附加条款的 MinerU
Open Source License，部署为对外服务前应单独审阅其完整许可与商业门槛。

当前仓库根目录尚未提供统一的项目 `LICENSE` 文件。代码在 GitHub 可见不等同于授予
复制、修改或再分发许可；团队对外发布、复用或提交前应明确选择项目许可证，并继续遵守
各第三方组件、模型和数据集各自的条款。
