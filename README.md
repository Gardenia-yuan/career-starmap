# Career Starmap · 职海星图

Career Starmap从招聘JD中的能力结构变化出发，通过重复转载治理、技能共现图、双通道能力簇发现、职责证据、已有岗位反证和人工审核，统一处理“新岗位候选发现”和“已有岗位能力演化”。

> 当前状态：`JD_DISCOVERY_V3_2_FINAL_EXTERNAL_DELIVERY_READY`
>
> AIDD：`CAND_2023_D7080B349414`，`HUMAN_APPROVED_NEW_POSITION_CANDIDATE`，`NOT_PUBLISHED`
>
> 正式岗位字典、技能字典、正式图谱写入：`0 / 0 / 0`

## 从这里开始

- 完整当前知识库（22篇）：[docs/project_docs/current/README.md](docs/project_docs/current/README.md)
- 五分钟运行：[QUICKSTART.md](QUICKSTART.md)
- 团队接手：[HANDOFF.md](HANDOFF.md)
- 最新比赛事实源：`competition_fact_sheet_v3_2.json`（`competition_fact_sheet.json`保留P8基线并登记v3.2覆盖层）
- 当前主链白名单：`current_main_chain_manifest.json`
- 全仓文件角色清单：`repository_inventory.json` / `repository_file_roles.csv`

不要从`docs/project_docs/archive/`、P8基线交付包、T33以前的状态码或旧全量运行目录理解当前状态。

## 六模块主链

```text
多来源招聘JD
  → 可信数据治理
  → 技能共现图
  → 确定性Louvain主线 + 标准Louvain/Leiden挑战者
  → 稳定性/共识 + 职责证据 + 多智能体反证
  → 五分类治理 + 策略级自主进化 + 人工发布/晋升门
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
10. `scripts/finalize_competition_v3_2_community_post_review.py`
11. `scripts/build_competition_v3_2_final_handoff.py`

代码与历史入口的分层见[02 当前主链代码与运行入口](docs/project_docs/current/02_当前主链代码与运行入口.md)。

## 当前案例与数字

- AIDD严格历史回放：2022基线、2023目标；排名38，Discovery Score 0.8079，独立支持40，企业支持32；
- 编译器/AI编译：已有岗位能力演化主案例；
- 2022—2026 v3.1冻结主资产：技能图3,186节点/21,315边、当前候选164；2026仅截至3月10日；
- 三算法各Top20统一人审：当前/标准/Leiden的NEW Precision为0.05/0.05/0.10，NDCG为0.430677/0.500000/0.394138；
- 默认后端继续保留确定性Louvain；标准Louvain与Leiden用于扩召回和交叉佐证；
- 164/164候选具备职责证据状态，共645条可追溯原文片段；
- 105例策略回放中Challenger造成准确率下降0.95个百分点、重大错误率上升17.14个百分点，系统生成`KEEP_CHAMPION`；
- T35最终审计：冻结父资产漂移0，状态`COMMUNITY_DIRECT_REVIEW_COMPLETE_BASELINE_RETAINED`。

## 目录分层

| 目录 | 当前用途 |
|---|---|
| `docs/project_docs/current/` | 唯一当前阅读体系 |
| `docs/project_docs/archive/` | 历史文档，不作当前事实源 |
| `src/` | 当前主链与仍被依赖的工程底座 |
| `scripts/` | 当前主链和比赛证据复现入口 |
| `archive/repository_governance_20260812/` | 本轮退出当前流的旧脚本与临时产物 |
| `outputs/` | 本地运行证据，按README区分当前、旁路与历史 |
| `competition_assets/` | P8基线图表与v3.2最终展示补充 |
| `handoff/` | 最新PPT、讲稿、答辩和交接；视频不在本模块本轮范围 |
| `github_export/Career-Starmap/` | 安全精简的GitHub副本 |

## 2022—2026全量运行边界

当前使用`outputs/full_2022_2026_v3_1/`冻结主资产，已经包含最新版重复转载治理和职责证据补强；无需再把旧全量结果当作当前事实。2026窗口只截至2026-03-10，因此所有2026结论必须表述为“截至数据截止日”，不能冒充完整年度。详见[全量运行现状](docs/project_docs/current/13_2026全量运行现状与待重跑说明.md)。

## 开源与数据

当前尚未选择统一开源许可证。GitHub副本不包含原始JD、受限评测数据、人工金标、模型权重、密钥或本机绝对路径；公开副本属于competition-ready / GitHub-ready，不宣称production-ready。
