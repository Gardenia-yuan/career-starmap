# 纯采集多来源数据入口设计

**日期：** 2026-08-04  
**目标分支：** `agent/jd-data-acquisition`  
**状态：** 已获用户设计批准，等待书面规格复核

## 1. 目标

把现有 JD Source Hub 收敛为“只采集、轻量字段整理、版本化保存、分来源读取、可靠通知下游”的数据入口。

运行时不执行技能抽取、岗位标准化、数据清洗、可信度评分、岗位演化、知识图谱、简历匹配或学习路径。仓库内已有离线研究代码可以保留作历史与独立分析，但 Source Hub 不调用它们。

系统采集四个主题范围：人工智能、大数据、智能系统、物联网。

## 2. 非目标与强制边界

- 不把 GitHub 仓库或论文伪装成招聘 JD。
- 不根据职位正文推测来源没有提供的公司、学历、经验、人数、薪资或日期。
- 不启用 Scrapling 的验证码求解、Cloudflare 挑战绕过、浏览器指纹隐藏、TLS 指纹伪装、代理轮换或隐蔽请求头。
- 不绕过登录、验证码、付费墙、访问控制、robots.txt 或来源条款。
- 不采集招聘者或求职者个人资料、Cookie、Authorization、聊天记录或 storage state。
- 不删除原始载荷、不可变版本、Outbox、任务、检查点、死信和审计能力。

## 3. 方案选择

采用“在现有 Source Hub 上原位扩展”的方案。

现有 FastAPI、PostgreSQL、Redis Streams、Celery、MinIO、Adapter、Fetcher、版本管理和 Outbox 继续使用。新增统一业务契约、Ashby/GitHub/论文适配器、批量上传、查询导出和两类下游事件。

不新建第二套爬虫服务，也不把所有结构化 API 改成 Scrapling 网页爬取。Greenhouse、Lever、Ashby、GitHub、arXiv 和 OpenAlex 优先使用官方公开 API；Scrapling 仅用于合规公开 HTML。

## 4. 逻辑架构

```text
Greenhouse / Lever / Ashby / BOSS公开页 / 本地上传
                    |
                    v
        Adapter -> Fetcher -> 原始载荷存储
                    |
                    v
       轻量字段映射 -> 校验 -> 版本与Outbox事务
                    |
          +---------+----------+
          |                    |
          v                    v
     JD查询/导出API       jd.collected事件
                               |
                               v
                         外部清洗解析模块

GitHub官方API / arXiv官方API / OpenAlex API
                    |
                    v
          趋势信号映射与版本化保存
                    |
          +---------+----------+
          |                    |
          v                    v
       趋势API       trend_signal.collected事件
```

## 5. JD 业务契约

每条 JD 的 `data` 对象固定提供以下字段。字段存在但来源未提供可靠值时返回 `null`，不省略字段。

| 中文字段 | 内部字段 | 类型 | 规则 |
|---|---|---|---|
| 岗位关键词 | `job_keyword` | string/null | 来源标签或触发采集的配置关键词，不从正文开放式推断 |
| 企业名称 | `company_name` | string/null | 来源明确字段或该 ATS 的固定企业配置 |
| 招聘岗位 | `job_title` | string/null | 来源职位标题 |
| 工作城市 | `work_city` | string/null | 来源结构化城市；只允许确定性地址拆分 |
| 工作区域 | `work_district` | string/null | 来源结构化区县；只允许确定性地址拆分 |
| 最低月薪 | `min_monthly_salary` | decimal/null | 明确薪资和周期才换算为月值 |
| 最高月薪 | `max_monthly_salary` | decimal/null | 明确薪资和周期才换算为月值 |
| 职位描述 | `job_description` | string/null | 来源正文转纯文本，不做语义提取 |
| 学历要求 | `education_requirement` | string/null | 仅来源明确字段或上传列 |
| 要求经验 | `experience_requirement` | string/null | 仅来源明确字段或上传列 |
| 招聘人数 | `recruitment_count` | integer/null | 仅来源明确字段或上传列 |
| 招聘类别 | `recruitment_category` | string/null | 来源 department/team/category/commitment 等直接映射 |
| 初级分类 | `primary_category` | string/null | 仅使用四类配置标签：人工智能、大数据、智能系统、物联网 |
| 公司地点 | `company_location` | string/null | 来源明确的公司地址 |
| 工作地点 | `work_location` | string/null | 来源完整工作地址或地点原文 |
| 招聘发布日期 | `published_at` | datetime/null | 来源明确日期，统一 ISO 8601 |
| 招聘结束日期 | `expires_at` | datetime/null | 来源明确日期，统一 ISO 8601 |
| 招聘发布年份 | `published_year` | integer/null | 只由 `published_at` 生成 |
| 招聘结束年份 | `expires_year` | integer/null | 只由 `expires_at` 生成 |
| 来源 | `source` | string | `greenhouse`、`lever`、`ashby`、`boss` 或 `local` |

