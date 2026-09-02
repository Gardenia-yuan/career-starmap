# 运行脚本说明

## 主链入口

按顺序使用 `run_discovery_phase0_to4.py`、Phase 5、Phase 5.5、Phase 6.1—6.3、Phase 7、P8 evidence 和 P8 delivery。完整输入输出和命令见 `docs/project_docs/current/02_当前主链代码与运行入口.md`。

## 证据重放与实验脚本

`audit_*`、`run_aidd_*`、`build_aidd_*`、`build_competition_*` 等脚本支撑 T01—T26、Experiment A—F、案例和图表冻结。它们不是日常顺序入口，但仍被当前成果引用，不应只因文件多而归档。

## 辅助脚本

- `evaluate_english_jd_language_routing.py`：小样本比较字符占比与自然语言句式两种英文 JD 路由方法，并冻结选型记录；
- `run_english_jd_compat.py`：显式启用的英文 JD 全文翻译、原文保留和现有结构化主链烟测入口；
- `run_phase6_candidate_agent_governance.py`：Phase 6 V1 治理基线；
- `build_phase6_2_human_review_workbook.mjs`：生成审核工作簿；
- `run_full_batch_zero_llm.py`：旧全量基础运行入口，输出为历史口径；
- `audit_current_repository.py`：生成全仓文件角色和资产清单；
- `run_github_smoke.py`：公开副本最小健康检查。

## 归档规则

脚本只有在不再被代码、配置、测试、manifest、冻结证据或写作材料引用时才归档。归档目录中的脚本只供历史追溯，禁止作为当前入口。
