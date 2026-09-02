# 配置目录说明

## 当前主配置

- `main_pipeline_candidate_v2.json`：结构化主链、字典、BGE、本地分析和安全开关；
- `phase5_5_semantic_baseline_v1.json`：已有岗位抽样、语义聚合、本地嵌入和预算；
- `phase6_governance_rules_v2.json`：当前五类通用治理规则；
- `agent_governance_v1.json`：可复用 Agent 治理框架；
- `project_scope_20260803.json`：项目范围和数据边界；
- `career_source_integration_v1.json`：可选多源离线输入合同。
- `english_jd_compat_v1.json`：英文 JD 小样本兼容烟测的记录数、全文长度、预算和安全边界；
- `english_jd_language_routing_selected_v1.json`：两种路由方法对比后冻结的自然语言句式策略；
- `english_jd_translation_llm_v1.json`：英文 JD 翻译模型配置，不保存密钥。

## 比赛证据配置

`competition_*.json`、`coverage_competition_t25.ini` 支撑 T 阶段、Experiment A—F、AIDD/编译器案例、图表和最终验收。它们不是日常 P0—P8 顺序入口，但仍被当前冻结成果和测试引用。

## 外部模型配置

`llm.deepseek.json` 与 `.pro.json` 只描述模型和端点，不保存密钥。外部调用默认关闭，必须由脚本显式参数、预算和本地环境共同开启。

## 历史与兼容配置

`main_pipeline_candidate_v1.json`、`evaluation_main_v1.json`、`open_skill_*` 等早期配置仍可能解释字典血缘或兼容回归。归档前必须确认代码、测试、manifest 和成果不再引用。

配置与文件角色总表见 `docs/project_docs/current/14_代码配置与文件角色总表.md`。
