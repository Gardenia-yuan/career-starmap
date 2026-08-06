# 故障排查

- ready 503：分别检查 DATABASE_URL、REDIS_URL 与对象存储目录/bucket。
- source_disabled：先启用来源。
- source_already_running：等待当前批次终态或检查分布式锁 TTL。
- captcha/login/access_denied：不要重试绕过，停用来源并人工确认公开访问策略。
- parser error：查看 parser_diagnostics 和保存的原始对象，在 Fixture 中复现后升级 adapter_version。
