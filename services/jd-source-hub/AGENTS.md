# 工程长期规则

1. 七层架构的前四层采用 Multi-Agent；当前只完整实现 DataAcquisitionAgent。
2. Adapter 只做发现、请求构建和浅层字段映射，不做技能、岗位或能力语义分析。
3. 外部请求必须有超时、来源级限流、并发限制和响应体上限。
4. 新功能必须添加离线测试；数据库变更必须添加 Alembic migration。
5. 原始内容进入对象存储，数据库仅保存索引、浅层字段、版本和对象 URI。
6. 岗位版本与 Outbox Event 必须在同一数据库事务写入。
7. 可靠事件使用 Redis Streams，不使用 Redis Pub/Sub。
8. 不绕过验证码、登录、付费墙或访问控制，不实现反检测。
9. 日志和事件不得包含凭据、Authorization、Cookie、Token 或 storage state。
10. 普通测试不得访问真实外部网站，代码必须通过 Ruff、mypy 和 pytest。
