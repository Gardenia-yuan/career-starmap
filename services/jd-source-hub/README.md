# 职海星图：只采集、不清洗的多来源数据服务

这个目录是项目的“数据入口”。它只做四件事：从允许的渠道获取数据、保存原始响应、做非常简单且确定的字段整理、通过 API/Redis Stream 交给你已有的清洗解析模块。

它不会做岗位标准化、技能抽取、公司实体合并、跨来源去重、可信度评分、知识图谱、简历匹配或学习路径。GitHub 和论文也不会冒充招聘岗位，而是单独保存为“趋势信号”。

## 当前渠道

| 渠道 | 数据类型 | 获取方式 | 默认状态 | 你要提供什么 |
|---|---|---|---|---|
| Greenhouse | JD | 官方公开 Job Board API | Docker 默认启用公共种子 | 通常不用配置；新增企业时填 board API |
| Lever | JD | 官方公开 postings API | Docker 默认启用公共种子 | 通常不用配置；新增企业时填 site 名称 |
| Ashby | JD | 官方 Public Job Posting API | 等待配置 | `ASHBY_BOARD_NAME` 和企业名 |
| BOSS 直聘 | JD | 公开页面 + 安全 Scrapling | 默认关闭 | 有权访问的公开 URL、关键词、城市及合规确认 |
| 本地上传 | JD | CSV/XLSX/JSON/JSONL/安全 ZIP | 启用 | 上传文件 |
| GitHub | 趋势信号 | 官方 REST Search API | Docker 默认启用 | Token 可选 |
| arXiv | 趋势信号 | 官方 Atom API | Docker 默认启用 | 不需要密钥 |
| OpenAlex | 趋势信号 | 官方 API，使用 `api_key` 查询参数 | 配置 API key 后可用 | `OPENALEX_API_KEY`（必填） |

BOSS 使用 Scrapling 只是为了稳定获取公开 HTML，不启用 stealth headers、浏览器指纹伪装、代理或反检测。遇到 robots.txt 禁止、401、403、登录页或验证码会停止，不会绕过。

## JD 的固定 20 个字段

所有 JD 查询和导出都固定包含以下字段；来源没有提供的字段返回 `null`，系统不会猜：

```text
岗位关键词  企业名称  招聘岗位  工作城市  工作区域
最低月薪    最高月薪  职位描述  学历要求  要求经验
招聘人数    招聘类别  初级分类  公司地点  工作地点
招聘发布日期 招聘结束日期 招聘发布年份 招聘结束年份 来源
```

薪资只做机械单位换算，不换汇：年薪除以 12、周薪乘以 52/12、日薪乘以配置的月工作日；时薪只有来源明确给出每周工时时才换算。币种和原始周期放在 `_meta`。

`初级分类` 只可能是人工智能、大数据、智能系统、物联网之一。它由配置关键词做确定性匹配；同时匹配多个主题时主分类保持 `null`，全部命中项放在 `_meta.matched_categories`。

## 电脑小白推荐启动方法：Docker

先安装并打开 Docker Desktop。然后打开“终端”，逐行复制下面命令：

```bash
cd /Users/yuro/Desktop/career-starmap/services/jd-source-hub
cp .env.example .env
open -e .env
```

第三条命令会用文本编辑器打开 `.env`。至少检查以下内容：

```dotenv
ENABLE_PUBLIC_SOURCES=true
ENABLE_TREND_SOURCES=true
ASHBY_BOARD_NAME=
ASHBY_COMPANY=
GITHUB_TOKEN=
OPENALEX_API_KEY=
# 已弃用，仅为兼容旧 .env 保留；不会发送给 OpenAlex
OPENALEX_MAILTO=
ENABLE_BOSS_LIVE=false
BOSS_PUBLIC_URL=
```

### Docker Compose 到底读取哪个 `.env`

- `docker-compose.yml` 的 `env_file` 明确读取本服务目录下的 `.env.example`，然后读取可选的 `.env`；同名变量以后一份 `.env` 为准，并传入 API、worker 和 scheduler 容器。
- 仓库根目录的 `.env` 不会被整份传入 JD Source Hub 容器，根目录的 `.env.example` 也不会被 Compose 自动读取。
- Compose 在处理 `${变量:-默认值}` 时会先做 CLI 插值。为避免启动目录带来的歧义，请先 `cd services/jd-source-hub` 再运行命令；也可以显式使用 `docker compose --env-file .env up --build`。
- 对 API、worker 和 scheduler 而言，`environment` 的值优先于 `env_file`。这三个服务当前只显式覆盖 `ENABLE_PUBLIC_SOURCES` 和 `ENABLE_TREND_SOURCES`，默认都是 `true`。

scheduler 没有单独的周期环境变量：它读取 `CELERY_BROKER_URL`、`CELERY_RESULT_BACKEND` 及业务依赖配置；当前三个 Beat 周期固定在代码中，分别为 60、60 和 600 秒。请求超时、响应体上限、并发、重试和上传限制属于服务现有的安全配置，均已列在服务级 `.env.example` 中。

OpenAlex 自 2026 年 2 月起要求 API key。请从 `https://openalex.org/settings/api` 获取免费 key，写入服务目录 `.env` 的 `OPENALEX_API_KEY`。程序会把它作为 `api_key` 查询参数发送给 OpenAlex，并在结构化日志中脱敏。`OPENALEX_MAILTO` 只为旧配置兼容而保留，OpenAlex 已忽略该参数，本服务不会再发送它。

