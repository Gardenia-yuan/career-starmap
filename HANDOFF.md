# 团队交接说明

Career Starmap负责把招聘JD中的能力结构变化转化为可审计的新岗位候选和已有岗位能力变化建议。它不负责简历解析、人岗匹配或正式岗位发布。

## 接手顺序

1. `docs/project_docs/current/README.md`
2. `current_main_chain_manifest.json`
3. `repository_inventory.json` / `repository_file_roles.csv`
4. `competition_fact_sheet.json`
5. `scripts/README.md`
6. `outputs/README.md`

## 核心入口

- 发现：`src/discovery/new_job_discovery.py`
- 职责证据：`src/discovery/phase5_semantic_enrichment.py`
- 已有岗位基线：`src/discovery/phase5_5_existing_role_semantic.py`
- 治理与人工审核：`src/agent_governance/`
- 比赛证据：`src/competition/p8_evidence.py`
- P0—P8脚本白名单：`current_main_chain_manifest.json`
- 逐文件与资产角色：current 文档 14—16 和机器清单

## 重要边界

- AIDD稳定ID：`CAND_2023_D7080B349414`
- AIDD发布状态：`NOT_PUBLISHED`
- 算法工程师、运维工程师AbilityUpdateBundle：`HUMAN_PENDING`
- 正式岗位、技能字典和正式图谱写入：0
- 旧全量运行不是当前v3.0的2026全量结果

## 集成输入

前端、PPT、视频和项目总文档只应使用：

- `competition_fact_sheet.json`
- `competition_assets/`
- `handoff/`
- `outputs/p8_competition_evidence_v1/`

## 当前剩余团队工作

PPT版式、UI接入、视频录制、总文档合并和答辩演练。Career Starmap技术主链不再增加新的Phase、Agent或自动发布能力。
