# 主流程源代码

> 更新日期：2026-08-10

`src/` 只保存 JD 抽取主链路及其运行时直接依赖。评测、字典维护和可视化已迁到 `tools/`，停用的旧编排放在 `archive/source_workflows/`。

| 目录 | 作用 |
|---|---|
| `pipeline/` | V2 JD 结构化、双通道编排、本地 BGE 与技能 V3.3 兼容链 |
| `acquisition/` | normalization-record 离线接入和多来源交叉验证 |
| `preprocessing/` | 主流程直接使用的技能路由、开放召回、实体标准化与跨年数据准备 |
| `analytics/` | 技能趋势、岗位热度和既有岗位能力演化 |
| `discovery/` | 新岗位发现、碰撞拦截、证据定义和人工复核收口 |
| `common/` | 字典定位、数据隔离与 DeepSeek 客户端 |

当前主要入口：

```powershell
# 双通道端到端
.\.venv\Scripts\python.exe -m src.pipeline.run_end_to_end --help

# 单独 JD 结构化
.\.venv\Scripts\python.exe -m src.pipeline.jd_structured_main --help

# 字典维护计划（默认不调用 API、不发布）
.\.venv\Scripts\python.exe -m tools.dictionary_maintenance.dictionary_build_main

# 评测任务列表（默认不执行）
.\.venv\Scripts\python.exe -m tools.evaluation.evaluation_main --list
```

当前工程配置是 `main_pipeline_candidate_v2`：岗位使用 V1.6，技能使用审核应用版，场景使用 JD 场景完结版，职责默认关闭。

## `agent_governance/`

`src/agent_governance/` 是2026-08-09完成验收的v1.3多智能体岗位治理与能力演化旁路，提供独立CLI、证据模型、固定与有限自主图、人工审核、策略进化、实验编排和产物审计。它不会被现有主流程默认调用。

其真实development结论为 `KEEP_CHAMPION`：创新机制和行为变化已验证，但C2/D没有证明优于C1。详情见 `docs/project_docs/current/07_新岗位发现与岗位治理.md`。

比赛增强治理由`scripts/`中的T14—T26入口编排并只读调用`src`能力，默认不进入V2主链。基础链与增强链的完整关系见`docs/project_docs/current/15_比赛增强治理链数据流与产物说明.md`。
