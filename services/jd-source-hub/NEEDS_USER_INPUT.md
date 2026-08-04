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
- OpenAlex：`ENABLE_TREND_SOURCES=true`
- GitHub：不填 Token 也能使用公开未认证额度

## Ashby：需要两个值

如果企业招聘页面是 `https://jobs.ashbyhq.com/acme`：

```dotenv
ASHBY_BOARD_NAME=acme
ASHBY_COMPANY=企业显示名称
```

`ASHBY_BOARD_NAME` 就是 URL 中 `jobs.ashbyhq.com/` 后面的第一段。系统只允许调用官方 `api.ashbyhq.com/posting-api/job-board/{board}`，不会把任意 URL 当成 Ashby API。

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

## OpenAlex：建议填写邮箱

```dotenv
OPENALEX_MAILTO=你的联系邮箱
```

这是 OpenAlex 的 polite-pool 身份，不是密码。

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

## 生产环境还需要运维值

- PostgreSQL 地址、账号、备份和高可用策略
- Redis 地址、持久化、TLS 和高可用策略
- MinIO/S3 地址、bucket、访问密钥、加密和生命周期
- API 域名、TLS、访问认证、网络边界和监控告警
- 原始数据、版本、日志和死信的保留期限

`.env.example` 里的数据库和 MinIO 密码只适合本机开发，生产环境必须替换。
