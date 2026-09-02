# 源代码总览

源代码按职责分为发现与治理核心、结构化基础、分析下游、公共能力和比赛证据适配。当前阶段顺序入口位于 `scripts/`，不要把任意模块的 CLI 当作完整 P0—P8 一键入口。

| 目录 | 当前职责 |
|---|---|
| `discovery/` | 时间隔离、duplicate-aware、技能图、Louvain/Emerging、5D、职责证据和已有岗位基线 |
| `agent_governance/` | Agent 证据框架、V2 治理规则、人工审核和 Phase 7 能力回流 |
| `competition/` | P8 实验、案例、图表数据和冻结 manifest 汇总 |
| `pipeline/` | v2 JD 结构化、本地 BGE 和仍被配置引用的技能兼容能力 |
| `preprocessing/` | 跨年准备、开放技能召回、路由和混合输出 |
| `acquisition/` | 可选多源服务的离线输入适配 |
| `analytics/` | 技能趋势、岗位热度和岗位能力时序变化 |
| `common/` | 字典定位、数据隔离和显式授权的 LLM 客户端 |

当前结构化配置为 `config/main_pipeline_candidate_v2.json`。岗位、技能和场景进入主抽取；旧职责字典匹配默认关闭，但 Phase 5 候选级职责/产出补证已经实现并运行，两者不能混淆。

详细到文件、配置和兼容层的角色见：

- `README_CURRENT.md`；
- `docs/project_docs/current/02_当前主链代码与运行入口.md`；
- `docs/project_docs/current/14_代码配置与文件角色总表.md`。

代码或目录只有在不再被导入、配置、测试、manifest、冻结证据和写作材料引用时才归档。
