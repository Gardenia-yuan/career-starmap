# Career Starmap v3.2 Competition 最终详细 TODO

> 修订日期：2026-08-17
> 执行状态：`COMPLETE`
> 适用范围：本人负责的 JD 数据治理、新岗位发现、社区算法、候选稳定性、岗位边界治理、多智能体与策略级自主进化、证据卡及比赛技术交付
> 父版本：`outputs/full_2022_2026_v3_1/`（T00—T22 已通过并冻结）
> 新输出根：`outputs/competition_v3_2/`
> 根本目的：在可控比赛工作量内，把当前模块做得更先进、更完整、更可解释、更适合答辩；所有实现、实验和审计必须能服务比赛指标、创新点、演示或风险闭环。

## 0. 本次修订结论

本 TODO 已按当前仓库真实状态修订，不再沿用以下不适合本模块的要求：

- 不把 PDF/Word 简历解析、人岗匹配、学习路径、交互前端、视频和整件作品联调作为本模块完成门槛；
- 不额外建设开发集、独立验证集和新盲测集；允许复用当前比赛内部人工评审结果做调整与比较；
- 不重建逐年历史字典；2022—2026 继续使用统一冻结字典，以同一把测量尺进行比赛分析；
- 不从零重写已经存在的 Agent、ReviewedCase、Diagnosis、Genome、Challenger、Replay 和 Promotion Gate；
- 不默认重跑 277,373 条上游结构化抽取；v3.2 优先只读复用 v3.1 冻结结构化数据、重复治理结果和图资产。

同时保留并强化以下比赛创新主线：

1. duplicate-aware 四类支持度与时间隔离；
2. Louvain、标准 Louvain、Leiden 公平比较与比赛后端选择；
3. Bootstrap Candidate Stability、Stable Skill Core 与 Cross-Algorithm Consensus；
4. Evidence Card；
5. 证据约束型多智能体岗位边界反证；
6. 人工反馈驱动的策略级自主进化、Champion-Challenger Replay、人工 Promotion Gate；
7. 全程可追溯、可回滚、可复现和不自动发布。

## 1. 版本与资产边界

```text
v3.1
= 当前冻结基线
= 2022—2026全量结构化、T15回灌、2026当前候选、消融、人审和T22审计
= 不覆盖、不静默改写

v3.2 Competition
= 只读复用v3.1上游资产
+ 社区比赛后端
+ 稳定性证据
+ Evidence Card
+ 当前候选Agent贯通
+ 策略级自主进化比赛闭环
+ 模块比赛证据包
```

新增目录固定为：

```text
outputs/competition_v3_2/
├── audits/
├── manifests/
├── evidence_cards/
├── community/
├── stability/
├── agents/
├── evolution/
├── role_novelty/
├── generalization/
├── integration/
└── competition_package/
```

禁止覆盖：

```text
outputs/full_2022_2026_v3_1/
outputs/p8_competition_evidence_v1/
outputs/discovery_phase0_to4_v3/
outputs/agent_governance_v1_3_acceptance/
outputs/competition_showcase_v1/
AIDD/P8正式冻结案例
岗位、技能、场景正式字典
正式图谱和registry
```

## 2. 统一比赛工程原则

### 2.1 数据与评审

- 2022—2026 统一使用当前冻结字典，这是明确的比赛工程选择，不重新构造历史字典。
- 历史比较仍执行 JD as-of：目标年之后 JD 不参与目标年的 IDF、图、候选、评分和治理证据。
- 现有 80 条候选评审、Top20/Top50 裁决和 100 条社区语义评审可以复用于 v3.2 调整和内部比较。
- 不额外区分开发、独立验证和盲测；报告统一称“当前比赛内部人工评审样本”。
- 只保留仓库安全规则：真实受限 blind/holdout/gold 等资产不得被误读为业务输入。
- 2026 继续披露为截至 2026-03-10 的部分年度。

### 2.2 复用优先

- 已有实现先登记、测试、适配，再决定是否修改；禁止为展示“新代码量”重复造轮子。
- 社区实验优先复用 `scripts/run_community_algorithm_experiments.py` 与现有 T12—T17 结果。
- Agent 与自主进化优先复用 `src/agent_governance/`、`config/agent_governance_v1.json` 和 `outputs/agent_governance_v1_3_acceptance/`。
- 既有负向结果必须保留：C2/D 尚未证明优于 C1，不能通过删除旧结果或换口径掩盖。

### 2.3 比赛价值门

每个新增任务开始前必须至少回答一个问题：

```text
是否形成可展示创新点？
是否补强现有真实弱点？
是否产生可量化对比？
是否提高证据可解释性？
是否完成比赛复现/安全/交付？
```

五项均为否时，该任务不得进入 P0。

### 2.4 API与安全

- 默认使用已有冻结 replay、缓存和本地确定性路径。
- 真实模型 API 仅在现有证据不足以完成当前任务时运行，并显式记录模型、调用数、费用、延迟和预算。
- Agent 工具只读、白名单、有迭代/调用/超时/预算上限。
- Agent 不得自动发布新岗位、修改正式字典或自动 Promote。

## 3. 状态、审计与变更控制

状态只允许：

```text
PENDING / IN_PROGRESS / PASS / FAIL / BLOCKED / NOT_APPLICABLE
```

每步固定流程：