响应的 `_meta` 与业务字段隔离，固定包含：

```text
record_id, raw_job_id, source_job_id, source_url, source_name,
salary_currency, salary_interval, matched_categories, raw_payload_uri,
version_number, fetched_at, identity_hash, content_hash,
missing_fields, fetch_warnings
```

薪资换算规则：月薪保持原值；年薪除以 12；周薪乘以 `52/12`；日薪乘以 `monthly_workdays`（默认 21.75）；时薪只有同时给出 `weekly_hours` 时才乘以 `weekly_hours * 52/12`。币种不转换，保存在 `_meta.salary_currency`。无法确定周期或币种时，月薪字段为 `null`，原始薪资仍保存在元数据和原始载荷中。

## 6. 趋势信号契约

GitHub 和论文使用独立 `TrendSignal`，字段固定为：

```text
signal_id, signal_type, title, summary, keywords, authors_or_org,
published_at, updated_at, categories, popularity, source_url,
source, source_record_id, fetched_at, raw_payload_uri
```

`signal_type` 取 `repository`、`release` 或 `paper`。GitHub 热度只保存官方 API 返回的 stars、forks、watchers、release 时间等原始指标；论文热度只保存来源提供的被引量或版本信息。不把这些指标解释成岗位需求。

## 7. 数据源

### 7.1 Greenhouse

使用公开 Job Board API。Adapter 映射职位 ID、标题、企业配置、地点、正文、部门、发布日期及 API 明确提供的其他字段。

### 7.2 Lever

使用公开 Postings API。Adapter 映射职位 ID、标题、团队配置、categories、工作地点、commitment、正文、创建日期和公开薪资字段。

### 7.3 Ashby

使用官方公开接口：

```text
GET https://api.ashbyhq.com/posting-api/job-board/{job_board_name}?includeCompensation=true
```

只保存 `isListed=true` 的公开职位。使用 title、location、secondaryLocations、department、team、jobUrl、publishedAt 和 compensation；不调用需要 `jobsRead` 私钥的内部接口作为默认来源。

### 7.4 BOSS

BOSS Adapter 默认关闭，必须显式配置公开 URL、主题关键词、城市、页数上限和合规确认开关。Fetcher 使用可识别 User-Agent、robots.txt、低并发、限速、超时和响应大小限制。

公开静态页可用 Scrapling `AsyncFetcher`；确实需要 JavaScript 且仍公开可访问时可用不带 stealth 的 `DynamicFetcher`。发现登录、验证码、人机验证、访问异常、401 或 403 时立即标记 `blocked`，不进入自动绕过流程。

### 7.5 GitHub

使用官方 REST Search、Repositories 和 Releases API。只读取公开仓库；`GITHUB_TOKEN` 可选，用于提高官方 API 限额，不写入数据库、事件或日志。查询由四类主题关键词、语言、更新时间和最小热度配置组成。

### 7.6 论文

第一阶段同时支持 arXiv 和 OpenAlex。arXiv 使用 Atom API，分页请求之间至少间隔 3 秒，同一查询结果按日期缓存；OpenAlex 使用 Works API。只保存元数据、摘要、分类、作者、日期和链接，不下载受限制全文。

### 7.7 本地上传

上传接口接受 CSV、XLSX、JSON、JSONL，以及只含这些格式的 ZIP。上传最大尺寸、ZIP 解压总量、压缩比、文件数和单文件行数均由配置限制。ZIP 拒绝绝对路径、`..` 路径、符号链接和未知后缀。

上传列支持中文字段和对应英文字段。每行独立校验；坏行进入拒绝明细，不阻断其余有效行。上传内容仍经过 identity/content hash、不可变版本和 Outbox，不提供绕过去重与审计的直接数据库写入。

## 8. 存储和迁移

保留 `RawJob` 与 `RawJobVersion`。通过 Alembic 为 `raw_job_versions` 增加上述业务字段和必要索引；旧的 `title_raw/company_raw/...` 保留兼容和审计。新增 `trend_signals` 与 `trend_signal_versions` 表，使用与 JD 相同的 identity/content hash 和不可变版本原则。

索引至少覆盖：

```text
source_id, published_year, primary_category, work_city,
job_title, created_at, trend signal source/type/published_at
```

原始 HTML、JSON、Atom XML 或上传文件先进入 MinIO/本地对象存储，数据库保存 URI、结构化轻量字段、哈希和版本。

## 9. API

### 9.1 JD 查询与导出

```text
GET /api/v1/jds
GET /api/v1/jds/{record_id}
GET /api/v1/jds/export?format=jsonl|csv&field_style=zh|en
GET /api/v1/feeds/greenhouse/jds
GET /api/v1/feeds/lever/jds
GET /api/v1/feeds/ashby/jds
GET /api/v1/feeds/boss/jds
GET /api/v1/feeds/local/jds
```

