# 输出目录说明

> 更新日期：2026-07-23  
> 当前正式成果位于 `full_2022_2026/`，旧 `full_2026/` 和 `sample_2022_2026/` 保留作对照与回归。

本目录是运行结果和审计证据区，不是业务字典入口。各轮产生的字典副本必须
保留，以便追溯审核和生成过程；正式代码统一从
`data/dictionaries/registry.json` 解析版本。

- `dictionary_bootstrap_2022_2026/`：三轮字典自举、Flash/Pro 审核、共识发布、冻结清单和版本审计。
- `full_2022_2026/skill_trends/`：2022—2026 技能与技能组合年度趋势。
- `full_2022_2026/job_heat/`：94 个正式岗位年度热度和汇总。
- `full_2022_2026/new_job_discovery/`：2026 目标窗口能力簇、三分类、证据、潜在岗位定义。
- `full_2022_2026/job_evolution/`：既有岗位能力画像、275 条观察性变化和 790 条证据。
- `full_2022_2026/运行总审计.json`：正式全量数字、费用、字典哈希和边界审计。
- `full_2022_2026_v4_pro_candidate/`：V4 Pro候选字典的独立全量实验、V3对照、
  4个候选岗位族和344条岗位能力变化；不得替代正式目录。
- `evaluation/current_extraction/`：第三版冻结字典在 150 条人工标注上的重评结果。
- `evaluation/agent_mask_2024/`：使用正式冻结字典的 Agent 2024 遮罩回放。
- `evaluation/agent_mask_2024_strict/`：严格历史快照回测，2025—2026 不参与候选生成。
- `dictionary_improvement_v4/`：第四版候选字典、v3/v4 同样本对照、评测和审计报告。
- `full_2026/`：旧 2026 单窗口结果，已不是当前正式口径。
- `sample_2022_2026/`：小样本开发、调试和回归测试结果。

当前目录下大多数结果可重新生成；正式报告引用时优先使用 `full_2022_2026/`、`evaluation/` 和 `dictionary_improvement_v4/`。第四版字典尚未冻结，不能把 v4 对照结果和第三版正式全量结果混合为同一套结论。

2026-07-23 整理后，`outputs/` 仍作为审计证据区保留，不把历史运行产物移入 `src/` 或业务字典入口。可复现代码位于 `../src/`，字典入口位于 `../data/dictionaries/registry.json`。

完整成果报告见 `../docs/project_docs/current/01_2022-2026全量正式运行报告.md`；所有文档的阅读入口见 `../docs/project_docs/README.md`。