```text
读取现有资产
→ 判断复用/适配/新增
→ 实现或运行
→ 生成机器可读审计
→ 执行测试和一致性检查
→ 记录异常、负向结果与处置
→ 阶段门判定
→ 回写本TODO
```

审计 JSON 最低字段：

```text
schema_version, task_id, status
started_at, completed_at
inputs, input_sha256
configuration, config_sha256
code_version
outputs, output_sha256
counts, metrics, checks
warnings, errors
external_api_called
restricted_data_read
formal_asset_writes
frozen_asset_drift
next_gate
```

## 4. 总体优先级

### P0：比赛模块完成前必须收口

1. 版本注册与冻结资产复核；
2. 既有社区、Agent和自主进化资产复用清单；
3. Evidence Card；
4. CommunityBackend 与比赛内部任务比较；
5. Candidate Stability 与 Cross-Algorithm Consensus；
6. 当前 v3.1 候选与多智能体治理贯通；
7. Agent A/B/C1/C2/D 主实验、关键角色消融与稳定性证据；
8. ReviewedCase—Diagnosis—Challenger—Replay—Human Promotion 完整自主进化演示；
9. 最终模块集成、声明、安全、测试和比赛证据包。

### P1：时间允许优先补强

1. Stable Core 额外任务价值实验；
2. RoleNovelty 四类证据；
3. 社区 Top50 扩展评审；
4. Leave-Source-Out；
5. Leave-Enterprise-Out；
6. 更大规模 Agent 重复运行。

### 不做或默认不重跑

- 年度历史字典重建；
- 新的开发/验证/盲测三分区；
- 全量上游结构化重复抽取；
- LPA、Infomap 等更多社区算法堆叠；
- 复杂神经排序模型；
- 自动正式发布与自动策略晋升。

## 5. 执行清单

| ID | 任务 | 关键产物 | 状态 |
|---|---|---|---|
| V32-T00 | v3.2协议注册与父版本冻结复核 | protocol、manifest、审计 | `PASS` |
| V32-T01 | 既有资产复用与缺口清单 | reuse matrix | `PASS` |
| V32-T02 | Evidence Card Schema | schema、字段谱系 | `PASS` |
| V32-T03 | Evidence Card Generator | JSON/HTML卡片 | `PASS` |
| V32-T04 | CommunityBackend统一适配 | 三后端接口 | `PASS` |
| V32-T05 | AIDD/历史案例兼容回归 | case recovery | `PASS` |
| V32-T06 | Candidate Stability Layer | 稳定性字段 | `PASS` |
| V32-T07 | Cross-Algorithm Consensus | 候选共识 | `PASS` |
| V32-T08 | 社区算法比赛内部任务比较 | champion decision | `PASS` |
| V32-T09 | 比赛社区后端冻结 | single/hybrid backend | `PASS` |
| V32-T10 | 当前候选GovernanceBundle适配 | agent input bundles | `PASS` |
| V32-T11 | Agent比赛协议与既有结果继承 | protocol、baseline | `PASS` |
| V32-T12 | No-Agent/Single-Agent/C1/C2/D比较 | agent ablation | `PASS` |
| V32-T13 | Agent关键角色逐项消融 | component ablation | `PASS` |
| V32-T14 | Agent稳定性与成本 | stability/cost | `PASS` |
| V32-T15 | Agent比赛Champion判定 | agent champion | `PASS` |
| V32-T16 | 当前人工反馈转ReviewedCase | reviewed cases | `PASS` |
| V32-T17 | Evolution Diagnosis | diagnosis | `PASS` |
| V32-T18 | GovernanceGenome与Challenger | challenger config | `PASS` |
| V32-T19 | Champion-Challenger Replay | replay metrics | `PASS` |
| V32-T20 | Promotion Proposal与Human Gate | proposal/audit | `PASS` |
| V32-T21 | 自主进化比赛演示 | before/after demo | `PASS` |
| V32-T22 | RoleNovelty证据增强 | 四类边界证据 | `PASS` |
| V32-T23 | 可选泛化补强 | source/company | `PASS` |
| V32-T24 | 最终模块主链集成 | end-to-end | `PASS` |
| V32-T25 | 最终声明与安全审计 | claims/safety | `PASS` |
| V32-T26 | 最终测试与干净复现 | reproducibility | `PASS` |
| V32-T27 | 比赛模块证据包 | competition package | `PASS` |

## 6. P0-A：注册、复用和Evidence Card

### V32-T00 — v3.2协议注册与冻结复核

生成：

```text
config/competition_v3_2_protocol.json
outputs/competition_v3_2/manifests/v3_2_parent_manifest.json
outputs/competition_v3_2/audits/V32_T00_registration.json
```

登记：v3.1 manifest、T22审计、图、候选、T15、字典、P8/AIDD、Agent v1.3发布清单的路径和 SHA256。

PASS：父资产存在；v3.1/P8/AIDD哈希无变化；新输出独立；正式资产写入0；受限数据读取0。

### V32-T01 — 既有资产复用与缺口清单

逐项登记：

```text
社区算法比较代码与T12结果
五维/边权消融
Bootstrap与历史回放
当前164候选及人工标签
Agent A/B/C1/C2/D代码和50例结果
ReviewedCase/Diagnosis/Genome/Challenger/Replay/Promotion实现
AIDD Agent replay与C1/C2/D受控比较
比赛交付脚本和测试
```

