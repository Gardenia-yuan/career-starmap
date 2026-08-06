# 你需要配置的内容

配置文件是本目录的 `.env`。如果还没有它，执行：

```bash
cp .env.example .env
open -e .env
```

## 立即可用，不需要账号

- Greenhouse 公共种子：`ENABLE_PUBLIC_SOURCES=true`
- Lever 公共种子：`ENABLE_PUBLIC_SOURCES=true`
- 本地上传：始终启用
- arXiv：`ENABLE_TREND_SOURCES=true`
- GitHub：不填 Token 也能使用公开未认证额度

## 本地大文件上传：默认已经扩到 500 MiB

服务目录的 `.env` 应保留以下值；本次已经替你写好，无需申请账号：

```dotenv
UPLOAD_MAX_BYTES=524288000
UPLOAD_BUFFERED_MAX_BYTES=26214400
UPLOAD_STREAM_CHUNK_BYTES=8388608
UPLOAD_CHUNK_SIZE=500
```

CSV、JSONL 单文件最多 500 MiB，并使用流式暂存和解析。XLSX、JSON、ZIP 仍最多 25 MiB，因为这些格式需要整体载入解析器；ZIP 解压总量最多 100 MiB。修改 `.env` 后要执行 `docker compose up -d --build api worker scheduler` 才会在容器中生效。建议为一次 500 MiB 上传至少预留 2 GiB 磁盘空间。

## 多企业 ATS：主要维护一个 YAML 文件

编辑 `configs/jd_boards.yaml` 可以增加 Greenhouse、Lever 或 Ashby 企业板。只填写企业公开招聘 URL 中已经确认的 board/site 标识，不要猜。保存后执行：

```bash
docker compose exec api uv run --no-sync python -m scripts.seed_sources
```

`ENABLE_PUBLIC_SOURCES=true` 是总开关；单个条目的 `enabled: false` 可以单独关闭。真实请求会执行 Redis 共享限流，多个 worker 不会各自重复计算额度。

## Ashby：旧环境变量仍兼容

如果企业招聘页面是 `https://jobs.ashbyhq.com/acme`：

```dotenv
ASHBY_BOARD_NAME=acme
ASHBY_COMPANY=企业显示名称
```

`ASHBY_BOARD_NAME` 就是 URL 中 `jobs.ashbyhq.com/` 后面的第一段。系统只允许调用官方 `api.ashbyhq.com/posting-api/job-board/{board}`，不会把任意 URL 当成 Ashby API。

新企业优先写入 `configs/jd_boards.yaml`；这两个变量只用于覆盖内置的兼容来源 `ashby_configured_public`。

修改后重新运行：

```bash
docker compose up -d --build api worker scheduler
```

## GitHub：Token 可选

不填 `GITHUB_TOKEN` 可以采集公开仓库，但官方搜索额度较低。如果需要更稳定的合法额度，可在 GitHub 的 Developer settings 创建只读 token；本项目只需要读取公开仓库搜索结果，不需要写仓库权限。

```dotenv
GITHUB_TOKEN=你的token
```

不要把 `.env` 提交到 Git，也不要把 Token 发到聊天、截图或日志里。

## OpenAlex：必须配置免费 API key

```dotenv
OPENALEX_API_KEY=你从OpenAlex设置页面复制的key
```

1. 登录 `https://openalex.org/settings/api` 获取 API key。
2. 只把 key 写入本目录的 `.env`，不要写入 `.env.example`。
3. 保持 `ENABLE_TREND_SOURCES=true`，然后重新启动 API、worker 和 scheduler。

程序使用 OpenAlex 官方要求的 `api_key` 查询参数，并会在结构化日志中对 `api_key` 脱敏。不要把 key 提交到 Git，也不要发送到聊天、截图或日志。

`OPENALEX_MAILTO` 是 2026 年 2 月以前 polite-pool 机制的旧配置。它仍可留在旧 `.env` 中以避免配置迁移报错，但 OpenAlex 已忽略 `mailto`，本服务也不会再发送它；新配置请留空：

```dotenv
OPENALEX_MAILTO=
```

## BOSS：必须先确认公开访问授权

只有同时满足以下条件才启用：

1. URL 是无需登录即可访问的公开招聘列表页。
2. 你有权进行自动访问，并确认 robots.txt、服务条款和适用法律允许。
3. 不提供 Cookie、账号、验证码服务、代理池或设备指纹。

然后填写：

```dotenv
ENABLE_BOSS_LIVE=true
BOSS_PUBLIC_URL=https://你有权访问的公开列表页
BOSS_KEYWORDS=人工智能,大数据,智能系统,物联网
BOSS_CITY=上海
```

没有 `BOSS_PUBLIC_URL` 时，即使误填 `ENABLE_BOSS_LIVE=true`，种子脚本也会保持关闭。遇到 401、403、登录页或验证码时采集会停止，不会绕过。

## GitHub/Kaggle 历史 JD 数据集

本服务不要求 Kaggle API key，也不会自动执行未知下载链接。请先确认数据集许可证允许比赛研究使用，再下载 CSV、XLSX、JSON、JSONL 或安全 ZIP，通过 `/docs` 的 `POST /api/v1/uploads/jds` 上传，并填写数据集名称、原始页面 URL、许可证、下载日期和数据时间范围。大于 25 MiB 的数据集请优先转换为 CSV 或 JSONL，才能使用 500 MiB 上限。

优先选择包含国内企业、城市、发布日期和完整职位描述的数据集。发布日期缺失的记录可以进入历史语料库，但不会计入统计接口的“当前或近期 JD”目标。上传接口返回后，用 `GET /api/v1/uploads/{upload_id}` 等待 `completed`；若为 `failed`，排除依赖故障后调用 `POST /api/v1/uploads/{upload_id}/retry` 断点继续。完成后下载错误 CSV，人工检查拒绝行和许可证信息。

## 生产环境还需要运维值

- PostgreSQL 地址、账号、备份和高可用策略
- Redis 地址、持久化、TLS 和高可用策略
- MinIO/S3 地址、bucket、访问密钥、加密和生命周期
- API 域名、TLS、访问认证、网络边界和监控告警
- 原始数据、版本、日志和死信的保留期限

`.env.example` 里的数据库和 MinIO 密码只适合本机开发，生产环境必须替换。
