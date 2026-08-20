# 职海星图七层集成架构

本文描述当前仓库中的实际集成边界。集成原则是：保留各模块已经形成的采集、规则抽取、
岗位发现、RAG 和图谱算法，只在模块边界增加版本化契约、ID 交叉引用、人工审核和薄 API。
本轮同步把 `candidate-main-pipeline-v1@686350c` 与 `feat/rag-module@c1ac0c4` 当作固定来源
提交，不把来源分支本身合入当前运行架构。

> 本轮校验边界：七层聚焦测试、根测试和三个服务测试已在隔离导入上下文运行；统一平台在
> `127.0.0.1:8080` 完成 `1586×992` 与 `390×844` 浏览器验收。`full` 外部服务、真实模型、
> Neo4j 往返、公开采集和生产部署没有因此获得 readiness 结论，算法效果仍以独立评测为准。

## 1. 七层与代码映射

```mermaid
flowchart LR
    L1[1 多源数据] --> L2[2 清洗与可信度]
    L2 --> L3[3 岗位与能力抽取]
    L3 --> L4[4 新岗位发现与能力更新]
    L4 --> L5[5 岗位能力知识图谱]
    L5 --> L6[6 简历解析与人岗匹配]
    L6 --> L7[7 可视化与学习路径]
```

| 层 | 当前实现位置 | 主要输入/输出 | 运行形态 |
|---|---|---|---|
| 1. 多源数据层 | `services/jd-source-hub/app/adapters/`、`services/`、`workers/` | 公开或授权来源 → `RawJDCandidate`、原始对象、不可变版本与 Outbox 事件 | `full` profile：API、Celery worker/beat、PostgreSQL、Redis、MinIO；可选公开种子每天增量采集 |
| 2. 数据清洗与可信度评估层 | `src/preprocessing/`、`src/integration/source_hub_consumer.py`、`src/integration/trust.py` | 采集候选 → 规范化 JD；证据组 → 可解释可信度分项与风险标记 | `cleaning-worker` 常驻消费和持久化；统一平台提供查询及 `/api/v1/trust/assess` |
| 3. 岗位与能力抽取层 | `src/pipeline/`、`services/rag-job-definition/rag/`、`src/integration/rag_runtime.py` | 清洗 JD → 标准岗位、标准技能、岗位定义与证据 | 规则优先抽取；RAG 轻量离线路径进入根平台，完整服务仍可独立运行 |
| 4. 新岗位发现与既有岗位能力更新层 | `src/discovery/`、`src/analytics/`、`src/agent_governance/`、`src/integration/candidate_pipeline_adapter.py`、`src/platform/closed_loop.py` | 跨年岗位/能力统计与证据 → 语义轨迹、新岗位候选、能力变化和审核项 | 请求内确定性语义回退；候选默认待审核且未发布 |
| 5. 岗位能力知识图谱层 | `src/integration/knowledge_graph_adapter.py`、`src/platform/graph_store.py`、`services/knowledge-graph/` | 规范化 JD、RAG 定义、能力变化 → 本地图谱 → 可选 Neo4j | 本地幂等发布；`full` profile 通过受控 API 同步 Neo4j |
| 6. 简历解析与人岗匹配层 | `src/resume/`、`src/matching/` | PDF/DOCX/TXT/Markdown/JSON → 来源对齐后的 `resume_profile` → 可审计匹配诊断 | 统一平台 API，端口 `8080`；原文仅在请求内处理；MinerU 可选独立部署 |
| 7. 可视化展示与学习路径推荐层 | `src/recommendation/`、`src/platform/static/` | 匹配缺口 → 依赖 DAG、阶段分组、技能说明、资源与学习任务 | 统一平台 `8080`；缺少向量/目录时使用确定性回退 |

RAG 横跨第 3 至第 5 层：它从同一批 JD 证据生成岗位定义，把不足证据的技能标为待审核，再由适配器转成候选图关系。它不是简历问答服务，也不会自动接收简历原文。