每项标记：`REUSE_AS_IS / ADAPT / EXTEND / MISSING / HISTORICAL_NEGATIVE_RESULT`。

PASS：无重复建设；每个后续任务能指向复用入口和真实缺口。

### V32-T02 — Evidence Card Schema

基础字段：候选ID、年份、部分年度、通道、社区算法、技能、职责、标题、四类支持度、五维分数、最近岗位、差异、QualityFlags、代表JD、人工标签、评审历史。

增强字段：社区稳定性、Stable Core、排名区间、跨算法共识、Agent轨迹、Evolution Before/After、策略差异和Human Gate。

卡片类型必须区分：

```text
CURRENT_2026_CANDIDATE
HISTORICAL_AIDD_CASE
EXISTING_POSITION_EVOLUTION_CASE
```

避免把旧AIDD、当前2026候选和既有岗位更新混成同一时间口径。

PASS：关键字段100%有机器或人工来源；不存在不可追溯展示字段。

### V32-T03 — Evidence Card Generator

输出 JSON + 静态 HTML；所有164个当前候选生成基础卡。重点展示至少包括：AIDD、NEW、UPDATE、DIRECTION、DEFER、REJECT、自主进化案例。

审计全部重点卡加至少20张普通卡：ID、技能、支持度、五维、标签、Evidence ID、部分年度和来源一致；数字/标签漂移0。

## 7. P0-B：社区算法、稳定性和比赛后端

### V32-T04 — CommunityBackend统一适配

统一接口：

```text
detect(graph, config, seed) -> communities
```

后端：当前确定性Louvain、标准多层Louvain、Leiden。只允许划分器和必要resolution不同；图、节点、边、权重、支持合同、候选门槛、五维和QualityFlags一致。

优先把现有实验适配层提取为可复用后端，不重写算法数学。

### V32-T05 — AIDD/历史案例兼容回归

继续使用统一冻结字典和2023 as-of JD边界。AIDD是比赛回归案例，不是唯一算法优劣依据。

输出：核心技能覆盖、weighted Jaccard、职责对应、治理路径、恢复状态。若某算法未恢复AIDD，可保留为Secondary/Challenger；不得为AIDD单例特调。

### V32-T06 — Candidate Stability Layer

优先复用当前20次Bootstrap结果，新增：

```text
community_stability
skill_core_stability
rank_median / rank_p10 / rank_p90
stability_level
```

建议阈值预先固定：HIGH≥0.80、MEDIUM 0.50—0.80、LOW<0.50；LOW只标风险，不自动删除。

技能稳定率：技能在候选匹配社区中出现次数/候选被匹配次数；≥0.70为Stable Core。

### V32-T07 — Cross-Algorithm Consensus

使用weighted Jaccard与核心技能覆盖对齐三算法候选，输出共识算法数、最佳匹配、是否跨算法稳定。第一阶段只作证据，不直接加入五维总分。

分析共识与当前内部人工标签、治理产出率和Bootstrap稳定性的关系。

### V32-T08 — 社区算法比赛内部任务比较

复用当前人工标签；仅对没有现成标签且进入各算法Top20的重点独有候选补最少必要人工判断。无需新建独立验证集。

指标：内部样本NEW Precision/NDCG、治理产出率、REJECT/DEFER、语义三档、modularity、conductance、稳定性、运行时间和内存。

语义三档继续明确为实际提交口径，不反推预注册五档。

### V32-T09 — 比赛社区后端冻结

允许：

```text
DETERMINISTIC_LOUVAIN_CHAMPION
LEIDEN_CHAMPION
LOUVAIN_LEIDEN_HYBRID
NO_CLEAR_WINNER_KEEP_BASELINE
```

选择服务于比赛综合表现，不以单一modularity决定。若采用Hybrid，必须明确候选合并、对齐、去重和ID规则。

## 8. P0-C：多智能体治理比赛主实验

### V32-T10 — 当前候选GovernanceBundle适配

把v3.1候选、四类支持度、五维、职责、标题、最近岗位、QualityFlags、稳定性和共识转换为现有Agent GovernanceBundle/EvidenceScope，不修改正式候选和人工标签。

### V32-T11 — Agent比赛协议与既有结果继承

继承现有A/B/C1/C2/D定义、模型网关、白名单工具、预算、安全门和v1.3负向结论。比赛内部评审样本可复用，不额外划分数据集。

必须冻结：候选集合、模型/缓存、提示词、EvidenceScope、迭代/调用/成本上限、评价口径。

### V32-T12 — No-Agent/Single-Agent/C1/C2/D比较

比较：确定性规则、Single-Agent、固定多角色C1、有界工具C2、策略Challenger D。

优先复用已有50例结果；只有当前Bundle字段变化会影响结论时才补跑。所有已有和新增结果分开报告。

任务指标：内部样本Macro-F1、各类Precision/Recall/F1、False NEW、DEFER、与人工标签一致率。证据指标：无证据关键字段、越权证据、Evidence Coverage、引用正确率。工程指标：调用、Token、费用、延迟、工具数。

C2/D无提升时必须如实保留，但不影响其作为“有界自主、可审计、安全降级”的机制创新展示。

### V32-T13 — Agent关键角色逐项消融

