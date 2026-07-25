# 职海星图 Career StarMap

面向挑战杯题目 XH-202621 的“多源异构数据驱动岗位和能力图谱构建与动态演化分析”系统。
仓库现已把原先分散在多个分支的采集、主线抽取、新岗位发现、能力演化、岗位定义
RAG 和 Neo4j 图谱模块整合到同一主线，并补齐简历解析、人岗匹配、差距分析、学习
路径、人工审核、统一 API 和容器编排。

集成遵循一个原则：保留各模块已形成的核心方法，只在边界增加数据契约、ID 血缘、
状态门禁和服务适配器。模型生成但证据不足的能力只进入候选区，不进入正式图谱、
匹配分或必修学习路径。

## 七层闭环

```text
多源数据层
  → 数据清洗与可信度评估层
  → 岗位与能力抽取层
  → 新岗位发现与既有岗位能力更新层
  → 岗位能力知识图谱层
  → 简历解析与人岗匹配层
  → 可视化展示与学习路径推荐层
```

| 层 | 当前实现 |
|---|---|
| 多源数据 | `services/jd-source-hub/`：合规 Adapter、不可变版本、Outbox、Redis Streams、任务与死信 |
| 清洗与可信度 | `src/preprocessing/`、`src/integration/trust.py`：规则清洗、版本字典、来源多样性、时效、交叉印证与重复风险 |
| 岗位与能力抽取 | 原主线规则抽取 + `services/rag-job-definition/` 的证据约束岗位定义 |
| 新岗位与能力更新 | `src/discovery/`、`src/analytics/`、`src/evaluation/`：能力簇、三分类、演化和历史遮罩回测 |
| 知识图谱 | `services/knowledge-graph/`、`src/integration/knowledge_graph_adapter.py`：统一 payload、候选/正式关系、Neo4j 查询与 Dashboard |
| 简历与匹配 | `src/resume/`、`src/matching/`：PDF/DOCX/TXT/Markdown、技能/学历/经验、多维可解释匹配 |
| 展示与推荐 | `src/platform/`、`src/recommendation/`：统一 Web/API、差距展示、先修关系学习路径和人工审核审计 |

完整边界、端口和 lineage 见
[`docs/architecture/INTEGRATED_SYSTEM.md`](docs/architecture/INTEGRATED_SYSTEM.md)。

## 快速体验

