# 2026-07-30 持续采集与自动消费者验证记录

## 已执行验证

| 项目 | 结果 |
|---|---|
| 根项目单元/集成测试 | 96 项通过 |
| Source Hub 离线测试 | 55 项通过，2 项 live test 未运行 |
| 根配置范围 coverage | statement/line 84.94%，branch 66.67%，综合 81.31% |
| Source Hub Ruff | 通过，80 个 Python 文件格式检查通过 |
| Source Hub mypy | 64 个源文件通过 |
| 前端 JavaScript 语法 | `node --check` 通过 |
| Docker Compose 静态配置 | 默认与 `full` profile 均通过 |
| 根平台实际 HTTP 冒烟 | `/health`、管道状态、规范化列表和首页均返回 200 |
| 根与 Source Hub lock | `uv lock --check` 通过 |

## 公开入口只读核验

本次只读取 ATS 列表接口，没有运行正式采集批次：

| 入口 | HTTP | 当时列表数量 |
|---|---:|---:|
| Figure AI Greenhouse | 200 | 123 |
| RIVR Lever | 200 | 27 |
| Field AI Lever | 200 | 114 |
| Burro Lever | 200 | 3 |

数量是 2026-07-30 请求时 ATS 返回的全部职位数，不是四领域过滤后的 JD 数，也不是已保存
到本项目的数据量。Shield AI Scrapling 来源沿用 2026-07-29 小样本证据，本次未再次抓取。

## 尚未完成的运行验收

- 当前机器的 Docker daemon 未运行，因此没有执行 `full` profile 镜像构建和多容器端到端
  批次，也没有制造 Redis/Source Hub 故障验证跨进程恢复。
- 当前会话没有可连接的内置浏览器；HTML/JavaScript 契约通过，但没有桌面/移动视觉截图。
- 未开启大规模外网采集，未据这些入口数量宣称已经得到几万条 JD。
- 自动链路止于规范化 JD；岗位演化、RAG 和 Neo4j 发布仍未由事件自动触发。

下一次提交级验收应在 Docker Desktop 已运行、公开来源条款再次确认后，以小批量和低频率
启动 `full` profile，保存容器健康、批次、MinIO 原文、PostgreSQL 版本、Redis 消费、SQLite
结果及重启恢复证据。