至少完成：去Falsifier、去Evidence Auditor；时间允许再做去Novelty Advocate和去Arbitration。固定候选、模型、预算、EvidenceScope，每次只移除一项角色能力。

解释重点：Falsifier对False NEW的作用；Auditor对证据错误/越权的作用；Novelty对NEW漏判的作用；Arbitration对争议强判的作用。

### V32-T14 — Agent稳定性与成本

重点候选至少重复10次或复用现有重复轨迹；报告标签一致率、证据Jaccard、工具调用Jaccard、DEFER稳定性、均值/标准差/最差值和成本。

温度为0或模型不支持seed时必须如实登记，不能虚构seed稳定性。

### V32-T15 — Agent比赛Champion判定

允许C1继续成为效果Champion，同时C2/D作为创新与审计Challenger。Champion判定与创新机制存在性分开：效果无提升不等于机制未实现。

## 9. P0-D：策略级自主进化核心创新

### V32-T16 — 当前人工反馈转ReviewedCase

复用现有ReviewedCase Schema和人工门槛。只有具有人工最终标签、Agent原判断、可追溯Evidence和明确修正的比赛内部案例进入记忆。

### V32-T17 — Evolution Diagnosis

复用现有确定性/结构化诊断器，覆盖OVER_CREATE_NEW、MISS_NEW、UPDATE_AS_NEW、DIRECTION_AS_NEW、证据不足、来源集中、边界检查缺失、工具检索不足、MULTI_CAUSE和UNKNOWN。

人工抽查诊断；允许UNKNOWN/MULTI_CAUSE，不为展示强行单因归类。

### V32-T18 — GovernanceGenome与Challenger

只允许白名单策略变化：检索TopK、ReviewedCase TopK、边界检查、DEFER阈值、Agent/模型路由和工具优先级。

数据隔离、Evidence ID、正式写入、人工审批、部分年度保护、预算硬限制和安全输出目录禁止进化。

### V32-T19 — Champion-Challenger Offline Replay

在相同案例、模型和EvidenceScope下比较Champion与Challenger；报告行为、轨迹、任务、证据、安全、费用和延迟变化。

比赛演示最低要求是证明：人工反馈确实改变策略，策略确实改变后续检索/判断行为。只有指标真实改善时才声明内部样本效果提升。

### V32-T20 — Promotion Proposal与Human Gate

系统只能生成proposal，包含策略diff、指标diff、风险、回滚目标和建议；未经人工批准Active Champion哈希不得变化。

### V32-T21 — 自主进化比赛演示

形成一个可从空白演示目录复现的完整案例：

```text
旧策略错误/不足
→ 人工纠正
→ ReviewedCase
→ 自动错误归因
→ 白名单Challenger
→ 离线Replay
→ 策略和行为变化
→ Promotion Proposal
→ 人工批准或拒绝
→ 可回滚记录
```

该任务是v3.2比赛创新核心，不因C2/D历史效果为负而删除；正确叙事是“受约束、自审计、有人类最终控制的策略级自主进化”。

## 10. P1：岗位边界与泛化补强

### V32-T22 — RoleNovelty证据增强

保留原SkillNovelty，不静默改写五维历史结果；新增Skill、Responsibility、Title、Combination四类边界证据，先进入Evidence Card和Agent Governance，不强制并入Overall。

### V32-T23 — 可选泛化补强

时间允许时完成主要来源Leave-Source-Out和10%/20%企业留出。统一字典继续使用；历史部分只复用已完成T17的统一字典as-of回放，不重建逐年字典。

## 11. P0-E：最终集成与比赛交付

### V32-T24 — 最终模块主链集成

```text
v3.1可信JD与duplicate-aware资产
→ 比赛社区后端 + Emerging
→ Candidate
→ Stability + Consensus
→ 5D Discovery Score
→ 职责/标题/边界证据
→ C1/C2/D多智能体治理
→ 五分类
→ Evidence Card
→ Human Review
→ ReviewedCase
→ Diagnosis/Challenger/Replay
→ Human Promotion Gate
```

只交付本人模块的结构化接口；不把队友负责的简历、匹配、学习路径、前端或视频作为本任务验收条件。

### V32-T25 — 最终声明与安全审计

禁止：治理产出率冒充新岗位准确率；Leiden结构更好冒充任务准确率最高；2026部分年度冒充全年；策略变化冒充模型权重训练；机制运行冒充效果必然提升。

允许：内部人工样本结果、统一字典as-of回放、结构/稳定性/成本比较、Agent机制与行为变化、有人类Promotion Gate的策略级自主进化。

安全检查：正式写入0、受限数据读取0、Agent越权0、自动发布0、自动晋升0、冻结漂移0。

### V32-T26 — 最终测试与干净复现

从空白`outputs/competition_v3_2/`子输出运行：Evidence Card、社区后端、稳定性、Agent replay、自主进化demo和最终审计。要求活动测试0失败、冻结漂移0、禁止写入0、关键链路可离线replay。

### V32-T27 — 比赛模块证据包

```text
competition_package/
├── 01_data_governance/
├── 02_community_algorithm/
├── 03_candidate_stability/
├── 04_role_boundary/
├── 05_multi_agent_ablation/
├── 06_autonomous_evolution/
├── 07_evidence_cards/
├── 08_human_evaluation/
├── 09_AIDD_case/
├── 10_reproducibility/
└── 11_audit_manifest/
```

