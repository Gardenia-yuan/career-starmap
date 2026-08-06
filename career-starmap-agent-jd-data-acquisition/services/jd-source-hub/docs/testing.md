# 测试

普通测试运行 `uv run pytest -m "not live" -q`，禁止公网。覆盖率运行 `uv run pytest -m "not live" --cov=app --cov-report=term-missing`。Live 测试必须显式开关和公开授权 URL，失败不应阻断普通 CI。Ruff 与 mypy 命令见 Makefile。