### 1.1 固定来源提交与迁移边界

| 来源 | 迁入能力 | 未迁入内容 |
|---|---|---|
| `candidate-main-pipeline-v1@686350c` | 证据/声明模型、治理工作流、Phase 5/5.5 语义算法、候选与能力更新适配 | 历史输出耦合、仓库清理、归档删除、正式写入脚本 |
| `feat/rag-module@c1ac0c4` | JSON/Markdown 输入、来源对齐、依赖解析、受约束聚类、技能说明/资源证据 | 旧 `app/` 产品入口、Streamlit 页面、运行时缓存和上传存储 |

迁移代码使用当前 `src/` 契约和统一 FastAPI 平台。来源追踪保存在适配器治理轨迹中，来源
提交不是运行时依赖，也不意味着两个来源分支的全部内容获得了验收。

## 2. 运行单元与端口

| 入口 | 宿主端口 | 容器端口 | 用途 |
|---|---:|---:|---|
| 统一平台 `platform-api` | 8080 | 8080 | 七层编排、简历匹配、学习路径、交互图谱、人工审核与发布 |
| 知识图谱 `knowledge-graph-api` | 8001 | 8000 | Neo4j 查询 API、Swagger 与图谱仪表盘 |
| 数据采集 `jd-source-hub` | 8002 | 8000 | 来源、批次、任务、原始岗位、事件、死信与 Agent API |
| 自动清洗 `cleaning-worker` | 无 | 无 | 消费 Redis Stream、读取原始版本、调用原有清洗/抽取方法、幂等保存结果 |
| Neo4j Browser / Bolt | 7474 / 7687 | 7474 / 7687 | 图数据库管理界面与驱动连接 |
| MinIO S3 / Console | 9000 / 9001 | 9000 / 9001 | 原始载荷对象存储与管理界面 |
| PostgreSQL / Redis | 不暴露 | 5432 / 6379 | 采集元数据、版本、Outbox、Celery 与 Redis Streams |
| 岗位定义 RAG | 无 | 无 | 闭环复用离线证据生成代码；完整检索/LLM CLI 仍可独立运行 |
| MinerU（可选） | 自定义 | 8000 | 独立文档解析 API；平台默认不启用、不随根镜像安装 |

`platform-api` 是薄门面：它代理 Source Hub 的来源列表/启停/立即运行和重新清洗接口，并读取
共享的规范化 SQLite；知识图谱 API 仍是独立入口。平台 `/health` 只确认自身，数据管道状态
应查看 `/api/v1/sources/pipeline/status`，Neo4j 仍检查自己的健康端点。

## 3. 统一契约与 lineage

跨模块 JSON Schema 位于 `contracts/`：

| 契约 | 作用 |
|---|---|
| `normalized_jd.schema.json` | 主线规范化后的 JD 封装，带技能和 lineage |
| `job_definition.schema.json` | 证据约束的岗位定义，区分必备/加分技能及审核状态 |
| `graph_payload.schema.json` | 图节点与关系的增量交换格式；标签和关系类型受限 |
| `resume_profile.schema.json` | 不包含简历原文的结构化画像 |

除新增解析来源状态的 `resume_profile` 使用 `schema_version: "1.1"` 外，其余契约
当前使用 `1.0`。适配器允许各模块继续使用原生模型，但跨边界前应校验对应 Schema，
不能用岗位展示名称替换稳定 ID。

```text
raw_job_id
  └─ raw_job_version_id
       └─ normalized_jd_id
            ├─ evidence_id
            └─ graph_job_key
```

`src/integration/lineage.py` 中的 `LineageCrosswalk` 同时保存：

- `raw_job_id`：来源中同一招聘记录的逻辑身份；
- `raw_job_version_id`：内容变更后的不可变版本；
- `source_identity_hash` / `source_content_hash`：来源身份与内容指纹；
- `normalized_jd_id`：主线清洗归一化记录 ID；
- `evidence_id`：RAG、审核和图关系引用的证据 ID；
- `graph_job_key`：图谱中的岗位发布实例键。