## 12. 最终五道阶段门

### G1 展示门

Evidence Card重点字段追溯率100%，重点案例齐全，部分年度和四类支持度无误。

### G2 算法门

三社区后端公平比较完成；比赛后端或Hybrid规则冻结；稳定性和共识证据可展示。

### G3 多智能体门

既有v1.3资产已复用；当前候选Bundle贯通；A/B/C1/C2/D或可解释的复用证据完整；关键角色消融、稳定性、安全和费用有记录。

### G4 自主进化门

至少一个真实人工反馈案例完成ReviewedCase—Diagnosis—Challenger—Replay—Proposal—Human Gate闭环，并证明策略diff和行为diff真实发生。

### G5 模块比赛门

冻结漂移0、正式写入0、受限读取0、测试0失败、声明审计通过、干净演示可复现、比赛模块证据包完整。

只有G1—G5全部PASS，才允许标记：

```text
JD_DISCOVERY_MODULE_V3_2_COMPETITION_READY
```

## 13. 推荐执行顺序

```text
V32-T00 → T01
→ T02 → T03
→ T04 → T05 → T06 → T07 → T08 → T09
→ T10 → T11 → T12 → T13 → T14 → T15
→ T16 → T17 → T18 → T19 → T20 → T21
→ T22/T23（按时间选做）
→ T24 → T25 → T26 → T27
```

## 14. 本轮最终比赛叙事

> Career Starmap 从大规模招聘JD中构建duplicate-aware技能图，通过确定性Louvain、标准Louvain和Leiden公平比较发现正在形成的能力结构，并用Bootstrap稳定性、Stable Skill Core和跨算法共识判断候选是否偶然形成；系统随后结合五维评分、职责、标题和已有岗位反证，由证据约束型多智能体完成NEW、UPDATE、DIRECTION、DEFER、REJECT边界治理。人工纠正可被转化为ReviewedCase，系统自动诊断错误模式、在安全白名单内生成治理策略Challenger，并通过离线Replay、人工Promotion Gate和回滚记录形成可审计的策略级自主进化闭环。系统不自动发布新岗位，所有结果均能回到独立支持、原始证据、Agent轨迹和人工决策。

## 15. 变更记录

| 日期 | 变更 | 原因 |
|---|---|---|
| 2026-08-17 | 建立初稿 | v3.1完成后的比赛增强规划 |
| 2026-08-17 | 当前修订 | 限定本人负责模块；取消额外数据分区和历史字典重建；统一字典保留；现有Agent/进化资产改为复用贯通；Candidate Stability升P0；多智能体自主进化继续作为核心创新P0 |

## 16. 执行日志

