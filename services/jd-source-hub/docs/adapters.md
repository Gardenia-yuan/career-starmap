# Adapter 指南

Adapter 只做目标发现、请求构建和确定性浅层映射，不调用 LLM，不做实体标准化、技能抽取或跨来源去重。

| Adapter | 数据 | 传输 | 说明 |
|---|---|---|---|
| `greenhouse` | JD | HTTP | Greenhouse 公开 Job Board API |
| `lever` | JD | HTTP | Lever 公开 postings API |
| `ashby` | JD | HTTP | Ashby 官方 Public Job Posting API；只允许官方 host |
| `boss_public` | JD | safe Scrapling | 公开授权页面；robots、限速、无伪装，挑战即停止 |
| `file_import` | JD | 本地 | CSV/XLSX/JSON/JSONL/安全 ZIP |
| `github_search` | 趋势 | HTTP | GitHub REST Search/Repository API |
| `arxiv` | 趋势 | HTTP | arXiv Atom API，配置 3 秒礼貌间隔 |
| `openalex` | 趋势 | HTTP | OpenAlex API；必须配置 API key，通过 `api_key` 查询参数认证；`mailto` 已弃用且不发送 |

ATS 数值薪资只按明确周期做月化，不换汇。日期只接受明确格式。主题分类只使用配置关键词。无法可靠映射的字段留空。

## 多企业注册表与分页

`configs/jd_boards.yaml` 是 Greenhouse、Lever、Ashby 的版本化注册表。加载时拒绝重复来源名、未知 ATS、路径字符和越界限流值。Lever 使用官方 `skip/limit` 分页，每页原始响应、任务和检查点落库后才推进偏移量；失败重试从最后成功偏移量继续。Ashby 的公开 API 一次返回整个招聘板，发现阶段只请求一次，每个岗位任务复用同一原始列表 URI 和嵌入的单条岗位 JSON。

`configs/job_families.yaml` 只做确定性的岗位族浅层命中。实际技能抽取、岗位标准化和跨来源合并属于下游模块。

Scrapling 包装层固定 `stealthy_headers=False`、`impersonate=None`，使用可识别 User-Agent、safe 重定向、robots.txt、频率/并发/响应大小限制。禁止登录/CAPTCHA/访问控制绕过、凭据注入、账号池、代理池或反检测。