填写说明见 [NEEDS_USER_INPUT.md](NEEDS_USER_INPUT.md)。保存文件后启动：

```bash
docker compose up --build
```

第一次构建可能要几分钟。看到 API、worker、scheduler 都在输出日志后，浏览器打开：

- API 操作页面：`http://localhost:8000/docs`
- 存活检查：`http://localhost:8000/health/live`
- MinIO 原始文件控制台：`http://localhost:9001`

停止项目：

```bash
docker compose down
```

只停止容器不会删除数据库。只有你明确想删除所有本地数据库和原始文件时才使用 `docker compose down -v`。

## 启动采集

容器启动时会执行数据库迁移并写入渠道配置。scheduler 会按周期运行已启用渠道。也可以在 `http://localhost:8000/docs` 中：

1. 打开 `GET /api/v1/sources`，点击 “Try it out” 和 “Execute”。
2. 找到需要运行的来源，复制它的 `id`。
3. 打开 `POST /api/v1/sources/{source_id}/run`，粘贴 ID 并执行。
4. 用 `GET /api/v1/batches` 查看批次，用 `GET /api/v1/jds` 查看 JD。

命令行等价示例：

```bash
curl http://localhost:8000/api/v1/sources
curl -X POST http://localhost:8000/api/v1/sources/这里替换成来源ID/run
```

## 上传你自己的 JD 文件

CSV/XLSX 可以使用中文 20 字段或对应英文名。JSON 可以是一个对象或对象数组；JSONL 每行一个对象；ZIP 只能包含这四种格式。

在 API 操作页面执行 `POST /api/v1/uploads/jds` 最简单。命令行示例：

```bash
curl -X POST http://localhost:8000/api/v1/uploads/jds \
  -F "file=@/你的文件路径/jobs.xlsx"
```

接口返回 `upload_id` 和 `status_url`，再查询：

```bash
curl http://localhost:8000/api/v1/uploads/这里替换成upload_id
```

原文件只保存一次；每行成为一个独立 JD 版本。未知列保留在原始结构中，但不会擅自变成业务字段。缺少招聘岗位的行会被拒绝并显示行号。

## 给下游清洗模块使用的接口

统一 JD：

```text
GET /api/v1/jds
GET /api/v1/jds/{record_id}
GET /api/v1/jds/export?format=jsonl|csv&field_style=en|zh
```

按来源 JD：

```text
GET /api/v1/feeds/greenhouse/jds
GET /api/v1/feeds/lever/jds
GET /api/v1/feeds/ashby/jds
GET /api/v1/feeds/boss/jds
GET /api/v1/feeds/local/jds
```

可用筛选参数：`source`、`keyword`、`primary_category`、`city`、`published_year`、`offset`、`limit`、`include_history`。JSON 默认英文键；加 `field_style=zh` 使用中文键。CSV 使用 UTF-8 BOM，Excel 可直接打开。

趋势信号：

```text
GET /api/v1/signals/github
GET /api/v1/signals/papers
GET /api/v1/signals/github/export?format=jsonl|csv
GET /api/v1/signals/papers/export?format=jsonl|csv
```

下游也可以消费 Redis Streams：

| Stream | 事件 | Schema | 含义 |
|---|---|---|---|
| `jd.collected.events` | `jd.collected` | `2.0` | 一个 JD 新版本已落库 |
| `trend_signal.collected.events` | `trend_signal.collected` | `1.0` | 一个趋势信号新版本已落库 |

事件只携带 ID、来源、版本和时间；完整字段由 API/数据库读取，原始 JSON/HTML/文件由 `raw_payload_uri` 读取。下游必须以 `outbox_event_id` 做幂等，持久化成功后再 `XACK`。

## 不用 Docker的开发启动

这个方式适合开发人员。需要 Python 3.12 和 uv；完整后台采集仍需要 Redis，PostgreSQL/MinIO 可以按配置替换。

```bash
cd /Users/yuro/Desktop/career-starmap/services/jd-source-hub
cp .env.example .env
uv sync --all-extras --all-groups
uv run alembic upgrade head
uv run python scripts/seed_sources.py
uv run uvicorn app.main:app --reload
```

另开一个终端运行 worker 和 scheduler：

```bash
uv run celery -A app.workers.celery_app:celery_app worker -l INFO
uv run celery -A app.workers.celery_app:celery_app beat -l INFO
```

## 开发验证

```bash
UV_CACHE_DIR=/tmp/career-starmap-uv uv run ruff check .
UV_CACHE_DIR=/tmp/career-starmap-uv uv run ruff format --check .
UV_CACHE_DIR=/tmp/career-starmap-uv uv run mypy app
UV_CACHE_DIR=/tmp/career-starmap-uv uv run pytest -m "not live" -q
```

离线测试不访问公网。Live 测试必须显式设置开关和授权 URL。

更多技术说明见 [API](docs/api.md)、[Adapter](docs/adapters.md)、[事件流](docs/outbox-and-streams.md)、[合规](docs/compliance.md) 和 [下游接入](docs/next-agent-integration.md)。