| 日期 | 任务 | 结果 | 审计与说明 |
|---|---|---|---|
| 2026-08-17 | V32-T00 | `PASS` | 登记13项关键父资产；图3,186节点/21,315边、164候选一致；P8 63/63哈希一致；冻结漂移0；见`outputs/competition_v3_2/audits/V32_T00_registration.json` |
| 2026-08-17 | V32-T01 | `PASS` | 20项能力中REUSE_AS_IS=9、ADAPT=4、EXTEND=3、MISSING=3、历史负向结果=1；声明复用路径缺失0；见`outputs/competition_v3_2/audits/V32_T01_reuse_audit.json` |
| 2026-08-17 | V32-T02 | `PASS` | Evidence Card覆盖当前候选、历史案例、既有岗位演化三种类型；17个顶层必填字段与四维证据约束通过；见`outputs/competition_v3_2/audits/V32_T02_evidence_card_schema.json` |
| 2026-08-17 | V32-T03 | `PASS` | 生成164张当前候选卡与1张历史AIDD卡，共332个JSON/HTML文件；Schema错误0、候选覆盖率100%；见`outputs/competition_v3_2/audits/V32_T03_evidence_card_generator.json` |
| 2026-08-17 | V32-T04 | `PASS` | 三后端共用冻结图、权重、resolution与seed契约；均完整覆盖3,186节点且同种子可重复；当前后端精确复现119个冻结原始社区；见`outputs/competition_v3_2/audits/V32_T04_community_backend.json` |
| 2026-08-17 | V32-T05 | `PASS` | AIDD 2023冻结15技能簇由当前后端100%恢复，标准Louvain次级兼容，Leiden默认粒度未恢复；未以单案例决定冠军；见`outputs/competition_v3_2/audits/V32_T05_aidd_backend_regression.json` |
| 2026-08-17 | V32-T06 | `PASS` | 复用20次Bootstrap协议并补齐164个候选级字段；HIGH=1、MEDIUM=11、LOW=152，LOW仅作风险不自动删除；见`outputs/competition_v3_2/audits/V32_T06_candidate_stability.json` |
| 2026-08-17 | V32-T07 | `PASS` | 55/164候选达到至少两算法共识；复用105个人审标签，共识稳定候选可治理标签率94.59%、非共识稳定为73.53%；共识未写入五维分数；见`outputs/competition_v3_2/audits/V32_T07_cross_algorithm_consensus.json` |
| 2026-08-17 | V32-T08 | `PASS` | 三后端直接语义Top20均为17/20 COHERENT；替代后端无直接NEW任务标签，未伪造Precision/NDCG；见`outputs/competition_v3_2/audits/V32_T08_community_internal_comparison.json` |
| 2026-08-17 | V32-T09 | `PASS` | 冻结`NO_CLEAR_WINNER_KEEP_BASELINE`，默认确定性Louvain，标准Louvain/Leiden保留Challenger，共识不改五维；见`outputs/competition_v3_2/audits/V32_T09_community_backend_freeze.json` |
| 2026-08-17 | V32-T10 | `PASS` | 164个当前候选全部生成GovernanceBundle与EvidenceScope，1,304条允许证据，部分年度与自动发布禁令锁定；见`outputs/competition_v3_2/audits/V32_T10_governance_bundle_adapter.json` |
| 2026-08-17 | V32-T11 | `PASS` | 冻结A/B/C1/C2/D、提示词、预算、缓存、当前Bundle哈希和既有v1.3负向结论；见`outputs/competition_v3_2/audits/V32_T11_agent_protocol.json` |
| 2026-08-17 | V32-T12 | `PASS` | 单独继承既有50例真实实验、1,441次模型调用和10.673047元成本；未冒充当前164候选新跑结果；见`outputs/competition_v3_2/audits/V32_T12_agent_ablation.json` |
| 2026-08-17 | V32-T13 | `PASS` | 在冻结AIDD案例形成去Falsifier与去Auditor机制反事实，明确未伪装成多案例效果量；见`outputs/competition_v3_2/audits/V32_T13_role_ablation.json` |
| 2026-08-17 | V32-T14 | `PASS` | AIDD冻结replay重复10次，标签/证据/工作流事件一致率均100%，API调用和费用为0；见`outputs/competition_v3_2/audits/V32_T14_agent_stability_and_cost.json` |
| 2026-08-17 | V32-T15 | `PASS` | C1_FIXED_EXTENDED保留效果Champion，C2/D作为可审计创新Challenger，未声称效果优于C1；见`outputs/competition_v3_2/audits/V32_T15_agent_champion.json` |
| 2026-08-17 | V32-T16 | `PASS` | 105个人工最终案例转换为可追溯ReviewedCase；legacy development仅为既有Schema字面值，未新划分数据集；见`outputs/competition_v3_2/audits/V32_T16_reviewed_cases.json` |
| 2026-08-17 | V32-T17 | `PASS` | 执行结构化错误诊断并扩展MISS_NEW等比赛所需错误族，保留UNKNOWN/MULTI_CAUSE；见`outputs/competition_v3_2/audits/V32_T17_evolution_diagnosis.json` |
| 2026-08-17 | V32-T18 | `PASS` | 基于MISS_NEW生成白名单Challenger：路由阈值0.72→0.70、memory TopK 0→1，安全规则哈希不变；见`outputs/competition_v3_2/audits/V32_T18_challenger.json` |
| 2026-08-17 | V32-T19 | `PASS` | 同105例离线回放产生20次真实行为变化；Challenger准确率下降0.95个百分点、重大错误率上升17.14个百分点，未夸大效果；见`outputs/competition_v3_2/audits/V32_T19_champion_challenger_replay.json` |
| 2026-08-17 | V32-T20 | `PASS` | 自动形成KEEP_CHAMPION提案，记录diff、风险和回滚目标，Active Champion哈希未变；见`outputs/competition_v3_2/audits/V32_T20_promotion_proposal.json` |
| 2026-08-17 | V32-T21 | `PASS` | 形成九步自主进化JSON/HTML演示，证明反馈→诊断→策略→行为→拒绝晋升闭环；见`outputs/competition_v3_2/audits/V32_T21_evolution_demo.json` |
| 2026-08-17 | V32-T22 | `PASS` | 164候选新增Skill/Responsibility/Title/Combination四类证据且不改Overall；同时暴露职责字段0/164；见`outputs/competition_v3_2/audits/V32_T22_role_novelty.json` |
| 2026-08-17 | V32-T23 | `PASS` | 企业10%/20%留出结构存活率分别44.87%/30.77%；当前仅一类有效来源，Leave-Source-Out不可行并已披露；见`outputs/competition_v3_2/audits/V32_T23_generalization.json` |
| 2026-08-17 | V32-T24—T27 | `PASS` | 主链集成、声明安全、459项测试+1 subtest、空白离线切片和373文件证据包均通过；G1—G5全PASS，包内文件0缺失/0漏登记/0哈希错配；见`outputs/competition_v3_2/audits/V32_T27_final_delivery.json`与`V32_T27_package_manifest_audit.json` |

## 17. 比赛叙事增强阶段（V32-T28—T33）

本阶段不推翻或重跑已经通过的T00—T27，只补强本人负责模块的职责证据、社区算法直接任务比较材料、案例链路与答辩口径。任何自动抽取内容均为证据层，不写回冻结候选；任何缺少人工五分类的数据均保持空白，不计算或宣称任务指标。

| ID | 任务 | 主要产物 | 状态 |
|---|---|---|---|
| V32-T28 | 叙事增强协议与边界冻结 | protocol、parent manifest、audit | `PASS` |
| V32-T29 | 候选职责原文证据补强 | 164候选职责证据、coverage audit | `PASS` |
| V32-T30 | 三算法Top20直接任务待审材料 | 审核工作簿、mapping、anti-fabrication audit | `PASS` |
| V32-T31 | 成功/历史/拦截三类案例 | case JSON/HTML、case audit | `PASS` |
| V32-T32 | 数字漏斗与答辩主叙事 | story playbook、demo route、claims table | `PASS` |
| V32-T33 | 最终叙事一致性审计 | final story audit、package supplement | `PASS` |

