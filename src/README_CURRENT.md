# 当前源代码分层

| 层 | 目录 | 当前角色 |
|---|---|---|
| 发现核心 | `discovery/` | P0—P5.5：图、双通道、5D、职责证据、已有岗位基线 |
| 治理核心 | `agent_governance/` | Phase 6—7、Agent 证据框架、人审和能力更新 |
| 比赛适配 | `competition/` | P8 实验和冻结证据汇总 |
| 数据底座 | `acquisition/`、`pipeline/`、`preprocessing/` | 输入适配、结构化和技能路由 |
| 分析底座 | `analytics/` | 技能趋势、岗位热度和岗位能力时序变化 |
| 公共能力 | `common/` | 数据隔离、字典路径和显式授权 LLM 客户端 |

`pipeline/restored_skill_v33/` 是默认关闭但仍受配置和测试引用的兼容层；在引用完全消除前不归档。逐文件说明见 `docs/project_docs/current/14_代码配置与文件角色总表.md`。
