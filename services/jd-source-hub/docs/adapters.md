# Adapter 指南

Adapter 只做目标发现、请求构建、来源字段浅层映射。已提供 Greenhouse、Lever、Configurable HTML、Generic JobPosting JSON-LD、BOSS Public 和 File Import。新增 Adapter 不得复制通用 HTTP、存储、版本或重试逻辑，也不得调用 LLM。

公开静态网页可在 `ConfigurableHTMLAdapter` 或 `GenericJobPostingAdapter` 配置 `fetcher_type: scrapling`。Scrapling 只替换传输与 HTML 获取能力，原文存储、候选映射、校验、版本和 Outbox 仍走统一服务。该抓取器始终尊重 robots.txt，不接受非 GET 请求，不启用 stealth headers、浏览器指纹模拟、代理或访问控制绕过；公开 ATS JSON API 继续使用 `http`，无需为了“统一技术栈”把结构化 API 改成网页抓取。