### V32-T28 — 叙事增强协议与边界冻结

边界：仅覆盖JD治理、新岗位发现、社区算法、多智能体治理与有人类晋升门的策略级自主进化；不把简历、人岗匹配、学习路径、前端、部署和视频设为验收门。登记所有冻结父资产哈希，后续每一步必须验证父资产未漂移。

### V32-T29 — 候选职责原文证据补强

仅从冻结结构化JD中提取与候选支持JD相连的职责原文，保存JD、企业、发布日期、内容哈希与逐字片段。不得把规则抽取片段称为标准化职责，不改候选五维分数、分类或默认后端；标准职责结论仍需人工确认。

### V32-T30 — 三算法Top20直接任务待审材料

在同图、同权重、同resolution、同seed、同候选拆分与支持门下生成三个后端各自Top20。五分类列初始必须为空；人工完成前，不得输出各算法NEW Precision/NDCG或冠军变更结论。

### V32-T31 — 三类比赛案例

分别形成成功发现、AIDD历史回放、错误拦截案例；机器结果、人工结论、负向证据和局限必须分栏，禁止只挑正向证据。

### V32-T32 — 答辩主叙事

固定“重复转载治理→时序技能图→社区候选→稳定性/共识→职责边界→多智能体审查→自主进化与人工晋升门”主线，所有数字必须指向机器可读审计，不把55个多算法共识候选称为55个确认新岗位。

### V32-T33 — 最终审计

复核T28—T32状态、父资产哈希、人工标签防伪、部分年度、职责证据角色、案例一致性、声明边界、测试和补充交付包清单。只有全部通过才可标记叙事增强完成。

### 叙事增强执行日志

| 日期 | 任务 | 状态 | 结果与证据 |
|---|---|---|---|
| 2026-08-17 | V32-T28 | `PASS` | 六项边界检查全部通过；冻结6项父资产哈希，禁止改写候选/默认后端、伪造人工标签、自动发布/晋升及将部分年度冒充全年；见`outputs/competition_v3_2/audits/V32_T28_story_protocol.json` |
| 2026-08-17 | V32-T29 | `PASS` | 164/164候选均获得职责原文证据状态，共645条逐字片段（显式职责段569、动作句回退76）；0回溯失败、0内容哈希错配、父资产0漂移；全部锁定为证据层并要求人工确认；见`outputs/competition_v3_2/audits/V32_T29_responsibility_evidence.json` |
| 2026-08-17 | V32-T30 | `PASS` | 同图同契约生成三算法各Top20，共58个唯一审核任务/60个算法排名映射；工作簿4表视觉与公式检查通过，初始人工标签0/58；任务指标与冠军变更仍明确阻塞于人工填写；见`outputs/competition_v3_2/audits/V32_T30_community_task_review.json` |
| 2026-08-17 | V32-T31 | `PASS` | 形成具身智能成功发现、AIDD历史回放、机器高分语义混杂错误拦截三类JSON/HTML案例；每例均分离机器/人工结论并保留至少4项反证或限制；首次边界字符串审计FAIL已修正后重跑PASS；见`outputs/competition_v3_2/audits/V32_T31_story_cases.json` |
| 2026-08-17 | V32-T32 | `PASS` | 形成来源驱动的主故事链、正确分母数字漏斗、三分钟演示路线、七页PPT结构、声明表与评委问答；明确164/55/105为交叉集合，当前算法任务指标仍阻塞于58项人工审核；见`outputs/competition_v3_2/audits/V32_T32_story_playbook.json` |
| 2026-08-17 | V32-T33 | `PASS` | T28—T32、冻结父资产重哈希、11项针对性测试、部分年度/职责/Agent声明边界及25文件叙事补充包全部通过；包内0缺失/0漏登记/0哈希错配。最终标记`STORY_ENHANCEMENT_READY_WITH_PENDING_HUMAN_COMMUNITY_REVIEW`，明确58项人审未完成前不输出算法任务冠军；见`outputs/competition_v3_2/audits/V32_T33_final_story_audit.json` |

## 18. 人工提交接收与社区后端复审（V32-T34—T35）

本阶段只接收T30已经生成的同契约工作簿，不重跑2022—2026主数据、不改A—M冻结证据列、不覆盖T08/T09历史结论。读取人工标签前先冻结后端更换门槛；只有58个唯一任务全部合法、证据列逐格一致、提交快照哈希一致后，才允许计算三算法Top20直接任务指标。任何挑战者即使满足门槛，也不得自动改写默认后端，必须保留人工批准门。

| ID | 任务 | 验收准则 | 状态 |
|---|---|---|---|
| V32-T34 | 接收并审计三算法直接任务人审 | 58/58标签合法；A—M零漂移；原件/快照哈希一致；60条排名映射完整；公式错误0 | `PASS` |
| V32-T35 | 按冻结规则复审默认后端 | 同时检查NEW Precision、NDCG、可治理率、语义一致、AIDD回放与种子稳定性；禁止只按模块度或单指标换后端 | `PASS` |