缺少上游持久化 ID 时，适配器会根据已有稳定字段计算 SHA-256 派生 ID；这是兼容兜底，不会覆盖以后补回的原生 ID。展示名可变化，lineage 才是追溯、幂等和审计的连接依据。

### 3.1 主数据通路

```text
Source Adapter
  → RawJDCandidate + raw payload URI
  → version/outbox + LineageCrosswalk
  → Redis Streams cleaning.requested
  → CleaningStreamConsumer（幂等、重试、死信、心跳）
  → Source Hub normalization-record API
  → SourceHubCleaningBridge / candidate_to_normalization_envelope(...)
  → AI、大数据、智能系统、物联网范围过滤
  → 既有清洗、岗位标准化、技能抽取
  → normalized_jd SQLite（按 raw_job_version_id 幂等）
  ├→ normalized_jd_to_rag_record(...) → 岗位定义 RAG
  ├→ normalized_jd_to_graph_payload(...)
  └→ 新岗位发现、热度与能力演化
       → Phase 5/5.5 语义轨迹与证据治理
       → 待审核新岗位候选 / 既有岗位能力变化
       → ability_changes_to_graph_payload(...)
  → merge_graph_payloads(...)
  → 人工审核与发布校验
  → 本地图谱 / 可选 GraphPayloadImporter → Neo4j

PDF / DOCX / TXT / Markdown / JSON（原文请求内）
  → resume_profile（不含原文）
  → 仅使用已验证岗位能力进行匹配与缺口诊断
  → 技能依赖拓扑排序
  → 受约束聚类 / 确定性阶段回退
  → groups + dependency_edges + features + resources + steps
  → 统一 8080 页面
```

`full` Compose 已部署 `cleaning-worker`。新版本与 Outbox 在同一 PostgreSQL 事务中创建，
发布器把轻量事件送入 Redis；消费者只凭版本 ID 从 Source Hub 读取持久化字段，成功保存后
才 `XACK`。失败消息保留为 pending，空闲到期由 `XAUTOCLAIM` 认领；达到最大次数后写入
本地死信状态并 ACK。`POST /api/v1/sources/normalize` 和导出脚本仍保留为显式调试入口。

常驻消费者的终点是规范化 JD；用户可通过 `POST /api/v1/system/closed-loop` 显式执行需要
时间窗口和多源统计的后半段。批准内容写入本地图谱，配置 `full` 后同步 Neo4j。显式触发和
人工门禁是为了防止算法候选被自动升级为事实，不影响七层功能闭环。

### 3.2 候选事实与人工审核

- 候选适配器保留稳定 `candidate_id`、非空 `evidence_ids` 与来源决策轨迹，并显式输出
  `publication_review_status: 待人工审核`、`published: false`；上游语义状态不能替代发布门禁。
- RAG 中非 `已验证 / verified / approved / supported` 的技能会生成 `CANDIDATE_REQUIRES` 或 `CANDIDATE_BONUS_SKILL`。
- 能力演化结果只有在明确的已批准发布上下文完成 payload 校验后才生成 `ABILITY_*`，否则
  即使上游语义状态为 approved 也保持 `CANDIDATE_ABILITY_*`。
- 人岗匹配只使用已验证的岗位能力；待审核技能会在结果中列出，但不参与评分和必修学习路径。
- `src/platform/review_store.py` 使用 SQLite 保存 `job_definition`、`ability_change` 的版本、状态和审计日志，并以 `expected_version` 做乐观并发控制。
- 发布预览只生成 payload 并报告 `writes_performed=false`；正式发布端点才执行本地幂等写入，
  配置知识图谱 API 后才尝试同步 Neo4j。

这套边界避免“模型生成内容直接进入事实图谱”。审核 API 可使用共享令牌，但没有用户身份、
租户隔离或角色策略，只适合受信任的本地/答辩环境。