列表接口支持 `source`、`keyword`、`primary_category`、`city`、`published_year`、`offset` 和 `limit`。默认只返回各岗位最新版本；`include_history=true` 时返回历史版本。

JSON 默认使用英文稳定键；`field_style=zh` 使用用户指定的中文字段名。CSV 默认使用中文表头和 UTF-8 BOM，便于 Excel 打开。

### 9.2 上传

```text
POST /api/v1/uploads/jds
GET  /api/v1/uploads/{upload_id}
```

上传结果包含总行数、成功、拒绝、重复、新建、更新和逐行安全错误摘要。

### 9.3 趋势信号

```text
GET /api/v1/signals/github
GET /api/v1/signals/papers
GET /api/v1/signals/github/export?format=jsonl|csv
GET /api/v1/signals/papers/export?format=jsonl|csv
```

### 9.4 既有运维接口

保留来源 CRUD、启停、立即运行、批次、任务、检查点、事件、死信、指标、健康和原始载荷读取。Agent 状态只把 `DataAcquisitionAgent` 标记为本服务已实现；清洗等下游能力标记为 `external`，不再暴露会误导用户的本地处理承诺。

## 10. 下游事件契约

JD 版本与 Outbox 继续在同一数据库事务写入。成功创建或更新后发布：

```json
{
  "event_type": "jd.collected",
  "record_id": "version_xxx",
  "raw_job_id": "job_xxx",
  "source": "greenhouse",
  "schema_version": "2.0"
}
```

目标 Redis Stream 为 `jd.collected.events`。重复且内容未变化的岗位不产生新事件。

趋势信号发布到 `trend_signal.collected.events`：

```json
{
  "event_type": "trend_signal.collected",
  "signal_id": "signal_version_xxx",
  "source": "github",
  "signal_type": "repository",
  "schema_version": "1.0"
}
```

下游消费者只接收 ID，通过 API 获取稳定记录；事件不携带完整职位描述或原始载荷。下游持久化成功后再 XACK，使用 Outbox ID 作为幂等键。

## 11. 错误处理

- 429：读取 `Retry-After` 并有限重试。
- 网络超时和 5xx：指数退避，超过上限进入死信。
- 401/403、登录、验证码、robots 禁止：立即 `blocked`，不自动重试绕过。
- 页面字段缺失：记录 `partial`、`missing_fields` 和解析诊断；不伪造字段。
- 页面结构完全失效：记录 Adapter 版本、来源、目标和安全诊断，不记录敏感响应头。
- 上传坏行：记录行号和字段错误，其余行继续。
- API 列表和导出使用上限、分页和流式响应，避免把全库装入内存。

## 12. 测试策略

所有功能按测试驱动实现。测试使用离线 fixture，不访问真实网站。

必须覆盖：

1. 20 个 JD 字段始终存在，缺失值为 `null`。
2. 中文/英文字段序列化和 CSV 中文表头。
3. 日期、年份及可证明的薪资周期换算。
4. Greenhouse、Lever、Ashby 映射。
5. BOSS 公开页映射，以及验证码、登录和访问拒绝阻断。
6. GitHub repository/release、arXiv Atom、OpenAlex works 映射。
7. CSV、XLSX、JSON、JSONL、ZIP 上传与逐行拒绝。
8. ZIP 路径穿越、压缩炸弹、未知类型和体积限制。
9. identity/content hash、重复不建版本、正文改变新建版本。
10. JD 与趋势信号使用不同表、API 和 Redis Stream。
11. 来源筛选、主题筛选、城市、年份、分页、最新版本和历史版本。
12. JSONL/CSV 流式导出。
13. migration 在 PostgreSQL 和 SQLite 测试环境可执行。
14. OpenAPI 包含全部新增接口和模型。
15. Ruff、mypy 和非 live pytest 全部通过。

Live 测试必须显式设置开关，只验证官方公开 API 或用户已确认的公开 BOSS URL；普通 CI 永不访问真实来源。

## 13. 验收标准

- Docker Compose 能启动 API、Worker、Scheduler、PostgreSQL、Redis 和 MinIO。
- `/health/ready` 同时确认数据库、Redis 和对象存储。
- Greenhouse、Lever、Ashby、本地上传能够通过离线测试产生统一 JD 契约。
- BOSS 在公开 fixture 上能解析，在验证码/登录/拒绝 fixture 上安全停止。
- GitHub、arXiv、OpenAlex 产生独立趋势信号，不出现在 JD 查询中。
- 所有分来源接口、统一接口、导出接口和上传接口出现在 Swagger。
- `jd.collected.events` 可以被外部清洗模块消费；`trend_signal.collected.events` 与之隔离。
- 未提供可靠值的业务字段是 `null`，不存在编造数据。
- README、`.env.example`、部署、API、数据契约和下游接入文档与实现一致。