要求 Python 3.12+ 和 [uv](https://docs.astral.sh/uv/)。离线示例不访问外部网站、
Neo4j 或大模型服务。

```bash
uv sync --extra test
uv run python scripts/verify_artifacts.py
uv run python scripts/run_system_demo.py
uv run uvicorn src.platform.api:app --host 0.0.0.0 --port 8080
```

打开 <http://localhost:8080>，即可体验简历文本解析、岗位定义、匹配差距、学习路径
和图谱 payload 预览。示例输入位于 `examples/system_demo/`；它只证明接口闭环，不是
准确率证据。

PDF/DOCX 默认使用轻量内置解析器。可选的 MinerU 服务可以增强扫描 PDF、复杂多栏和
表格简历的版面恢复，同时保留现有字段抽取与匹配算法；接入与隐私要求见
[`docs/integrations/mineru.md`](docs/integrations/mineru.md)。

根 API 的主要入口：

- `POST /api/v1/resumes/parse-text`、`POST /api/v1/resumes/upload`；
- `POST /api/v1/matches/diagnose`、`POST /api/v1/learning-paths`；
- `POST /api/v1/trust/assess`、`POST /api/v1/graph/preview`；
- `/api/v1/reviews*`：岗位定义和能力变化的创建、审核、版本冲突与审计历史。

## Docker

只启动统一平台：

```bash
docker compose up --build
```

启动采集基础设施、采集 API/worker/scheduler、Neo4j 和知识图谱 API：

```bash
docker compose --profile full up --build
```

| 服务 | 地址 |
|---|---|
| 统一平台与主 Dashboard | <http://localhost:8080> |
| 知识图谱 API / Dashboard | <http://localhost:8001/docs> / <http://localhost:8001/dashboard> |
| JD Source Hub | <http://localhost:8002/docs> |
| Neo4j Browser | <http://localhost:7474> |
| MinIO Console | <http://localhost:9001> |

先复制并修改 `.env.example` 中的本地密码。当前只完成 Compose 静态解析和离线测试，
不能据此宣称全栈镜像已经在干净机器验收。详细步骤和隐私边界见
[`docs/deployment.md`](docs/deployment.md)。

## 跨模块契约

`contracts/` 定义四个版本化 JSON Schema：

- `normalized_jd.schema.json`：规范化 JD 及原始记录血缘；
- `job_definition.schema.json`：必备/加分能力、证据和审核状态；
- `graph_payload.schema.json`：受控节点与关系增量；
- `resume_profile.schema.json`：不持久化简历原文的结构化画像。

统一血缘保留 `raw_job_id → raw_job_version_id → normalized_jd_id → evidence_id →
graph_job_key`。各服务内部原有哈希和 ID 规则没有被替换，由 `src/integration/` 维护
crosswalk。

## 核心算法保持不变

这次集成没有重写以下核心方法：

- 主线的规则优先标准化、否定语境技能匹配、三轮字典冻结和低置信复核；
- 新岗位发现的共现簇、社区拆分、六维评分、双模型裁决与历史遮罩；
- 既有岗位能力年度画像与新增/增强/弱化/持续核心判定；
- Source Hub 的 Adapter/Fetcher、身份与内容哈希、Outbox 同事务和可靠事件；
- RAG 的单次证据范围、技能验证门禁和 400/64 滑窗回退；
- 图谱模块的参数化 Cypher、稳定 posting key、批量写入与查询模板。

新增代码主要承担字段翻译、血缘、候选状态、简历闭环和统一展示。

## 验证状态

2026-07-25 的本地验证结果：

- 根主流程与新闭环 65 项通过（含 5 项 MinerU 接口、回退和隐私门禁测试）；
- JD Source Hub 离线 49 项通过，2 项 live 测试未运行；Ruff 通过，mypy 检查 63 个文件通过；
- 知识图谱 73 项通过；岗位定义 RAG 15 项通过；
- 合计 **202 项自动化测试通过**；
- 新增接口、简历、匹配、推荐和平台包的 line coverage 为 **83%**、branch coverage
  为 **63%**，coverage.py 综合值为 **79%**。

这些值是 `pyproject.toml` 当前限定范围的实测结果，不等于三个服务和全部旧算法的合并
覆盖率。题目最终提交仍应生成全生产路径覆盖率报告。完整命令与边界见
[`docs/verification/2026-07-25.md`](docs/verification/2026-07-25.md)。

## 研究结果与准确率边界

历史正式运行文档记录：2022—2026 原始记录 309,437 条，精确去重后 277,213 条；
V3 冻结字典含 94 个岗位、182 个技能、63 类职责和 13 类场景；发现“智能驾驶系统
工程师”和“机器人系统工程师”两个潜在独立岗位候选，并形成既有岗位能力变化候选。

但原始数据和正式全量输出没有完整提交到普通 Git；知识图谱的七个年度 CSV 在当前
检出中也是 Git LFS pointer。新克隆不能仅凭上述数字复现全量结论，数据可用性与授权
缺口已登记在 `data/manifests/raw_sources.json`。

当前可以诚实引用的开发指标是：

- V3 岗位大类准确率 92.67%；
- V3 核心技能 F1 69.52%；
- V4 候选核心技能 F1 71.86%；
- 简历提取和人岗匹配尚无独立金标准结果。

`data/evaluation/development/` 的 150+50 条共 200 条数据已经参与开发，不是盲测。
因此目前不得宣称 JD 解析、简历提取或人岗匹配达到题目要求的 90%。评分逐项问题见
[`docs/competition/2026-07-25_scorecard.md`](docs/competition/2026-07-25_scorecard.md)，
独立标注与防泄漏方案见 [`docs/competition/TEST_PLAN.md`](docs/competition/TEST_PLAN.md)。

## 目录导航

| 路径 | 内容 |
|---|---|
| `src/preprocessing/` | 字典自举、JD 清洗、规则抽取和受控 LLM 复核 |
| `src/discovery/`、`src/analytics/` | 新岗位发现、热度和既有岗位能力演化 |
| `src/integration/` | Source Hub、RAG、KG、可信度与 lineage 适配 |
| `src/resume/`、`src/matching/`、`src/recommendation/` | 简历—匹配—学习路径闭环 |
| `src/platform/` | FastAPI、静态 Dashboard 和人工审核库 |
| `services/jd-source-hub/` | 多源采集服务 |
| `services/rag-job-definition/` | 证据约束岗位定义 RAG |
| `services/knowledge-graph/` | Neo4j 构建、导入、查询与 Dashboard |
| `contracts/` | 跨模块 JSON Schema |
| `data/dictionaries/registry.json` | 唯一字典版本登记；`production` 为 V3 |
| `docs/project_docs/current/` | 原主线正式运行、评测和历史回测报告 |

项目的 API Key 和密码只从环境变量读取。简历原文默认只在请求内存中处理，返回的
证据片段会脱敏；当前审核 API 没有认证和租户隔离，只适合受信任的本地演示环境。