### V32-T34 — 人审接收与直接任务指标

冻结规则：挑战者相对当前后端的NEW Precision@20必须绝对提高至少0.10、二值NDCG@20至少提高0.05、可治理率与语义一致率不得下降、AIDD回放不得为`NOT_RECOVERED`，且20次种子ARI均值不低于0.75、最小值不低于0.60。所有门槛为“且”关系。

审计结果：58个唯一任务、60条算法排名映射全部验收；A—M冻结证据列逐格零差异；58/58标签合法且均有审核人；公式错误0；原提交与项目快照SHA-256一致。

### V32-T35 — 后端复审与比赛口径

当前确定性Louvain、标准Louvain、Leiden的NEW Precision@20分别为0.05、0.05、0.10；二值NDCG@20分别为0.430677、0.500000、0.394138；可治理率分别为0.85、0.85、0.75。标准Louvain没有增加NEW数量；Leiden虽增加1个NEW，但NDCG与可治理率下降且AIDD未恢复。没有挑战者通过全部联合门槛，结论仍为`NO_CLEAR_WINNER_KEEP_BASELINE`。

三种算法产生的不同技能簇都被人工规范为“AI Agent工程师”NEW，Leiden另补充“AI推理优化工程师”NEW。比赛叙事采用“确定性主线保证稳定ID与历史连续性，标准Louvain/Leiden作为挑战者扩召回与交叉佐证”，不宣称任何替代算法全面胜出。

### 人工提交阶段执行日志

| 日期 | 任务 | 状态 | 结果与证据 |
|---|---|---|---|
| 2026-08-17 | V32-T34 | `PASS` | 工作簿58/58标签、58个唯一ID、60条算法映射、A—M冻结证据零漂移、审核人及公式检查全部通过；原件与快照哈希一致；见`outputs/competition_v3_2/audits/V32_T34_community_task_review_ingestion.json` |
| 2026-08-17 | V32-T35 | `PASS` | 标准Louvain仅NDCG高0.069323但NEW Precision无增益；Leiden Precision高0.05但NDCG低0.036539、可治理率低0.10且AIDD未恢复；均未通过联合门槛，默认后端不变；见`outputs/competition_v3_2/audits/V32_T35_community_backend_post_human_review.json` |

## 19. 最终展示、文档与对外交付（V32-T36—T40）

本阶段不重跑或改写v3.1全量主资产，不录制视频，也不把简历、匹配、学习路径、前端、部署和全项目联调纳入验收。目标是把已经通过的技术结果固化为唯一事实源、可编辑展示页、安全GitHub副本和可直接上传的交付包。

| ID | 任务 | 验收准则 | 状态 |
|---|---|---|---|
| V32-T36 | 最终边界与事实审计 | 最新去重主资产、58项人审、后端结论、自主进化结论一致；冻结父资产零漂移 | `PASS` |
| V32-T37 | 展示层收尾 | 三页可编辑PPT；3页完整；预览与版式检查通过；不含视频路线 | `PASS` |
| V32-T38 | 当前文档一致性 | 9份当前核心文档无旧“待重跑/待人审”状态；责任边界一致 | `PASS` |
| V32-T39 | handoff、GitHub与外发包重建 | 公开测试19项、根目录回归6项及smoke通过；无原始JD、人审原表、视频和本机路径 | `PASS` |
| V32-T40 | 最终交付审计 | 19项检查全部通过；2个ZIP哈希有效；公开清单221文件零错配；父资产零漂移 | `PASS` |

### 最终阶段执行日志

| 日期 | 任务 | 状态 | 结果与证据 |
|---|---|---|---|
| 2026-08-17 | V32-T36 | `PASS` | 建立`competition_fact_sheet_v3_2.json`唯一当前事实源，并在旧事实表保留P8兼容层；全量去重、人审和决策一致；见`V32_T36_final_scope_and_fact_audit.json` |
| 2026-08-17 | V32-T37 | `PASS` | 完成“八步证据闭环、三算法比较、自主进化拒绝错误策略”三页可编辑PPT；页数、预览、溢出与范围检查通过；见`V32_T37_presentation_final_audit.json` |
| 2026-08-17 | V32-T38 | `PASS` | README、HANDOFF、全量状态、实验数字、材料索引和最终交付说明全部更新；9份核心文档旧状态命中0；见`V32_T38_document_consistency_audit.json` |
| 2026-08-17 | V32-T39 | `PASS` | 根目录针对性测试6项、GitHub公开测试19项及安全smoke全部通过；重建两类外发包，排除原始/全量JD、人工填写表、审核身份、视频和inspect文件；见`V32_T39_github_export_tests.json` |
| 2026-08-17 | V32-T40 | `PASS` | 最终19项一致性、安全、哈希、同步、ZIP和冻结资产检查全部通过；最终标记`JD_DISCOVERY_V3_2_FINAL_EXTERNAL_DELIVERY_READY`；见`V32_T40_final_external_delivery_audit.json` |

### 计划关闭规则

V32-T00—T40全部PASS，本计划关闭。今后只有新增数据源/年份、统一字典、重复转载规则、图公式/阈值、人工标签或默认后端发生实质变化时，才创建新版本并重跑受影响任务及全部下游审计；不得在当前版本上静默改数。
