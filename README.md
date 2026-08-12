# Career Starmap · 职海星图

Career Starmap从招聘JD中的能力结构变化出发，通过重复转载治理、技能共现图、双通道能力簇发现、职责证据、已有岗位反证和人工审核，统一处理“新岗位候选发现”和“已有岗位能力演化”。

> 当前状态：`P8_COMPETITION_DELIVERY_READY`
>
> AIDD：`CAND_2023_D7080B349414`，`HUMAN_APPROVED_NEW_POSITION_CANDIDATE`，`NOT_PUBLISHED`
>
> 正式岗位字典、技能字典、正式图谱写入：`0 / 0 / 0`

## 从这里开始

- 完整当前知识库（21篇）：[docs/project_docs/current/README.md](docs/project_docs/current/README.md)
- 五分钟运行：[QUICKSTART.md](QUICKSTART.md)
- 团队接手：[HANDOFF.md](HANDOFF.md)
- 统一事实源：`competition_fact_sheet.json`
- 当前主链白名单：`current_main_chain_manifest.json`
- 全仓文件角色清单：`repository_inventory.json` / `repository_file_roles.csv`

不要从`docs/project_docs/archive/`、阶段性TodoList、旧T编号报告或旧全量运行目录理解当前状态。

## 六模块主链

```text
多来源招聘JD
  → 可信数据治理
  → 技能共现图
  → Louvain + Emerging-seed双通道发现
  → 职责证据 + 多智能体反证
  → 新岗位候选 / 已有岗位能力演化
```

## 当前正式运行入口

1. `scripts/run_discovery_phase0_to4.py`
2. `scripts/run_phase5_candidate_semantic_enrichment.py`
3. `scripts/run_phase5_5_existing_role_semantic_baseline.py`
4. `scripts/run_phase6_1_governance_rule_recalibration.py`
5. `scripts/run_phase6_2_human_review_queue.py`
6. `scripts/run_phase6_3_human_review_validation.py`
7. `scripts/run_phase7_existing_position_dual_channel.py`
8. `scripts/run_p8_competition_evidence.py`
9. `scripts/build_p8_competition_delivery.py`

代码与历史入口的分层见[02 当前主链代码与运行入口](docs/project_docs/current/02_当前主链代码与运行入口.md)。

## 当前案例与数字

- AIDD严格历史回放：2022基线、2023目标；排名38，Discovery Score 0.8079，独立支持40，企业支持32；
- 编译器/AI编译：已有岗位能力演化主案例；
- Raw / Independent units：63,417 / 50,342；
- Raw / 去重候选：230 / 219；
- Louvain / Emerging：211 / 8；
- Experiment F：9→1，样本内过度新增调用减少88.89%，不是准确率；
- P8回归：177/177；知识库与仓库治理合并回归：184/184；冻结资产：63项，哈希变化0。

## 目录分层

| 目录 | 当前用途 |
|---|---|
| `docs/project_docs/current/` | 唯一当前阅读体系 |
| `docs/project_docs/archive/` | 历史文档，不作当前事实源 |
| `src/` | 当前主链与仍被依赖的工程底座 |
| `scripts/` | 当前主链和比赛证据复现入口 |
| `archive/repository_governance_20260812/` | 本轮退出当前流的旧脚本与临时产物 |
| `outputs/` | 本地运行证据，按README区分当前、旁路与历史 |
| `competition_assets/` | 14组比赛图和案例 |
| `handoff/` | PPT、视频、答辩交接 |
| `github_export/Career-Starmap/` | 安全精简的GitHub副本 |

## 2026全量运行边界

旧2022—2026全量运行完成了同年精确去重，但没有回灌T15近重复簇，也没有开启职责治理；它不是当前v3.0的2026全量结果。详见[2026全量运行现状](docs/project_docs/current/13_2026全量运行现状与待重跑说明.md)。

## 开源与数据

当前尚未选择统一开源许可证。GitHub副本不包含原始JD、受限评测数据、人工金标、模型权重、密钥或本机绝对路径；公开副本属于competition-ready / GitHub-ready，不宣称production-ready。
