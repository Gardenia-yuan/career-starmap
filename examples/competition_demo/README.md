# 挑战杯闭环便携案例

本目录由以下命令固定生成，不访问公网、外部大模型、MinerU 或 Neo4j：

```bash
uv run python scripts/export_competition_demo.py
```

- `closed_loop_input.json`：30 条双来源、双时间窗岗位记录和一份脱敏演示简历；
- `closed_loop_output.json`：七层完整运行结果；
- `new_job_case.json`：`AI智能体编排工程师`候选的原始来源、候选发现、证据约束岗位定义和图谱输入输出；
- `existing_job_case.json`：`Java开发工程师`在 2025—2026 年的原始来源、年度画像、能力变化和图谱输入输出。

新岗位和能力变化都保持“待人工审核/候选”语义。演示时可在统一页面点击“一键运行完整闭环”，批准系统自动创建的两个审核项，再发布到本地可审计图谱；使用 `full` Docker 配置时还可同步写入 Neo4j。