## 4. 为什么保留各模块核心算法

| 模块 | 保留的核心方法 | 集成层只负责 |
|---|---|---|
| JD Source Hub | 来源 Adapter、Scrapling/HTTP 获取、限速/重试、原始对象保存、身份/内容哈希、版本事务、Outbox 与 Redis Streams | 将 `RawJDCandidate` 映射为主线可读封装并补充 lineage |
| 主线清洗与抽取 | 生产词典、规则优先标准化、技能匹配、字典自举和低置信度复核流程 | 定义规范化契约，不重写抽取策略 |
| 岗位发现与演化 | 既有新岗位发现、聚类/合并、热度与能力时序指标、历史遮罩回测 | 把结果转换为带年份、证据和审核状态的图关系 |
| 岗位定义 RAG | 同一证据集内的混合检索、岗位定义生成、双 Agent/语义验证和不足证据降级 | 统一证据 ID，并将未验证声明保留为候选关系 |
| 知识图谱 | 既有 Neo4j Schema、构建器、查询模板和可视化 API | 使用受控 `graph_payload` 及 `integration_key` 幂等导入 |
| 简历与匹配 | 复用生产 `SkillMatcher`；确定性维度加权和缺口诊断 | 可选调用 MinerU 恢复正文结构；接收统一岗位定义，过滤待审核能力 |
| 学习路径 | 显式先修关系 DAG、缺口优先排序和可验收学习目标 | 保留目标岗位证据 ID，不虚构外部课程 |

这样做的原因不是把多个仓库简单拼接，而是让每个模块继续拥有自己的算法和数据模型，契约只承担“翻译、版本、追溯、审核”四项职责。算法升级可以在模块内部独立评测，接口升级则通过 `schema_version` 管理。

## 5. 当前实现边界

- Source Hub 的 `DataAcquisitionAgent` 已实现；它自己的 `CleaningTrustAgent`、`JobSkillExtractionAgent`、`JobEvolutionAgent` 仍是 `not_implemented` 契约桩。第 2 层由根目录常驻消费者调用既有方法，第 3 至第 4 层其余批量分析仍由根离线模块承担。
- 根 `full` profile 会创建 bucket、种入来源定义、启动采集 API/worker/scheduler 和自动清洗消费者。内置网络来源由 `CAREER_ENABLE_PUBLIC_SOURCES` 安全开关控制，默认不访问公网。
- 根镜像包含 RAG 证据聚合与定义生成的轻量代码；不加载 Embedding 或外部 LLM。完整 CLI 的混合检索仍需要其独立环境。
- 候选语义轨迹在无外部模型时使用结构规则和无状态字符 n-gram；这属于确定性本地回退，
  不是外部语义模型已就绪的证据。
- JSON 导入可带请求作用域 `raw_text` 做来源一致性检查；原文不进入结构化画像、指纹 payload、
  API 响应、图谱、运行记录或审核存储。PDF/DOCX/TXT/Markdown 也沿用不持久化原文的边界。
- 学习路径在依赖、说明、资源或向量资产缺失时保持可运行：依赖/目录可返回空映射，向量不完整
  时整条路径按拓扑和阶段分组；依赖环被拒绝并映射为安全 `422`。
- 知识图谱 API 启动不等于图中已有数据；通过审核发布后才会调用受控导入端点。
- `graph/preview` 仍只返回预览；`reviews/{id}/publish` 才执行本地/可选 Neo4j 写入。
- 本轮浏览器 QA 在 `1586×992` 验证 JSON 简历导入、诊断、7 个阶段组和 14 个 SVG 依赖节点；
  在 `390×844` 验证同一响应的 14 项 DOM 依赖列表。两种尺寸均无横向溢出，四个工作区导航
  可达，控制台和页面异常为零。
- 离线闭环证明系统可串联，不代表独立盲测准确率、数据规模或比赛得分已经达标。

部署、LFS、环境变量、健康检查和隐私要求见 [`docs/deployment.md`](../deployment.md)。
