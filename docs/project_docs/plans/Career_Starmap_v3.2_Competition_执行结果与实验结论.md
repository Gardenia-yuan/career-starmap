# Career Starmap v3.2 Competition 执行结果与实验结论

> 执行日期：2026-08-17
> 适用范围：本人负责的 JD 数据治理、新岗位发现、社区算法、候选证据、多智能体治理与策略级自主进化。
> 不纳入验收：简历解析、人岗匹配、学习路径、前端、部署与视频。
> 数据口径：沿用已通过 v3.1 最新去重、防转载/跨年近重复控制的 2022—2026 冻结资产；2026 截止 2026-03-10，不能表述为完整年度。

## 1. 最终结论

V32-T00—T40 已全部通过，当前最终标记为 `JD_DISCOVERY_V3_2_FINAL_EXTERNAL_DELIVERY_READY`。T34/T35完成58项三算法直接任务人审和后端复审；T36—T40完成展示、文档、handoff、GitHub安全副本、上传包与最终审计。当前默认社区后端继续采用确定性 Louvain 第一阶段；标准 Louvain 和 Leiden 作为挑战者保留，不切换后端、不采用混合主链。多智能体部分以 C1_FIXED_EXTENDED 作为效果 Champion，以 C2/D 作为机制创新 Challenger；自主进化形成了真实的“反馈—诊断—策略变异—回放—人工晋升门”闭环，并正确拒绝了效果退化的 Challenger。

该结论表示“本人负责模块已具备比赛交付条件”，不表示所有指标都已达到理想状态，也不表示替代算法、多智能体或进化策略已经在独立数据上证明绝对优越。

### 1.1 叙事增强阶段新增成果

- 从冻结结构化JD中为164/164候选补充职责原文证据状态，共645条逐字片段；全部可回溯到JD原文和内容哈希，但仍属于证据层，不是人工确认的标准职责。
- 在同图、同权重、同resolution、同seed和同候选契约下生成三算法各Top20直接任务材料；跨算法相同技能簇合并后为58个唯一人工任务，初始标签0/58。
- 建立成功发现、AIDD历史回放和错误拦截三类案例；每个案例同时展示机器结果、人工结论、反证、局限和禁止表述。
- 建立正确分母数字漏斗、三分钟演示路线、七页PPT结构、声明边界和评委问答。164个候选、55个多算法共识候选与105个已审候选被明确处理为交叉集合，而不是伪造的单调漏斗。
- 叙事补充包共25个登记文件，0缺失、0漏登记、0哈希错配；11项针对性测试全部通过。

## 2. 关键资产与规模

| 项目 | 结果 |
|---|---:|
| 冻结图 | 3,186 节点 / 21,315 边 |
| 当前候选 | 164（156 Louvain + 8 Emerging） |
| Evidence Card | 164 张当前候选 + 1 张历史 AIDD；JSON/HTML 共 332 文件 |
| GovernanceBundle / EvidenceScope | 164 / 164 |
| 当前人工最终标签复用 | 105 例 |
| 社区后端 | 确定性 Louvain、标准多层 Louvain、Leiden |
| Bootstrap | 20 次 |
| 活跃测试 | 459 passed + 1 subtest，0 failed |
| 当前外部 API / 正式业务写入 | 0 / 0 |

## 3. 公式、判定准则与实测结果

### 3.1 集合重合与历史案例恢复

普通 Jaccard：

`J(A,B) = |A∩B| / |A∪B|`

IDF 加权 Jaccard：

`Jw(A,B) = Σ(s∈A∩B) w_s / Σ(s∈A∪B) w_s`

其中 `w_s` 使用冻结图 IDF。AIDD 主兼容条件为核心技能覆盖率不低于 0.80 且 `Jw≥0.50`；次级兼容条件为核心覆盖率不低于 0.60 且 `Jw≥0.10`。结果：当前后端对冻结 15 技能 AIDD 簇 `Jw=1.0`、核心覆盖率 `1.0`；标准 Louvain 为次级兼容；Leiden 在固定默认粒度下未恢复。AIDD 只作为回归证据，不单独决定冠军。

### 3.2 候选稳定性

`CommunityStability(c) = 满足 J(c,c_b)≥0.50 的 Bootstrap 次数 / 20`

`SkillCoreStability(c) = 稳定核心技能数 / 原候选技能数`

分级规则：`HIGH≥0.80`，`MEDIUM≥0.50`，否则为 `LOW`。164 个候选均已计算，结果为 HIGH 1、MEDIUM 11、LOW 152。LOW 只产生风险提示，不能自动删除候选。该结果说明当前候选边界对样本扰动较敏感，是后续最应加强的算法问题之一。

