# 职海星图 Career StarMap

面向挑战杯题目 XH-202621“多源异构数据驱动岗位和能力图谱构建与动态演化分析”的研究与演示系统。

仓库已把多源采集、清洗与抽取、新岗位发现、既有岗位能力演化、证据约束 RAG、
Neo4j 知识图谱、简历解析、人岗匹配和学习路径等模块整合到同一主线。集成保留各模块
既有的核心方法，新增内容主要是版本化契约、ID 血缘、状态门禁、服务适配器和统一演示页。

> **当前定位**：七层代码边界已经整合；统一页面与 API 已实现个人诊断、证据可信度、
> 图谱 payload 预览，以及人工审核与发布预览，并通过 API 与静态契约检查；真实浏览器
> 视觉走查仍待验收。采集事件自动进入清洗、抽取、演化并写入 Neo4j 的生产流水线仍待
> 部署联调。页面或接口“运行成功”不等于模型准确率、外部服务或生产部署已经验收。

## 可以直接演示什么

根平台提供三条本地闭环：

1. **求职者诊断**：简历文本或文件 → 结构化画像 → 人岗匹配 → 能力差距 → 学习路径。
2. **证据与图谱**：多源岗位证据 → 可信度分项 → 岗位定义、规范化 JD 或能力变化的图谱预览。
3. **人工复核**：候选岗位定义或能力变化 → 版本化审核 → 审计时间线 → 已批准内容的发布预览。

第三条流程的终点是可审计的 `graph_payload`。它明确返回 `writes_performed=false`，不会
连接或写入 Neo4j。真正的图数据库导入仍需按部署文档显式执行。

## 当前完成度

这里把“有代码”“通过组件测试”和“完成生产验收”分开描述：

| 层 / 能力 | 实现状态 | 当前验证 | 明确边界 |
|---|---|---|---|
| 多源数据 | 部分实现 | Source Hub 的 Adapter、Scrapling 合规抓取、15 类来源目录、版本、检查点、Outbox、Redis Streams、任务和死信已有离线测试 | 尚未用多个合法真实来源完成提交级链路；受限商业平台仍需正式授权；下游 Agent 仍有 `not_implemented` 契约桩 |
| 采集到清洗 | 已有显式链路 | `/api/v1/sources/normalize` 与 `scripts/normalize_source_hub_export.py` 会执行四领域过滤、原有标准化方法和全链路 ID 关联 | Redis `cleaning.requested` 自动消费者尚未部署，当前需显式 API/命令行触发 |
| 清洗与可信度 | 已实现离线模块 | 规则清洗、版本字典、精确去重和多源可信度接口可回归 | 尚未作为 Source Hub 常驻消费者运行；近重复、模板抄袭和可信度门禁效果仍待量化 |
| 岗位与能力抽取 | 已实现离线模块 | 岗位、技能、职责、场景抽取和开发集评估已有产物 | 当前开发集不是独立盲测；RAG 是独立 CLI，不在根 API/Compose 中，当前 CLI 还依赖外部 Embedding 服务 |
| 新岗位与能力演化 | 已实现离线模块 | 能力簇、三分类、跨年画像、能力变化和历史遮罩代码可运行 | 尚未由实时采集事件自动触发；候选结果必须经人工复核，不能称为官方认定的新职业 |
| 岗位能力知识图谱 | 组件与适配器已实现 | 统一契约、候选/正式关系、受控导入器、Neo4j API 和独立 Dashboard 有组件测试 | 根平台只做预览；Neo4j 数据需显式导入；大 CSV 可能仍是 Git LFS pointer |
| 简历与人岗匹配 | 本地演示可用 | PDF、DOCX、TXT、Markdown、技能/学历/经验解析、多维匹配和回退逻辑有自动化测试 | 旧 `.doc` 不支持；MinerU 目前只有模拟 HTTP 测试；简历提取和匹配没有独立金标准 |
| 可视化、推荐与审核 | 本地演示可用 | 总览、诊断、可信度、图谱预览、学习路径、审核队列、乐观锁和审计记录已接入统一页 | 发布仍是预览；共享 Token 只是可选的本地保护，不是生产认证、授权或租户隔离 |

当前最完整的是本地演示与模块接口，不是无人值守的生产数据管道。

## 七层架构

