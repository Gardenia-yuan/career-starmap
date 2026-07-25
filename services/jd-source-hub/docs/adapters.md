# Adapter 指南

Adapter 只做目标发现、请求构建、来源字段浅层映射。已提供 Greenhouse、Lever、Configurable HTML、Generic JobPosting JSON-LD、BOSS Public 和 File Import。新增 Adapter 不得复制通用 HTTP、存储、版本或重试逻辑，也不得调用 LLM。