### 3.3 跨算法共识

某候选与另一后端的最佳簇满足下式之一即视为匹配：

`Jw≥0.50`，或 `CoreCoverage≥0.80 且 Jw≥0.25`。

`ConsensusCount(c) = 满足匹配条件的社区后端数`

164 个候选中 55 个达到至少两算法共识；共识数分布为 0:8、1:101、2:20、3:35。复用 105 个人审标签后，共识稳定且已审候选的可治理标签率为 `35/37=94.59%`，非共识稳定候选为 `50/68=73.53%`。这是描述性证据，不加入原五维总分，也不当作精度因果证明。

### 3.4 社区算法对比

| 指标 | 当前确定性 Louvain | 标准 Louvain | Leiden |
|---|---:|---:|---:|
| 直接语义 Top20 COHERENT | 17/20 | 17/20 | 17/20 |
| 模块度 | 0.641736 | 0.705504 | 0.713537 |
| 20 次种子 ARI 均值 | 1.000000 | 0.758329 | 0.763492 |
| 运行时间（秒） | 0.934378 | 1.978349 | 0.046112 |
| AIDD 回归 | 主兼容 | 次级兼容 | 未恢复 |

三种算法没有直接语义胜者。T34统一三算法人审已经补齐：当前确定性Louvain、标准Louvain、Leiden的NEW Precision@20分别为0.05、0.05、0.10，二值NDCG@20分别为0.430677、0.500000、0.394138，可治理率分别为0.85、0.85、0.75。标准Louvain只是把唯一NEW提前到第3名，没有增加NEW数量；Leiden多检出1个NEW，但排序质量和可治理率下降，且AIDD历史回放仍为`NOT_RECOVERED`。按人工提交前冻结的联合门槛，没有挑战者合格，决定继续为`NO_CLEAR_WINNER_KEEP_BASELINE`。

早期当前算法单独审核的0.10/0.483813/0.90继续作为历史记录保留；本次0.05/0.430677/0.85来自统一三算法直接审核，是后端公平复审的最新口径，两者不相互覆盖。三种算法的不同技能簇都被人工规范为“AI Agent工程师”NEW，Leiden还补出“AI推理优化工程师”NEW，因此工程策略不是丢弃挑战者，而是“当前算法稳定产出，标准Louvain/Leiden扩召回和交叉佐证”。

### 3.5 多智能体消融与成本

协议冻结 A、B、C1_INITIAL、C1_FIXED_EXTENDED、C2、D。继承的 v1.3 真实 50 例实验单独登记，共 1,441 次模型调用、成本 10.673047 元；没有冒充为当前 164 候选的新模型实验。AIDD 离线回放重复 10 次，标签、证据与工作流事件 Jaccard 均为 1.0，新增 API 调用和成本均为 0。

结论：C1_FIXED_EXTENDED 保留为效果 Champion；C2/D 用于展示可审计协作和自主进化机制，但不声称效果已经优于 C1。去 Falsifier、去 Auditor 的逐角色结果只作为机制反事实，不能表述为多样本效果量。

### 3.6 自主进化 Champion—Challenger

在同一批 105 例比赛内部人工反馈上，系统诊断出 `MISS_NEW`，生成白名单策略变异：路由阈值 `0.72→0.70`、案例记忆 TopK `0→1`。回放产生 20 次真实行为变化：

`ΔAccuracy = Accuracy_challenger - Accuracy_champion = 0.352381 - 0.361905 = -0.009524`

`ΔMajorError = MajorError_challenger - MajorError_champion = 0.228571 - 0.057143 = +0.171429`

证据越权率与部分年度违规率均为 0，但 Challenger 准确率下降 0.95 个百分点、重大错误率上升 17.14 个百分点，因此自动生成 `KEEP_CHAMPION` 提案，活跃 Champion 哈希保持不变。这一负结果反而证明系统具备“会进化、会评估、会拒绝错误进化”的安全闭环。

### 3.7 企业留出泛化

`Survival@0.5 = 原始候选在留出重跑结果中最佳 Jaccard≥0.50 的数量 / 原始候选数量`

企业 10% 留出实际移除 10.759%，结构存活率 `70/156=44.87%`；企业 20% 留出实际移除 20.295%，结构存活率 `48/156=30.77%`。该实验衡量结构敏感性，不是任务精度。当前只有一个有意义来源族，因此 Leave-Source-Out 不可行并已明确披露。

## 4. 比赛陈述边界