```mermaid
flowchart TD
    A[1 多源数据<br/>JD Source Hub] -. 待部署事件消费者 .-> B[2 清洗与可信度]
    B --> C[3 岗位与能力抽取]
    C --> D[4 新岗位发现与能力演化]
    D --> E[5 岗位能力图谱 payload]
    E -. 显式导入 .-> N[(Neo4j)]
    E --> F[6 简历解析与人岗匹配]
    F --> G[7 可视化与学习路径]
    R[岗位定义 RAG<br/>独立 CLI] -. 证据约束定义 .-> E
    H[人工审核] --> P[发布预览]
    P -. 不自动写库 .-> N
```

实线表示仓库中的数据转换关系，不代表这些步骤已经部署成一个常驻任务。两条关键的虚线
——采集事件消费和 Neo4j 发布——目前都需要显式操作。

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
uv run python scripts/run_system_demo.py
uv run uvicorn src.platform.api:app --host 127.0.0.1 --port 8080
```

然后访问：

- 统一演示页：<http://127.0.0.1:8080/>
- OpenAPI 文档：<http://127.0.0.1:8080/docs>
- 平台自身健康信息：<http://127.0.0.1:8080/health>

`verify_artifacts.py` 只检查已跟踪词典和开发集的哈希/行数；`run_system_demo.py` 只证明
简历、匹配、学习路径和图谱预览的接口闭环。二者都不是准确率或生产就绪证明。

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
| 统一平台 | <http://localhost:8080> | 总览、个人诊断、可信度、图谱预览和人工审核 |
| 知识图谱 API / Dashboard | <http://localhost:8001/docs> / <http://localhost:8001/dashboard> | 需要先向 Neo4j 导入数据 |
| JD Source Hub | <http://localhost:8002/docs> | 启动服务不等于已经配置并运行真实来源 |
| Neo4j Browser | <http://localhost:7474> | 数据库管理入口 |
| MinIO Console | <http://localhost:9001> | 原始采集载荷对象存储 |

`full` 只表示进程和基础设施被编排，不会自动添加来源、执行正式采集、消费事件、运行根
清洗/发现脚本、运行 RAG 或导入图谱。本仓库目前也没有保存 clean-machine 完整镜像构建
和端到端启动证据。健康检查、LFS 拉取、数据导入及关闭步骤见
[`docs/deployment.md`](docs/deployment.md)。

## 页面操作

统一页面按四个标签组织：

1. **总览**：读取已跟踪 manifest、字典摘要、审核统计和内置演示数据。这里的服务标记
   表示模块目录或本地能力存在，不表示外部数据库或下游 API 已经 ready。
2. **人岗诊断**：粘贴简历文本或上传 PDF/DOCX/TXT/Markdown，编辑目标岗位的必备与
   加分技能，查看画像、分维度得分、缺口解释和阶段化学习路径。
3. **证据与图谱**：评估多源证据的完整性、时效性、来源多样性和交叉印证；从当前岗位、
   规范化 JD 或能力变化生成节点/关系预览。候选关系不会混入正式关系。
4. **人工审核**：创建岗位定义或能力变化审核项，按状态筛选，查看版本和审计时间线，
   修改后批准或驳回，并对已批准内容生成发布预览。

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
| `POST /api/v1/resumes/parse-text` | 解析简历文本 | 文本长度和内容受校验 |
| `POST /api/v1/resumes/upload` | 解析 PDF/DOCX/TXT/Markdown | 限制大小、页数、并发与超时；不支持旧 `.doc` |
| `POST /api/v1/matches/diagnose` | 多维匹配和能力差距 | 只有已验证能力进入正式分数 |
| `POST /api/v1/learning-paths` | 根据缺口和显式先修关系生成路径 | 不虚构外部课程或认证 |
| `POST /api/v1/sources/normalize` | Source Hub 候选四领域过滤与标准化 | 显式触发；不是 Redis 常驻消费者 |
| `POST /api/v1/trust/assess` | 多源证据可信度分项 | 当前是规则评分，不代表来源真实性已人工确认 |
| `POST /api/v1/graph/preview` | 岗位定义图谱预览 | 不写 Neo4j |
| `POST /api/v1/graph/preview/normalized-jds` | 规范化 JD 图谱预览 | 不写 Neo4j |
| `POST /api/v1/graph/preview/ability-changes` | 能力变化图谱预览 | 未批准变化仍保持候选状态 |
| `/api/v1/reviews*` | 创建、查询、修改、审计审核项 | 可选共享 Token；SQLite 会持久化 payload |
| `GET /api/v1/reviews/{item_id}/publication-preview` | 将已批准审核项转为发布 payload | 只预览，`writes_performed=false` |

## 配置与 MinerU

常用根平台配置：

| 变量 | 默认 / 作用 |
|---|---|
| `CAREER_DICTIONARY_VERSION` | `production`；必须在字典 registry 中存在 |
| `CAREER_CORS_ORIGINS` | 默认 `http://localhost:8080`；CORS 不是身份认证 |
| `CAREER_REVIEW_DB` | 审核 SQLite 路径 |
| `CAREER_REVIEW_ADMIN_TOKEN` | 空值禁用审核 Token；设置后审核接口要求 `X-Review-Token` |
| `CAREER_KG_DASHBOARD_URL` | 可选的知识图谱 Dashboard 地址；配置后统一页显示跳转入口 |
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
uv run python scripts/run_system_demo.py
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
- 可信度评估以及三类图谱 payload 可以从统一页面/API 生成预览。
- 岗位定义和能力变化具备 SQLite 审核队列、状态机、乐观锁、审计历史和发布预览。
- Source Hub、知识图谱服务及其基础设施已进入根 Compose 的 `full` profile。
- Source Hub 已接入受约束的 Scrapling 抓取、15 类来源目录和显式清洗桥，并用 3 条公开岗位完成一次可复核小样本。
- 内置解析器具备大小、页数和 DOCX 解压边界；MinerU 适配器具备回退、超时、并发和网络门禁。
- 自动化测试、开发集产物检查和离线系统 Demo 均有可重复命令；具体数字以最终冻结版本为准。

