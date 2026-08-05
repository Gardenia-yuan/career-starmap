# 测试

普通测试运行 `uv run pytest -m "not live" -q`，禁止公网。覆盖率运行 `uv run pytest -m "not live" --cov=app --cov-report=term-missing`。Live 测试必须显式开关和公开授权 URL，失败不应阻断普通 CI。Ruff 与 mypy 命令见 Makefile。

扩容回归测试使用本地伪造响应验证 Lever 分页断点、Ashby 单次列表请求、Redis 共享限流、完整批次岗位关闭判断、10,000 行 JSONL 分批导入、行级错误隔离、许可证追溯和统计口径。它们不访问真实 ATS，也不消耗 GitHub/OpenAlex 配额。