可以陈述：统一字典下的 as-of 历史回放、三算法结构/稳定性/资源比较、比赛内部人工样本结果、受边界约束的多智能体机制、策略级自主进化及人工晋升门。

不得陈述：治理可用率等于新岗位准确率；模块度越高即任务越准；2026 是完整年度；策略变异等于模型权重训练；一次机制执行保证效果提升；当前 164 候选已重新完成实时大模型实验。

## 5. 下一步比赛优先级（非当前交付阻塞项）

1. **P0：人工确认重点案例的规范职责。** 164/164候选已经拥有645条可回溯职责原文，但冻结候选中的标准职责字段仍为空。优先人工整理最终展示的5—10个案例，不把规则提取片段直接写成岗位职责真值。
2. **P0：提高候选扰动稳定性。** 针对 152 个 LOW 候选研究边权、最小簇、合并/拆分与稳定性重排；先优化边界，不盲目更换社区算法。
3. **P0：把已完成的三算法人审用于答辩和重点案例。** 58个唯一任务已验收，默认后端复审完成。下一步围绕三算法共同收敛的“AI Agent工程师”和Leiden补充的“AI推理优化工程师”制作证据卡/PPT案例，不再重复填写同一批表。
4. **P1：增加第二来源族。** 当前无法做来源留出，补充一个具有合法来源标识的异构 JD 渠道，比继续堆同源样本更有说服力。
5. **P1：预算允许再跑当前 Agent 子集。** 优先选择高共识、中高稳定及争议候选的小规模代表集，不必对 164 个候选全量调用模型。
6. **P2：优化自主进化搜索空间。** 保留人工晋升门，增加针对误创岗位的惩罚与多目标约束；不要因为“发生了行为变化”就晋升。

## 6. 证据入口

- 任务规范与逐项执行日志：`docs/project_docs/plans/Career_Starmap_v3.2_Competition_最终详细TODO.md`
- Evidence Card 浏览页：`outputs/competition_v3_2/evidence_cards/index.html`
- 自主进化演示：`outputs/competition_v3_2/evolution/demo/index.html`
- 比赛叙事手册：`outputs/competition_v3_2/story/competition_story_playbook.md`
- 三类案例入口：`outputs/competition_v3_2/story/cases/index.html`
- 三算法直接任务审核表：`outputs/competition_v3_2/story/community_top20_direct_task_review.xlsx`
- 已填人审接收与指标：`outputs/competition_v3_2/story/community_top20_direct_task_review_ingestion.json`、`outputs/competition_v3_2/experiments/community_algorithms/direct_task_comparison_human_reviewed.json`
- 后端复审补充说明：`outputs/competition_v3_2/story/community_algorithm_post_human_review_addendum.md`
- 后端复审审计：`outputs/competition_v3_2/audits/V32_T35_community_backend_post_human_review.json`
- 最终交付审计：`outputs/competition_v3_2/audits/V32_T27_final_delivery.json`
- 最终叙事增强审计：`outputs/competition_v3_2/audits/V32_T33_final_story_audit.json`
- 最终外发交付审计：`outputs/competition_v3_2/audits/V32_T40_final_external_delivery_audit.json`
- 三页展示终稿：`handoff/ppt/Career_Starmap_v3.2_核心展示页终稿.pptx`
- 当前交接入口：`handoff/CURRENT_DELIVERY.md`
- GitHub上传包：`outputs/competition_v3_2/final_external_delivery/Career_Starmap_v3.2_GitHub上传包.zip`
- 比赛展示与交接包：`outputs/competition_v3_2/final_external_delivery/Career_Starmap_v3.2_比赛展示与交接包.zip`
- 交付包完整性审计：`outputs/competition_v3_2/audits/V32_T27_package_manifest_audit.json`
- 比赛证据包：`outputs/competition_v3_2/competition_package/`
- 比赛叙事补充包：`outputs/competition_v3_2/story_supplement_package/`

## 7. 审计结论

本轮没有删除、覆盖或重跑已冻结的 v3.1 全量主资产；v3.2 只在其上新增可追溯实验、证据卡、Agent 输入、进化回放、展示和对外交付包。T34/T35已接收58项人工审核并完成三算法公平复审，旧人审指标没有被覆盖，默认后端没有改写。T40对19项一致性、安全、同步、哈希、ZIP和冻结资产条件全部验收通过；GitHub公开测试19项、根目录针对性测试6项与smoke均通过。视频明确不在本人模块交付范围。后续任何涉及父数据、统一字典、候选 ID、人工标签或默认后端的修改，都必须重新执行受影响任务及其下游审计。
