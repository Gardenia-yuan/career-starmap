# Career Starmap 团队交接说明

## 模块职责

Career Starmap 接收多来源招聘 JD，输出可审计的新岗位候选、已有岗位能力变化候选、证据引用、治理决策和比赛展示数据。它不负责简历解析、人岗匹配、学习路径推荐或整件作品前端集成。

## 输入与输出

输入包括合法 JD、岗位/技能/场景字典和冻结治理配置。核心输出包括 Candidate、Semantic Evidence Bundle、治理结果、StructuralAbilityChange、TemporalAbilityChange、AbilityUpdateBundle 以及 P8 展示事实源。

## 核心入口

- 发现：`src/discovery/new_job_discovery.py`
- 职责语义：`src/discovery/phase5_semantic_enrichment.py`
- 已有岗位基线：`src/discovery/phase5_5_existing_role_semantic.py`
- 治理：`src/agent_governance/`
- 已有岗位演化：`src/analytics/job_ability_evolution.py`
- P8 证据：`scripts/run_p8_competition_evidence.py`
- 最终交付：`scripts/build_p8_competition_delivery.py`

## 最重要的事实

- AIDD 主键：`CAND_2023_D7080B349414`
- 状态：`HUMAN_APPROVED_NEW_POSITION_CANDIDATE`
- 发布：`NOT_PUBLISHED`
- 算法工程师和运维工程师 AbilityUpdateBundle：`HUMAN_PENDING`
- 正式岗位/技能字典和正式图谱写入：0

## 集成方式

前端、PPT、视频和总文档只从 `competition_fact_sheet.json`、`competition_assets/` 和 `outputs/p8_competition_evidence_v1/` 读取事实。不要从旧 showcase、旧 `CAND_AUTO_xxx` 配置或历史报告手工抄数字。

## 已完成

P0–P7 PASS，A–F 实验 CLOSED，P8 事实输入 READY；比赛文档、展示资产、交接材料和 GitHub-ready 副本由最终 delivery manifest 验收。

## Pending

仅剩整件作品层面的视觉美化、前端接线、正式 PPT 排版、配音/录屏和团队合并。Career Starmap 本身不再新增算法、Agent 或 Phase。

## 不依赖

最终交付生成不依赖外部 LLM、外部 API、受限评测内容或正式 registry publisher。

## 阅读顺序

`README.md` → `docs/00_project_overview.md` → `competition_assets/figure_index.md` → `deliverables/Career_Starmap_项目总材料_供挑战杯总文档整合.md` → 对应 handoff 目录。