## 仍待实现或验收

### 生产功能与部署

- 实现 Source Hub 事件消费者，自动衔接根清洗、抽取、发现和能力演化；替换下游 Agent 契约桩。
- 把 RAG 以受控服务或任务接入根 API/Compose，并处理其 Python 环境与外部 Embedding 依赖。
- 将批准后的发布预览接入有权限、可回滚、可审计的 Neo4j 写入任务；连接证据仓核验
  evidence ID 的真实存在与归属，并验证幂等和往返一致性。
- 拉取或合规提供知识图谱大 CSV 与主跨年原始数据；当前 Git 检出可能只有 LFS pointer，
  且主原始数据不随普通 Git 分发。
- 在干净机器完成 `full` 镜像构建、初始化、健康检查、样例导入、浏览器演示和关闭恢复测试。
- 增加平台对外部服务的独立 readiness 展示；当前 `/health` 只代表平台自身。
- 用真实 MinerU 服务验收扫描 PDF、复杂多栏、表格、失败回退率和资源消耗；旧 `.doc` 仍需转换或另建解析器。
- 增加生产级 HTTPS、身份认证、角色权限、租户隔离、限流和安全审计。现有共享 Token 只保护审核接口且默认可不配置。

### 竞赛与效果验收

- 建立隔离的 JD、简历和人岗配对金标准；当前没有证据证明三项准确率均达到 90%。
- 生成覆盖根平台和三个独立服务全部生产路径的统一 coverage 报告。
- 完成 RAG 检索/生成消融、幻觉对抗、近重复与能力通胀治理效果对照。
- 完成大数据/大图性能、并发、错误恢复、桌面与移动浏览器、无障碍和目标用户任务测试。
- 整理一个新岗位和一个既有岗位的可携带数据源、输入输出、审核记录和图谱截图证据包。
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
| `src/platform/` | FastAPI、静态演示页、审核库和发布预览 |
| `services/jd-source-hub/` | 多源采集服务 |
| `services/rag-job-definition/` | 证据约束岗位定义 RAG |
| `services/knowledge-graph/` | Neo4j 构建、导入、查询与独立 Dashboard |
| `contracts/` | 跨模块 JSON Schema |
| `data/dictionaries/registry.json` | 唯一字典版本登记；`production` 当前指向 V3 |
| `docs/project_docs/current/` | 主线正式运行、开发评测和历史回测报告 |

主要文档：

- [七层集成架构](docs/architecture/INTEGRATED_SYSTEM.md)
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
