# 职海星图：多源 JD 数据采集层实施计划

最后更新：2026-07-24

## 验收策略

- 生产路径：PostgreSQL 16、Redis Streams、MinIO、Celery、Playwright。
- 离线路径：SQLite、内存事件发布器、LocalObjectStorage、Fixture/Mock。
- 所有普通测试禁止访问公网；Live 测试仅由显式环境变量启用。
- 每阶段完成后运行对应测试，命令和真实结果记录在本文件末尾。

## 阶段状态

- [x] 阶段 0：读取需求、检查仓库（空仓库）并确定默认设计。
- [x] 阶段 1：项目初始化、配置、日志、数据库、Alembic。
- [x] 阶段 2：领域模型、Agent 协议、哈希、校验、对象存储。
- [x] 阶段 3：Fetcher、Adapter Registry、来源检查点、来源锁。
- [x] 阶段 4：Greenhouse、Lever、YAML HTML、JSON-LD、BOSS、文件 Adapter。
- [x] 阶段 5：版本事务、Outbox、Redis Streams、批次汇总。
- [x] 阶段 6：Celery、调度器、FastAPI 接口、LangGraph。
- [x] 阶段 7：Docker Compose、种子、Demo、中文文档。
- [x] 阶段 8：pytest、Ruff、mypy、覆盖率及最终修复。

## 当前状态

实现和离线验证已完成。普通测试、lint、format、mypy、migration、种子与离线 Demo 均已真实通过。Docker Compose 配置校验通过，但镜像构建因本机 Docker daemon 未运行而未完成；真实外部来源和 BOSS Live 未执行。

## 实际执行记录

| 阶段 | 命令 | 结果 |
|---|---|---|
| 0 | `wc -l .../pasted-text.txt`、`rg --files` | 需求共 1726 行；仓库为空 |
| 1 | `uv sync --all-groups` | 成功，安装 99 个包并以 editable 模式安装项目 |
| 1 | `DATABASE_URL=sqlite+aiosqlite:////private/tmp/... uv run alembic upgrade head` | 成功应用 revision `0001`，创建 10 张表 |
| 2–6 | `uv run python -c 'from app.main import app; ...'` | OpenAPI 成功生成，共 33 个路径 |
| 2–6 | `uv run pytest -m "not live" -q` | 48 passed，2 个 live 测试 deselected |
| 7 | `uv run python scripts/seed_sources.py` | 成功，幂等写入 6 个来源定义 |
| 7 | `uv run python scripts/run_demo_collection.py` | 成功，created/duplicate/updated，2 个版本，4 条 Stream 兼容消息 |
| 7 | `docker compose config -q` | 成功，Compose 配置有效 |
| 7 | `docker compose build api` | 未完成：本机 Docker daemon socket 不存在；未声称镜像已构建 |
| 8 | `uv run ruff check .` | All checks passed |
| 8 | `uv run ruff format --check .` | 95 files already formatted |
| 8 | `uv run mypy app` | Success: no issues found in 63 source files |
| 8 | `uv run pytest -m "not live" --cov=app --cov-report=term-missing` | 48 passed，2 deselected，总覆盖率 81% |
