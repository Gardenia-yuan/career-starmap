# Career Starmap 项目完整材料包（挑战杯写作与交付版）

> 本文件由当前项目知识库自动汇编，用于大型项目书、研究报告、PPT 和答辩材料写作。设计规范见根目录 v3.0 最终执行方案；所有对外数字以 `competition_fact_sheet.json` 为准。候选结论不等于正式岗位发布。

## 使用说明

- 可直接拆分章节进入项目书，但要保留限制和口径边界；
- 算法公式、资产路径、阶段状态均来自当前实现文档；
- 需要压缩篇幅时，优先删除实现细节，不删除数据风险和实验限制；
- 更新任何事实后，应先更新 current 文档，再运行 P8 重新汇编。

---

# 项目总览与当前状态

## 1. 一句话理解项目

Career Starmap（职海星图）是一套从招聘 JD 中识别“市场能力结构变化”的研究与治理系统：它先发现值得关注的技能组合，再用职责闭环、业务产出、已有岗位解释和人工审核判断这些组合究竟是新岗位候选、已有岗位能力更新、岗位方向/变体，还是证据不足的观察项。

项目刻意不把“出现新标题”“出现新技能”“模型给出高分”直接等同于“产生新岗位”。最终对象是可审计的候选资产和能力变化建议，而不是自动发布的岗位标准。

## 2. 项目解决什么问题

招聘市场中的新岗位通常不是在某一天突然拥有统一名称。更常见的演化顺序是：

1. 多家企业开始组合使用一组技能；
2. 这些技能逐渐形成稳定的职责流程；
3. 职责产生相对独立的业务产出；
4. 企业对岗位边界形成重复认知；
5. 岗位名称才逐渐统一。

如果只看标题，会受到别名、营销包装和职位层级影响；如果只看技能，会把“已有岗位学习新工具”误判为“新岗位”；如果直接按 JD 行数统计，又会被重复发布、跨站转载和模板复用放大。Career Starmap 因此把问题拆成“发现”和“治理”两段。

## 3. 当前六模块架构

| 模块 | 解决的问题 | 当前实现 |
|---|---|---|
| 多来源招聘 JD | 从哪里获得市场证据 | 本地历史数据为主；`jd-source-hub` 是可选输入服务 |
| 可信数据治理 | 如何避免坏数据、重复和未来泄漏 | 字段校验、时间隔离、duplicate-aware 统计、来源风险标记 |
| 技能共现图 | 如何把大量 JD 变成能力结构 | 技能为节点、独立 JD 共现为边，结合 Jaccard、PMI、IDF 加权 |
| 双通道能力簇发现 | 如何兼顾全局社区与局部新兴结构 | Louvain + Emerging-seed |
| 职责证据与反证 | 如何判断是否形成岗位边界 | 职责、产出、场景证据；最近已有岗位基线；多角色反证 |
| 统一治理出口 | 候选最终流向哪里 | 新岗位候选、已有岗位更新、方向/变体、暂缓、驳回 |

## 4. 当前真实完成度

截至 2026-08-12，比赛版 P0—P8 已闭环：

- P0—P4：严格历史发现层成立；
- Phase 5：9 个高价值候选完成职责、业务产出和场景补证；
- Phase 5.5：建立最近已有岗位语义基线；
- Phase 6：完成治理规则复算、人工二审准备与结果校验；
- Phase 7：生成新岗位候选资产和已有岗位能力更新候选；
- Experiment A—F：全部形成可追溯结果；
- P8：证据冻结、图表、答辩、视频、GitHub 交付均已生成。

当前状态码为 `P8_COMPETITION_DELIVERY_READY`，意思是比赛交付链完成，不等于生产系统上线。

## 5. 当前结论

### 5.1 AIDD

AIDD 的稳定候选 ID 为 `CAND_2023_D7080B349414`。它在 2022 基线、2023 目标窗口的严格历史重放中排名 38，Discovery Score 为 0.8079，获得 40 个独立 JD、32 家企业支持。经人工二审后状态为 `HUMAN_APPROVED_NEW_POSITION_CANDIDATE`。

它仍然是候选资产，发布状态为 `NOT_PUBLISHED`，没有进入正式岗位字典。

### 5.2 其他候选

9 个治理样本最终分布为：NEW 1、UPDATE 3、DIRECTION 3、DEFER 2、REJECT 0。其含义是：新兴能力信号大多有价值，但价值不一定体现为创造新岗位；更多信号应回流到已有岗位演化或继续观察。

### 5.3 已有岗位能力演化

Phase 7 已生成算法工程师与运维工程师的 `AbilityUpdateBundle`，系统建议均为 `PARTIAL_ACCEPT_RECOMMENDED`，领域审核状态均为 `HUMAN_PENDING`。项目没有写入正式能力画像。

## 6. 当前没有做什么

- 没有自动发布岗位；
- 没有自动修改岗位字典、技能字典或正式图谱；
- 没有把 88.89% 表述为准确率；
- 没有把 8 个 Emerging 候选表述为 8 个新岗位；
- 没有把 2024—2026 数据用于 AIDD 的 2023 年发现；
- 没有完成 T15 重复簇回灌后的 2026 全量 v3.0 重跑；
- 没有提供生产级实时采集、增量图、自动发布和回滚系统。

## 7. 三套事实层不要混用

| 层次 | 主要位置 | 用途 |
|---|---|---|
| 设计规范 | 根目录 v3.0 最终执行方案 | 解释为何这样设计、完整公式与停止条件 |
| 当前实现 | `docs/project_docs/current/`、代码、配置 | 解释今天实际有哪些模块、怎样运行、哪些已实现 |
| 冻结比赛事实 | `competition_fact_sheet.json`、`outputs/p8_competition_evidence_v1/` | 项目书、PPT、答辩引用数字的唯一来源 |

历史文档只能用于追溯决策过程，不能覆盖当前事实层。

## 8. 推荐阅读路径

- 想快速理解：本文件 → 系统架构 → AIDD 案例 → 当前状态与限制；
- 想接手代码：主链数据流 → 代码配置角色 → 运行复现 → 测试安全；
- 想写项目书：完整阅读本包，再使用“写作材料组织指南”和总材料；
- 想做 PPT：实验与数字 → 比赛图表与答辩材料 → `handoff/ppt/`。

---

# 系统架构与主链数据流

## 1. 端到端业务链路

```text
合法获取的招聘 JD
  → 输入适配与字段校验
  → 岗位、技能、场景结构化抽取
  → 原始证据视图 + 独立统计视图
  → 严格时间切片（as-of / target / future-validation）
  → 技能共现图
  → Louvain 全局社区 + Emerging-seed 局部候选
  → Hard Gates
  → 5D Discovery Score + QualityFlags
  → 高价值候选职责/产出/场景证据包
  → 最近已有岗位语义基线
  → 新颖性支持、已有岗位反证、证据审计
  → 通用治理规则
  → 人工二审
  ├─ 新岗位候选资产
  ├─ 已有岗位结构变化
  ├─ 方向/变体归档
  ├─ 延迟观察池
  └─ 驳回归档
  → 与岗位时序变化合并为 AbilityUpdateBundle
  → P8 冻结、图表、项目材料与 GitHub 安全导出
```

## 2. 数据在链路中的形态变化

| 层 | 核心对象 | 典型字段 | 下游用途 |
|---|---|---|---|
| 原始输入 | Raw JD | 年份、标题、公司、正文、来源 | 证据保全 |
| 结构化 JD | Structured JD | 标准岗位、技能、场景、证据片段 | 图与趋势计算 |
| 独立分析单元 | Independent Analysis Unit | duplicate cluster、代表记录、成员公司 | 防止转载放大 |
| 年度技能图 | Skill Graph | 节点、边、共现、Jaccard、PMI、权重 | 社区发现 |
| 能力簇 | Candidate Cluster | 技能、支持 JD、企业、凝聚度、通道 | 候选生成 |
| 发现候选 | Discovery Candidate | 稳定 ID、5D 分数、风险标记、证据索引 | 排序和筛选 |
| 语义证据包 | Semantic Evidence Bundle | 职责模式、产出、场景、连续原文片段 | 岗位边界判断 |
| 治理结果 | Governance Record | 四维判断、规则轨迹、Agent claims | 人工审核 |
| 人审资产 | Reviewed Governance Artifact | 决策、置信度、审核人、时间、备注 | Phase 7 分流 |
| 能力更新包 | AbilityUpdateBundle | 时序变化、结构变化、证据引用 | 已有岗位画像审核 |
| 比赛事实 | Fact Sheet / P8 evidence | 统一数字、哈希、实验结果 | 写作和答辩 |

## 3. 两种数据视图

### 3.1 Raw Evidence View

原始记录不因重复而消失。它保存原文、来源、抓取时间、公司和标题，用于回答“这条结论来自哪里”。它适合证据展示，不适合直接累计市场支持度。

### 3.2 Independent Analysis View

统计视图把重复或转载记录收敛成独立单元。图节点频次、边共现、Demand、企业扩散和候选支持度都应优先使用这一视图。一个 duplicate cluster 可以保留多个来源和公司，但统计贡献受约束。

## 4. 严格时间隔离

对目标年份 `T`：

- `as_of_records`：小于 `T` 的历史记录，用于已有岗位基线和历史频率；
- `target_records`：等于 `T` 的记录，用于当期图、候选生成和排名；
- `future_validation_records`：大于 `T` 的记录，只允许在候选已经产生以后验证持续性。

AIDD 的目标年是 2023，因此 2024—2026 不能参与 IDF、候选生成、排名、最近岗位判断或治理决策。代码入口是 `strict_data_views()`，核心历史指标在 `cluster_temporal_metrics()` 计算。

## 5. 模块与目录映射

| 模块 | 代码目录 | 当前地位 |
|---|---|---|
| 输入适配 | `src/acquisition/` | 基础依赖；外部采集默认不执行 |
| 结构化抽取 | `src/pipeline/`、`src/preprocessing/` | 数据底座；含仍被配置引用的兼容能力 |
| 趋势与时序变化 | `src/analytics/` | 主链下游分析 |
| 新岗位发现 | `src/discovery/` | P0—P5.5 核心实现 |
| Agent 与治理 | `src/agent_governance/` | Phase 6—7 核心实现及可复用框架 |
| 比赛证据适配 | `src/competition/` | P8 冻结结果汇总，不重新发明算法 |
| 阶段编排 | `scripts/` | 正式运行入口和实验重放入口 |
| 参数 | `config/` | 算法、成本、安全和实验口径 |
| 资产 | `data/`、`outputs/` | 输入字典、原始数据、阶段产物和冻结证据 |

## 6. 发现链与治理链为何分开

发现链追求召回：宁可多发现一些值得看的能力结构。治理链追求边界准确：要求职责、产出、已有岗位反证、来源独立性和人工确认。如果把两者混在一个分数里，高需求或高热度会掩盖证据缺口，也无法解释为什么候选没有成为新岗位。

因此 5D 分数只决定“先看谁”，四维语义治理决定“它是什么”，Human Review 决定“是否接受该建议”。

## 7. 写入边界

所有当前阶段产物都属于 shadow、candidate 或 reviewed-candidate 层。代码和配置明确设置：

- `formal_position_dictionary_write = false`；
- `formal_skill_dictionary_write = false`；
- `formal_graph_write = false`；
- `registry_write = false`。

这个边界保证研究链可以完整验证，但不会绕过组织岗位标准的正式治理流程。

---

# 当前主链代码、阶段和运行入口

## 1. 阶段总表

| 阶段 | 目标 | 入口 | 主要输入 | 主要输出 | 当前状态 |
|---|---|---|---|---|---|
| P0 | 冻结基线与资产哈希 | `run_discovery_phase0_to4.py` | v2 结构化 JD、配置 | `phase0_frozen_baseline.json` | PASS |
| P1 | 构建严格时间视图 | 同上 | 2022—2023 JD | as-of/target 统计 | PASS |
| P2 | duplicate-aware 统计 | 同上 | duplicate 元数据 | 独立分析单元 | PASS |
| P3 | 5D 候选发现 | 同上 | 技能图、历史基线 | 候选表、图、证据表 | PASS |
| P4 | AIDD strict replay | 同上 | 2022 基线、2023 目标 | 稳定候选及验证报告 | PASS |
| P5 | 候选语义增强 | `run_phase5_candidate_semantic_enrichment.py` | 9 个冻结候选、支持 JD | 职责/产出/场景证据包 | PASS |
| P5.5 | 最近岗位语义基线 | `run_phase5_5_existing_role_semantic_baseline.py` | AIDD、算法工程师历史/当期样本 | 四维比较 | PASS |
| P6.0 | Agent 治理原型 | `run_phase6_candidate_agent_governance.py` | Phase 5 包 | 9 候选治理矩阵 | 完成，作为 V1 依据 |
| P6.1 | 通用规则复算 | `run_phase6_1_governance_rule_recalibration.py` | V1 结果、V2 规则 | shadow 结果、规则轨迹 | PASS |
| P6.2 | 人工审核准备 | `run_phase6_2_human_review_queue.py` | shadow 结果、证据索引 | CSV/XLSX 审核包 | PASS |
| P6.3 | 人审结果校验 | `run_phase6_3_human_review_validation.py` | 已完成人审工作簿 | 校验报告、Phase 7 gate | PASS |
| P7 | 统一结果分流 | `run_phase7_existing_position_dual_channel.py` | 已验证人审结果、时序变化 | 新岗位资产、结构变化、更新包 | PASS |
| P8a | 冻结比赛证据 | `run_p8_competition_evidence.py` | P0—P7 产物 | A—F、案例、图表数据、哈希 | PASS |
| P8b | 生成交付物 | `build_p8_competition_delivery.py` | fact sheet、冻结证据 | 文档、图、handoff、GitHub export | READY |

## 2. 正式运行顺序

完整重放需要按阶段顺序执行，不能跳过前置资产：

```powershell
.\.venv\Scripts\python.exe scripts\run_discovery_phase0_to4.py
.\.venv\Scripts\python.exe scripts\run_phase5_candidate_semantic_enrichment.py
.\.venv\Scripts\python.exe scripts\run_phase5_5_existing_role_semantic_baseline.py
.\.venv\Scripts\python.exe scripts\run_phase6_1_governance_rule_recalibration.py
.\.venv\Scripts\python.exe scripts\run_phase6_2_human_review_queue.py --stage prepare
# 人工填写工作簿后，再执行 Phase 6.3；工作簿路径必须显式提供
.\.venv\Scripts\python.exe scripts\run_phase6_3_human_review_validation.py <已完成人审工作簿.xlsx>
.\.venv\Scripts\python.exe scripts\run_phase7_existing_position_dual_channel.py <已完成人审工作簿.xlsx>
.\.venv\Scripts\python.exe scripts\run_p8_competition_evidence.py
.\.venv\Scripts\python.exe scripts\build_p8_competition_delivery.py
```

其中 Phase 5.5 的 `--execute-llm` 默认关闭。没有明确成本批准时，应使用已有不可变缓存或只做本地验证。

## 3. 关键实现文件

| 文件 | 责任 | 不负责什么 |
|---|---|---|
| `src/pipeline/jd_structured_main.py` | 岗位、技能、场景的结构化抽取底座 | 不决定新岗位 |
| `src/discovery/new_job_discovery.py` | 时间切片、技能图、双通道簇、5D、稳定 ID | 不发布岗位 |
| `src/discovery/phase5_semantic_enrichment.py` | 从支持 JD 提取职责、产出、场景和证据跨度 | 不做最终裁决 |
| `src/discovery/phase5_5_existing_role_semantic.py` | 建立最近已有岗位语义画像并比较 | 不按候选名字特调规则 |
| `src/agent_governance/phase6_1_shadow_governance.py` | 执行五类通用治理规则并输出轨迹 | 不使用候选 ID 或发现排名作为条件 |
| `src/agent_governance/phase6_2_human_review.py` | 构造人审队列与工作簿合同 | 不替代审核人 |
| `src/agent_governance/phase6_3_human_review_validation.py` | 校验工作簿、必填项、允许值和 gate | 不修改审核意见 |
| `src/agent_governance/phase7_existing_position_dual_channel.py` | 结果分流和双通道能力更新包 | 不写正式 registry |
| `src/competition/p8_evidence.py` | 汇集、校验和冻结比赛事实 | 不重新计算核心发现算法 |

## 4. 底层、可选和兼容代码

并非所有仍在仓库中的代码都是“直接运行入口”，但也不能因此删除：

- `src/acquisition/`、`src/preprocessing/`、`src/pipeline/`、`src/analytics/` 是当前主链的底层或下游能力；
- `career-starmap-agent-jd-data-acquisition/services/jd-source-hub/` 是可选离线多来源输入服务；
- `src/pipeline/restored_skill_v33/` 仍被 v2 配置中的可选实体校验能力引用，当前默认关闭，但尚未完全脱离主链；
- `src/discovery/llm_workflow.py` 和 `run_guarded_llm_tasks.py` 是受成本门控的候选治理兼容入口；
- T01—T26 和 A—F 相关脚本属于比赛证据重放链，日常不运行，但仍支撑冻结成果的可追溯性。

详细到文件的角色见[代码、配置与文件角色总表](14_代码配置与文件角色总表.md)。

## 5. 运行前置条件

1. 从项目根目录执行，避免相对路径漂移；
2. 使用 `.venv` 中的 Python；
3. 大规模输入、外部 API 和 LLM 都需要显式开关；
4. 不得把受限评测集作为发现输入；
5. 人审工作簿属于外部人工输入，必须保留哈希和审核元数据；
6. 重跑 P8 前先确认 63 个冻结资产哈希没有变化。

## 6. 最小健康检查

GitHub 安全副本可执行：

```powershell
.\.venv\Scripts\python.exe scripts\run_github_smoke.py
```

本地完整相关回归目前为 182 项通过。测试分层和具体命令见[运行、测试与复现手册](10_运行测试与安全边界.md)。

---

# 数据治理、时间隔离与重复转载处理

## 1. 为什么数据治理是主算法的一部分

同一个招聘需求可能在多个站点、多个日期或多个公司账号下重复出现。如果直接把每行 JD 当成独立市场证据，技能频率、共现边、需求强度和企业扩散都会被放大。项目因此不把去重当作简单清洗，而把“独立统计单元”作为所有下游算法的统计口径。

## 2. 数据治理层次

1. 字段和正文有效性检查；
2. 同年标题与正文精确去重；
3. 文本指纹和长片段复用识别；
4. 近似重复、跨企业复制风险和跨年转载识别；
5. 共享招聘模板单列为 `SHARED_TEMPLATE_REVIEW`，不自动认定为复制；
6. 构建 duplicate cluster 和代表记录；
7. 在统计层按 Independent Analysis Unit 计数；
8. 原始成员记录继续保留在证据层。

## 3. 当前全量数据事实

旧全量编排覆盖 2022—2026：

| 指标 | 数值 |
|---|---:|
| 原始记录 | 309,437 |
| 有效记录 | 309,153 |
| 同年精确去重后 | 277,373 |
| 同年精确重复移除 | 31,780 |
| T15 duplicate clusters | 43,201 |
| T15 识别的非独立支持记录 | 77,636 |
| T15 有效独立支持单元 | 199,737 |
| 2026 有效记录 | 12,528 |
| 2026 精确去重后 | 12,306 |

这些数字来自两个不同运行层：旧全量编排完成了精确去重；T15 后续完成更深入的复制风险审计。T15 结果尚未完整回灌后重跑 2026 下游链，因此不能把旧候选结果称为当前 v3.0 全量结果。

## 4. Experiment A 的目标窗口证据

在 2023 目标窗口：

| 指标 | Raw | Duplicate-aware |
|---|---:|---:|
| 统计单元 | 63,417 | 50,342 |
| 图节点 | 4,396 | 4,316 |
| 图边 | 32,051 | 31,665 |
| 候选 | 230 | 219 |
| Top20 重叠 | \- | 3 |

这说明去重不仅改变行数，也改变图结构和候选优先级。它不能直接证明所有重复都是“抄袭”，也不能把候选变化解释为准确率提升。

## 5. 代码中的 duplicate-aware 规则

`duplicate_unit_key()` 为记录确定独立单元键；`duplicate_aware_records()` 从每个单元选代表记录并保留成员信息；`effective_company_support()` 对跨公司复制簇使用分数贡献：若一个单元包含 `n` 家公司，每家公司贡献 `1/n`，每家公司累计上限为 1。这样既不丢失跨公司信息，也不会把同一内容重复当作完整独立企业支持。

相关风险通过 QualityFlags 暴露：

- `CROSS_COMPANY_COPY_RISK`；
- `HIGH_COPY_INFLATION`；
- `SHARED_TEMPLATE_RISK`；
- `REPOSTS_COLLAPSED_FOR_STATISTICS`；
- `SOURCE_CONCENTRATED`。

## 6. 时间隔离规则

历史回测的任何候选生成、排名、IDF、已有岗位基线和治理判断，只能读取目标年及以前记录。未来年份只能进入 `future_validation_records`，且候选身份必须先冻结。AIDD 2023 重放明确禁止 2024、2025、2026 参与发现。

2026 是部分年度。对部分年度可以观察“已经出现了什么”，但不能据此断言某能力全年下降、消失或被替代。

## 7. “抄袭”表述边界

本项目的正式术语是重复、转载、近似复制风险和模板复用。它描述文本与统计风险，不判断企业主观意图、著作权责任或不正当竞争。对外材料应避免直接给企业贴“抄袭”标签。

## 8. 尚待完成的全量回灌

要形成真正的 2026 v3.0 全量结果，必须依次完成：T15 簇映射 → Independent Unit → 2026 部分年度标记 → 技能图 → 双通道候选 → 5D → 职责抽取 → 最近已有岗位基线 → Agent 反证 → 人审队列。当前 P8 结论不依赖这次未来重跑。

---

# 技能图、候选生成与五维评分算法

## 1. 算法目标

发现层回答的不是“这个岗位是否正式存在”，而是“哪些能力组合值得进入高成本语义治理”。它必须具有较高召回、稳定 ID、严格时间边界和可解释的排序维度。

核心代码位于 `src/discovery/new_job_discovery.py`。

## 2. 技能图构建

### 2.1 节点和文档频率

节点是经过归一化的技能 ID。每个技能的文档频率按独立 JD 单元计算；默认 `min_skill_df=2`，低于阈值的技能不进入图。

### 2.2 边和权重

两个技能在同一独立 JD 中出现时形成共现。默认 `min_edge_cooccurrence=2`。代码同时计算：

- 共现次数 `c_ij`；
- Jaccard：`c_ij / (df_i + df_j - c_ij)`；
- PMI：`log(c_ij * N / (df_i * df_j))`；
- IDF：`log((N+1)/(df+1))+1`。

当前边权重为：

```text
log(1 + cooccurrence)
× sqrt(IDF_i × IDF_j)
× (0.5 + 0.5 × Jaccard)
× (1 + max(PMI, 0))
× generic_skill_penalty
```

若 PMI 不为正且 Jaccard 小于 0.15，则边被丢弃。每个节点默认只保留权重最强的 10 条边，以减少 Python、办公软件等通用技能造成的巨型社区。

## 3. Louvain 通道

项目使用确定性的 Louvain 第一阶段局部移动实现。节点按强度和 ID 排序，逐一移动到能带来最大模块度增益的邻居社区；达到稳定或最大 50 轮后停止。超大社区会用更高 resolution 递归拆分，仍无法拆分时使用确定性容量分区。

默认候选能力簇至少包含 3 个技能，最大 30 个技能，至少得到 2 个支持单元；进入候选层还要满足至少 3 个独立支持和 2 家企业等 Hard Gates。

## 4. Emerging-seed 通道

Louvain 容易把局部新兴技能吸入大社区。Emerging-seed 以目标窗口相对历史窗口显著增长的非通用技能为种子：

- 默认目标支持至少 20；
- 目标/历史频率 lift 至少 2；
- 取图中最强 5 个邻居形成局部簇；
- 与已有 Louvain 簇 Jaccard 达到 0.45 时视为重复；
- 最多补充 8 个候选。

当前冻结结果为 211 个 Louvain 候选和 8 个 Emerging 候选。8 个是能力结构候选，不是 8 个新岗位；只有 2 个进入高价值治理，而且最终分别归入已有岗位更新和方向/变体。

## 5. 稳定 Candidate ID

候选 ID 不依赖当次排序号。`stable_candidate_fingerprint()` 根据年份、簇方法、标准化技能集合和支持证据生成稳定指纹，因此排名变化不会把同一个候选变成另一个对象。AIDD 当前 ID 为 `CAND_2023_D7080B349414`；旧 `CAND_AUTO_*` 只作为 lineage。

## 6. 五维 Discovery Score

### 6.1 Demand

Demand 同时考虑独立支持数和目标窗口渗透率，并使用 `log1p` 压缩头部：

```text
0.5 × clamp(log1p(support) / log1p(20))
+ 0.5 × clamp(log1p(penetration×1000) / log1p(0.10×1000))
```

### 6.2 Emergence

比较目标和历史频率，带平滑项：

```text
target_rate = (target_support + 1) / (target_total + 100)
prior_rate  = (prior_support + 1) / (prior_total + 100)
lift        = target_rate / prior_rate
Emergence   = 0.6 × clamp(log2(max(lift,1))/2)
            + 0.4 × max((target_rate-prior_rate)/target_rate, 0)
```

### 6.3 Cohesion

衡量簇内边密度和连接强度，判断技能是否构成内部一致的能力组合，而不是偶然拼接。

### 6.4 SkillNovelty

将候选技能集合与历史已有岗位技能基线比较，使用加权 Jaccard；`SkillNovelty = 1 - nearest_similarity`。没有历史基线时该维度为空，整体分数也不强行计算，同时打上 `NO_HISTORICAL_BASELINE`。

### 6.5 MarketDiffusion

基于 duplicate-aware 的有效企业支持：

```text
clamp(log1p(effective_company_support) / log1p(10))
```

### 6.6 Overall

五维都有值时取等权平均。该分数是候选审查优先级，不是岗位成立概率，也不是模型置信度。

## 7. QualityFlags 与分数分离

风险不折算进总分，避免被其他高分抵消。当前代码可产生窗口不足、独立支持不足、单一企业、企业集中、跨企业复制、复制膨胀、共享模板、无历史基线、来源集中、证据覆盖不足等标记。AIDD 保留 `SOURCE_CONCENTRATED`，即使人审确认也不能删除。

## 8. 候选 Hard Gates

进入候选层前至少检查窗口规模、技能数、支持数、企业数、历史基线可用性和标题证据。标题只作为证据之一：被已有岗位字典映射的标题更支持“已有岗位获得新能力”，未映射标题在多家企业重复出现才可能支持新岗位边界。

## 9. 旧 6D 与当前 5D

旧模型包含与职责或岗位独立性重叠的维度，容易在职责尚未抽取时重复计分。v3.0 把岗位边界判断后移到语义治理，因此发现层统一为五维，QualityFlags 独立。Experiment C 中旧 6D 与新 5D 的 Top20 重叠为 9、Top50 重叠为 20，Spearman 为 0.348683；AIDD 排名从 35 变为 38，说明口径变化实质影响排序。

---

# 职责证据、已有岗位基线与多智能体治理

## 1. 为什么职责抽取后移

全量 JD 做高精度职责语义抽取成本高，也会把大量低价值簇送入复杂判断。当前策略是“技能负责高召回，职责负责高精度”：P0—P4 用本地结构和统计方法产生候选，Phase 5 只对高价值候选补充职责、业务产出和场景证据。

职责抽取已经实现并运行。它不是旧结构化链中默认关闭的责任字典匹配；当前 Phase 5 使用支持 JD 原文做候选级语义补证。

## 2. Phase 5 输入与抽样

输入是冻结候选及其支持 JD。代码先按稳定候选 ID 从大 JSONL 流式读取必要记录，再综合技能覆盖、企业、标题和 duplicate cluster 多样性选择代表 JD，避免简单选择前若干条。

当前共处理 9 个高价值候选，每个候选保存独立 JSON 证据包；AIDD 另有可读报告和完整证据包。

## 3. 抽取对象

| 对象 | 解释 | 示例形态 |
|---|---|---|
| Responsibility Pattern | 动作、对象、过程和目标形成的职责模式 | 研发药物发现算法、优化分子生成模型 |
| Business Output | 工作直接产出的模型、平台、候选物或决策结果 | 计算平台、预训练模型、候选分子 |
| Scenario | 职责发生的业务或科研环境 | 新药发现、分子生成、分子模拟 |
| Evidence Span | 能回到 JD 原文的连续片段 | 带 JD ID、字符范围、上下文类型 |

抽取结果必须通过 `validate_semantic_extraction_payload()`：证据片段要能在原文中定位，引用 ID 必须存在，职责和产出不能只依靠脱离语境的技能词。

## 4. Phase 5.5 最近已有岗位基线

新岗位判断必须与“最近的已有岗位”比较。AIDD 的最近已有岗位是算法工程师。基线构建不是临时手写一句“算法工程师做什么”，而是：

1. 从历史结构化 JD 恢复算法工程师独立单元；
2. 回填原始 JD 文本；
3. 召回职责动作片段；
4. 使用确定性的复合 k-center 抽样，兼顾语义距离、新公司、新标题和技能组合；
5. 对历史样本与 2023 当期控制样本使用同一语义抽取合同；
6. 聚合职责闭环和业务产出画像；
7. 与 AIDD 画像做覆盖和差异比较。

配置默认选择 40 条历史算法工程师 JD 和 25 条 2023 控制 JD；本地 BGE 模型为 `BAAI/bge-small-zh-v1.5`，聚合语义簇阈值为 0.68。

## 5. 四个治理维度

| 维度 | 要回答的问题 | 值的含义 |
|---|---|---|
| ExistingRoleCoverage | 最近已有岗位能解释候选多少技能、职责和标题证据 | HIGH 更倾向已有岗位解释 |
| DutyClosureDifference | 候选是否形成已有岗位之外的动作—对象—流程—目标闭环 | HIGH 支持独立边界 |
| OutputDifference | 候选是否产生不同类型的业务输出 | HIGH/MEDIUM 支持边界差异 |
| CrossCompanyBoundaryRepeat | 这一边界是否在独立企业中重复出现 | HIGH 排除单企自定义命名 |

AIDD 当前四维为 `MEDIUM / HIGH / MEDIUM / HIGH`。

## 6. Agent 的实际角色

Agent 不是几个模型做多数投票。治理框架将任务拆为不同证据立场：

- Novelty Advocate：寻找候选形成独立岗位边界的支持证据；
- Existing Falsifier：尽力用最近已有岗位、方向或工具升级解释候选；
- Evidence Auditor：检查 claim 是否绑定证据、来源是否独立、是否存在越界和未支持断言；
- 协调和编排层：限制工具权限、缓存调用、保存 trace 和 checkpoint。

每个 claim 必须引用证据 ID；证据类型、范围和独立性都受 schema 约束。模型输出不能直接成为最终决策。

## 7. V2 通用治理规则

Phase 6.1 使用 `config/phase6_governance_rules_v2.json`。规则不读取候选 ID、显示名称或发现排名，因此不会针对 AIDD 特调。

### 7.1 PROPOSE_NEW_POSITION

要求已有岗位覆盖为 MEDIUM、职责差异 HIGH、产出差异 MEDIUM/HIGH、跨企业重复 HIGH，并禁止单一企业支持和未解决的无证据 claim。

### 7.2 UPDATE_EXISTING_POSITION

要求已有岗位覆盖 HIGH、职责差异 MEDIUM、跨企业重复 MEDIUM/HIGH，并存在稳定的职责/能力包。

### 7.3 DIRECTION_OR_VARIANT

要求已有岗位覆盖 HIGH、职责差异 LOW、跨企业重复 MEDIUM/HIGH，说明信号真实但边界仍属于已有岗位方向。

### 7.4 REJECT 与 DEFER

已有岗位覆盖 HIGH、职责和产出差异 LOW、没有稳定能力包时可以 REJECT。任一规则不完整匹配、仲裁冲突未解决或关键维度未知时回退到 DEFER。

规则优先级为 NEW → UPDATE → DIRECTION → REJECT，硬门失败直接 DEFER。

## 8. Human Review Gate

Phase 6.2 把候选证据、系统建议、目标已有岗位和风险写入审核工作簿。审核人需要给出动作、最终决策、目标岗位、说明、置信度、审核人和时间。Phase 6.3 校验允许值、必填项、候选 ID、目标岗位一致性和工作簿哈希，通过后才打开 Phase 7 gate。

当前人工结果为 1 NEW、3 UPDATE、3 DIRECTION、2 DEFER。人工审核确认的是治理资产，不是正式 registry 发布。

## 9. 成本与外部调用

Phase 5.5 支持显式 `--execute-llm`，但 P8 最终交付重建不调用外部 API/LLM。现有语义缓存是不可变、可审计资产；P8 fact sheet 记录的本轮外部调用和成本均为 0。

---

# 已有岗位能力演化与双通道回流

## 1. 为什么必须有已有岗位出口

如果系统只有“新岗位/不是新岗位”两个答案，绝大多数真实的新兴能力会被浪费。一个新工具、新平台或新领域通常先改变已有岗位的能力要求，只有在职责闭环和组织边界足够独立时才演化为新岗位。因此 Phase 7 把没有形成新岗位的有效信号继续用于岗位能力画像更新。

## 2. Channel A：岗位时序监测

`src/analytics/job_ability_evolution.py` 对同一标准岗位跨时间窗口比较技能、职责和场景频率，形成 `TemporalAbilityChange`。它关注：

- 新出现或显著增强；
- 持续核心；
- 减弱或可能退出；
- 部分年度不能可靠判定的变化。

每个变化保留基线频率、当前频率、变化类型、置信度和证据引用。2026 部分年度不允许输出强删除结论。

## 3. Channel B：候选簇回流

人工决定为 `UPDATE_EXISTING_POSITION` 的候选被转为 `StructuralAbilityChange`。它保存目标岗位、候选技能、职责模式、业务产出、场景、治理四维、质量风险和人审来源。

决定为 `DIRECTION_OR_VARIANT` 的候选进入方向/变体归档，不自动产生岗位更新；DEFER 进入观察池；REJECT 进入驳回归档。

## 4. AbilityUpdateBundle

Phase 7 按标准岗位 ID 合并两条通道：

```text
TemporalAbilityChange
       +
StructuralAbilityChange
       ↓
AbilityUpdateBundle
```

更新包包含目标岗位、年份、相关候选、技能、时序指标、结构变化、职责和产出证据、风险项以及系统审核建议。它是供领域专家审核的变更建议，不是自动画像修改。

## 5. 当前 Phase 7 产物

| 产物 | 作用 |
|---|---|
| `new_position_candidate_assets.json` | 人审确认的新岗位候选资产，目前含 AIDD |
| `structural_ability_changes.json` | 3 个 UPDATE 候选形成的结构变化 |
| `direction_variant_archive.json` | 3 个方向/变体候选 |
| `deferred_observation_pool.json` | 2 个待更多证据候选 |
| `rejected_archive.json` | 当前为空 |
| `ability_update_bundles.json` | 算法工程师、运维工程师更新建议 |

## 6. 编译器 / AI 编译案例

编译器案例用于展示“已有岗位能力演化”，不是第二个新岗位案例。2023—2024 基线有 114 条岗位 JD，2025 目标窗口有 81 条，冻结技能图为 20 个节点、44 条边。案例展示 GPU、NPU、MLIR 等能力如何进入或增强现有编译相关岗位画像。

这个案例证明的是链路能形成可审查的时序和结构变化，不证明正式岗位画像已经更新。

## 7. 当前审核状态

算法工程师和运维工程师两个 bundle 的 `review_outcome` 均为 `HUMAN_PENDING`，系统建议均为 `PARTIAL_ACCEPT_RECOMMENDED`。原因是证据包中仍存在覆盖范围、未知维度或时间通道不足等限制，需要领域审核人逐项接受或拒绝。

## 8. 正式回写应如何发生

比赛版明确不实现正式发布器。未来若进入生产治理，至少需要：版本化 registry、审批角色、变更 diff、下游影响评估、回滚能力、审计日志和再评估周期。当前产物只提供这些流程所需的候选输入。

---

# AIDD 主案例完整说明

## 1. 案例定位

AIDD 在本项目中指 AI 辅助药物研发相关的岗位能力结构。它被选作主案例，是因为能够完整展示“标题尚未统一—能力结构先出现—职责与产出形成边界—已有岗位反证—人工确认”的全过程。

当前稳定 ID：`CAND_2023_D7080B349414`。

当前状态：`HUMAN_APPROVED_NEW_POSITION_CANDIDATE`。

发布状态：`NOT_PUBLISHED`。

## 2. 时间设置与无泄漏约束

- 2022：已有岗位历史基线；
- 2023：目标发现窗口；
- 2024—2026：禁止用于候选生成、排序、IDF、最近岗位判断和治理，只能后置验证。

项目没有尝试重建一份“完美的 2022 岗位字典”，而是使用当时可得的标准岗位资产和历史 JD 形成 as-of 基线。这比用未来完善后的字典回填历史更能避免知识泄漏。

## 3. 发现层结果

| 指标 | 结果 |
|---|---:|
| 排名 | 38 |
| Discovery Score | 0.8079 |
| 独立 JD 支持 | 40 |
| 企业支持 | 32 |
| 有效企业支持 | 32.0 |
| 最近已有岗位 | 算法工程师 |
| QualityFlags | `SOURCE_CONCENTRATED` |

5D 只说明它值得优先治理，不能单独证明新岗位成立。

## 4. 核心技能结构

冻结事实源突出三项能力：计算化学、分子生成、计算生物学。它们不是孤立技能词，而是在药物研发相关 JD 中与算法研发、模型优化、分子模拟和研发平台共同出现。

## 5. 职责闭环

Phase 5 抽取的主要职责模式包括：

1. 面向药物研发的 AI 算法研发与优化，目标是提升早期研发效率；
2. 将计算化学、云计算和人工智能用于药物发现与开发；
3. 围绕 CADD 研发任务组织或承担研究工作；
4. 参与大模型、知识图谱等面向医疗/药研的研发项目。

闭环可概括为：药研问题定义 → 计算表示与数据准备 → 模型/算法研发 → 分子生成、优化或模拟 → 候选结果与研发决策支持 → 平台化沉淀。

## 6. 业务产出

冻结证据中的典型产出包括：

- 计算平台；
- 预训练模型；
- 基于口袋的全新分子生成算法；
- 医疗领域 AI 大模型及下游任务结果；
- AI 辅助分子生成、分子优化、分子动力学模拟能力；
- 用于药物研发的候选分子、分析结果和效率提升。

职责与产出的组合，才是 AIDD 超出“算法工程师会若干药研技能”的核心证据。

## 7. 与算法工程师的基线比较

算法工程师能覆盖通用建模、训练、优化、部署和平台研发，因此对 AIDD 具有中等解释力，不能被忽略。但历史及当期控制基线对“药物发现问题—计算化学/生物学—分子生成/模拟—研发产出”的完整闭环覆盖不足。

最终四维判断为：

| 维度 | 结果 | 解释 |
|---|---|---|
| ExistingRoleCoverage | MEDIUM | 通用算法能力可解释一部分，但不能完全覆盖药研边界 |
| DutyClosureDifference | HIGH | 职责围绕药物发现形成不同闭环 |
| OutputDifference | MEDIUM | 模型与平台有共性，但候选分子和药研结果具有差异 |
| CrossCompanyBoundaryRepeat | HIGH | 多个独立企业重复出现类似边界 |

## 8. 为什么最终成为新岗位候选

V2 通用规则要求的组合恰好是 `MEDIUM / HIGH / MEDIUM或HIGH / HIGH`，同时禁止单企支持和无证据断言。AIDD 通过该通用规则，并经过人工审核 `CONFIRM`。规则不读取 AIDD 名称、ID 或排名，因此结论不是案例特调。

## 9. 为什么仍不能称为正式新岗位

本项目的人审权限只到“确认候选资产”。正式岗位名称、编码、组织适用范围、岗位族归属和版本发布需要独立 registry 治理。当前没有执行岗位字典、技能字典或正式图谱写入，因此对外必须表述为“人工确认的新岗位候选”。

## 10. 风险与限制

- `SOURCE_CONCENTRATED` 仍然存在；
- 证据主要来自招聘市场，不能替代组织内部岗位调查；
- 岗位名称 AIDD 是工作标签，正式命名仍待治理；
- 当前结论来自严格历史案例和精选治理样本，不是全行业普查结果；
- 未来年份的持续出现可以增强后验可信度，但不能反向参与 2023 发现。

## 11. 对外标准表述

“在严格使用 2022 年基线和 2023 年目标数据的历史重放中，AIDD 能力簇排名第 38，获得 40 个独立 JD 和 32 家企业支持。职责与产出证据显示其在药物研发算法、分子生成与优化、分子模拟和研发平台之间形成相对独立的业务闭环；在与算法工程师基线比较并经过人工二审后，被确认为新岗位候选资产，但尚未写入正式岗位字典。”

---

# 实验 A—F、验证体系与关键数字

## 1. 实验不是展示性附录

Experiment A—F 分别验证主链中的关键设计选择。所有正式数字来自 `outputs/p8_competition_evidence_v1/`，再汇总到 `competition_fact_sheet.json`；PPT 和项目书不应从历史报告手抄数字。

## 2. 实验总表

| 实验 | 比较对象 | 核心结果 | 可以说明 | 不能说明 |
|---|---|---|---|---|
| A Duplicate | Raw vs Independent Unit | 63,417→50,342；候选230→219；Top20 overlap=3 | 重复治理会实质改变图和排序 | 不能直接称准确率提升 |
| B Novelty | 旧混合新颖性 vs SkillNovelty | Top20 overlap=3；治理变化不可计算 | 技能新颖性应与职责边界分离 | 不能把 Agent 效果归因于一个维度 |
| C 6D vs 5D | Legacy 6D vs Unified 5D | Top20=9、Top50=20、Spearman=0.348683；AIDD 35→38 | 统一口径显著改变优先级 | 不能说新分数必然更准确 |
| D 双通道 | Louvain only vs Louvain+Emerging | 211+8；2 个 Emerging 进入高价值治理 | Emerging 有增量召回 | 8 个候选不是 8 个新岗位 |
| E AIDD replay | 2022 baseline / 2023 target | rank38、score0.8079、支持40/32 | 当时可发现且无未来泄漏 | 不等于正式发布 |
| F Agent value | SkillNovelty-only vs 治理+人审 | n=9，new-like 9→NEW 1，减少8 | 样本内过度新增调用被收敛 | 88.89% 不是准确率、P/R 或总体误报率 |

## 3. Experiment A 详细数字

| 指标 | Raw | 去重后 | 变化 |
|---|---:|---:|---:|
| 统计单元 | 63,417 | 50,342 | -13,075 |
| 图节点 | 4,396 | 4,316 | -80 |
| 图边 | 32,051 | 31,665 | -386 |
| 候选 | 230 | 219 | -11 |

Top20 仅重叠 3 项，说明重复治理会重新排列审查资源，而不只是压缩文件大小。

## 4. Experiment B 的“不可计算”

实验 B 能比较排序口径，但当前没有对两种 novelty 方案分别完成同一套独立人工治理金标，因此 `governance_change_status=NOT_COMPUTABLE`。这是严格披露，不应补写成一个不存在的提升百分比。

## 5. Experiment F 的正确解释

9 个高价值候选若只按技能新颖性会全部产生 new-like 调用；引入职责闭环、已有岗位基线、规则和人审后，分布为：

- NEW：1；
- UPDATE：3；
- DIRECTION：3；
- DEFER：2；
- REJECT：0。

因此样本内“过度新增调用”减少 8/9=88.89%。分母是 9 个精选样本，不是总体候选或真实岗位总体；该指标不等于模型准确率。

## 6. 测试与追溯

| 验证层 | 当前结果 |
|---|---:|
| v3.0 Section 46 要求追溯 | 21/21 |
| P8 输入冻结回归 | 165/165 |
| P8 交付测试 | 12 |
| 知识库与仓库治理测试 | 7 |
| 当前相关合并回归 | 184/184 |
| 受保护资产 | 63 |
| 冻结资产哈希变化 | 0 |
| GitHub smoke | PASS |

184 是本轮选择的主链、知识库和仓库治理相关回归集合，不应表述为仓库所有历史测试总数。

## 7. 证据文件映射

| 内容 | 文件 |
|---|---|
| A—F 原始冻结结果 | `outputs/p8_competition_evidence_v1/experiment_*.json` |
| 实验矩阵 | `experiment_matrix.csv` |
| 统一摘要 | `experiment_summary.json` |
| 测试追溯 | `v3_test_traceability_matrix.csv` |
| P8 冻结清单 | `p8_manifest.json` |
| 面向比赛事实 | `competition_fact_sheet.json` |
| 图表数据 | `p8_chart_data.json` |

## 8. 数字引用规则

优先顺序为 fact sheet → P8 evidence → 当前文档。任何历史候选数、旧 ID、旧 6D 结果或旧测试数，除非明确标注“历史对照”，都不得用于当前结论。

---

# 数据资产、字典、输出产物与复现等级

## 1. 当前资产全景

本地项目不仅包含代码，还包含约 1.05GB 原始数据、约 29.54MB 字典、样本、数 GB 阶段输出、人工审核工作簿派生结果、缓存、图表和 GitHub 安全副本。不同资产的可公开性和复现作用不同，不能笼统称为“数据”。

## 2. `data/` 输入资产

| 区域 | 当前规模 | 角色 | 公开边界 |
|---|---:|---|---|
| `data/raw/` | 7 文件，约 1,050.75MB | 本地合法获取的原始/整理后 JD 输入 | 不进入 GitHub export |
| `data/dictionaries/` | 99 文件，约 29.54MB | 岗位、技能、职责、场景字典及版本血缘 | 当前 v2 需保留；敏感评测来源不公开 |
| `data/samples/` | 10 文件，约 0.93MB | 2022—2026 小样本与结构化示例 | 用于开发理解，不代表比赛全量 |
| `data/evaluation/` | 10 文件，约 2.10MB | 受限评测和说明 | 只登记元数据；禁止作为发现输入和公开资产 |

## 3. 当前岗位与能力字典

当前结构化主链配置是 `config/main_pipeline_candidate_v2.json`：

- 岗位字典：`data/dictionaries/versions/main_pipeline_candidate_v2/position/position_dictionary_v1_6_boundary_gold_aligned.json`；
- 技能字典目录：`.../main_pipeline_candidate_v2/skill/`，核心人工审核版约 5,897 项；
- 职责字典：`.../responsibility/responsibility_dict.v5_3.reviewed.json`，旧式职责匹配默认关闭；
- 场景字典：`.../scenario/scenario_dict.v5_4.reviewed.json`。

注意：Phase 5 的候选职责补证已经启用，但它与结构化主链中默认关闭的“旧职责字典匹配”不是同一机制。

## 4. `outputs/` 当前阶段产物

| 目录 | 地位 | 主要内容 |
|---|---|---|
| `discovery_phase0_to4_v3/` | 当前发现主链 | 结构化 JD、P4 输入、AIDD replay、候选、图、基线、验证 |
| `phase5_candidate_semantic_enrichment_v1/` | 当前 | 9 候选语义包、AIDD 报告、缓存与验证 |
| `phase5_5_existing_role_semantic_baseline_v1/` | 当前 | AIDD/算法工程师画像、抽样、四维比较、嵌入缓存 |
| `phase6_candidate_agent_governance_v1/` | 当前证据前置 | V1 Agent 运行、工具 trace、9 候选治理矩阵 |
| `phase6_1_governance_rule_recalibration_v2/` | 当前 | V2 shadow 结果、V1/V2 比较、规则变更 |
| `phase6_2_human_review_queue_v1/` | 当前 | 审核说明、CSV、XLSX、证据索引、manifest |
| `phase6_3_human_review_validation_v1/` | 当前 | 人审校验和 Phase 7 gate |
| `phase6_3_reviewed_governance_v1/` | 当前 | 经过校验的治理资产 |
| `phase7_existing_position_dual_channel_v1/` | 当前 | 五类分流和 AbilityUpdateBundle |
| `p8_competition_evidence_v1/` | 冻结事实 | A—F、案例数据、图表数据、63 项哈希 |
| `p8_competition_delivery_v1/` | 当前交付 | 最终 manifest 和 validation |

`agent_governance_v1_3_acceptance/`、`competition_jd_acceptance_v1/`、`competition_showcase_v1/` 和 `p8_competition_experiment_work_v1/` 仍被 P8 证据链引用，因此不是可随意归档的垃圾目录。

## 5. 历史输出

- `outputs/discovery_phase0_to4/`、`discovery_phase0_to4_v2/` 是前序探索运行；
- `outputs/dictionary_build_candidate_v1/` 是字典构建血缘；
- `outputs/historical_pre_p8/full_run_zero_llm_20220807/` 是旧 2022—2026 全量运行，未回灌 T15 和当前职责治理；
- `outputs/current/` 只保留兼容性目录结构，不应再承载旧全量结论。

历史资产保留的标准是仍能解释当前字典、指标、实验或迁移过程；完全脱离当前提交且无追溯价值的资产才进入 `archive/`。

## 6. 资产文件的典型角色

- `.jsonl`：大规模逐行记录，适合流式读取；
- `.json`：候选、配置、manifest、验证报告和图；
- `.csv`：人工阅读、比较或表格汇总；
- `.xlsx`：人工审核交互；
- `.npy`：本地语义嵌入缓存；
- `.md`：可读报告和边界说明；
- `.svg/.png`：比赛图表。

完整目录级清单见[数据与成果资产逐项清单](15_数据与成果资产逐项清单.md)。

## 7. 四级复现

| 等级 | 具备内容 | 能做什么 |
|---|---|---|
| L1 展示 | 文档和图表 | 理解项目、写作、答辩 |
| L2 安全代码 | fact sheet、核心代码、合成样本、测试 | GitHub smoke、检查结构和事实合同 |
| L3 本地重放 | 合法 JD、字典、阶段依赖、缓存 | 重跑 P0—P7 |
| L4 全量重建 | 全部原始数据、模型、环境和外部服务条件 | 重建大规模结构化与全量链 |

GitHub 分支属于 L2。它故意不包含原始 JD、受限评测内容、模型权重、大缓存和本机绝对路径。

## 8. 统一事实与冻结规则

`competition_fact_sheet.json` 是对外数字统一源；`outputs/p8_competition_evidence_v1/p8_manifest.json` 保存 63 个受保护资产哈希。P8 重建必须先后比较哈希，任何变化都应使交付状态降为 PARTIAL，而不是静默覆盖。

---

# 运行、测试、复现与安全手册

## 1. 推荐环境

- Windows PowerShell；
- 工作目录：克隆或解压后的项目根目录（文档命令均从该目录执行）；
- Python：`.venv\Scripts\python.exe`；
- Node 只用于生成 Phase 6.2 工作簿等少量工具；
- 依赖按任务选择 `requirements-extraction.txt`、`requirements-agent-governance.txt`、`requirements-competition.txt` 和 `requirements-test.txt`。

仓库文档和代码均使用相对路径，不依赖某台电脑上的固定盘符。

## 2. 最小只读检查

```powershell
.\.venv\Scripts\python.exe scripts\run_github_smoke.py
```

该检查验证 fact sheet、核心导入和公开副本结构，不需要原始 JD 或外部 API。

## 3. 主链相关回归

当前验证集合覆盖发现、Phase 5、Phase 5.5、Phase 6.0—6.3、Phase 7、P8、知识库和仓库治理，共 184 项通过。精确文件列表在 P8 manifest 和当前测试命令中维护。

测试体系包括：

- 算法单元测试：图、评分、去重、语义抽取、规则；
- 合同测试：schema、工作簿、manifest、稳定 ID；
- 流程测试：P0—P8 阶段输入输出；
- 安全测试：禁止原始/受限数据进入 export，禁止绝对路径和秘密；
- 冻结测试：63 项哈希不变；
- 文档治理测试：当前入口和资产路径存在。

## 4. P8 重建

```powershell
.\.venv\Scripts\python.exe scripts\build_p8_competition_delivery.py
```

它会：读取冻结事实、生成 14 组 SVG/PNG 图、更新案例与 handoff、审计文档、生成 GitHub 副本、扫描秘密/受限路径/大文件/绝对路径，并再次检查冻结哈希。它不调用外部 LLM。

## 5. 人工审核工作簿

Phase 6.2 的工作簿不是普通结果表。它承担人机分界，必须保留：候选稳定 ID、系统建议、人工动作、最终决策、目标已有岗位、说明、置信度、审核人和审核时间。Phase 6.3 校验通过前不得运行 Phase 7。

当前使用过的已完成工作簿保存在用户指定的本地位置，其哈希进入验证产物；公开 GitHub 不上传原始人工工作簿。

## 6. 外部 API 和成本控制

- API/LLM 默认关闭；
- 必须使用显式执行参数；
- 任务先估算输入、输出 token 和人民币预算；
- 缓存按规范化任务哈希写入，不静默覆盖；
- P8 生成与测试不得产生外部调用；
- 任何密钥只来自本地环境，不写进配置和日志。

## 7. 数据安全

- 原始 JD 不进入 GitHub；
- 受限评测内容不得被主链读取、总结或上传；
- 只允许记录其路径、文件数、大小、哈希和使用边界；
- 人工金标不得用于候选生成；
- `.env`、Cookie、浏览器状态、模型权重和大缓存不进入公开副本；
- 图表和案例只能读取冻结摘要，不暴露原始企业文本。

## 8. 业务安全

- 发现分数不触发正式写入；
- Agent 建议不替代人审；
- 人审确认仍不等于正式岗位发布；
- `SOURCE_CONCENTRATED` 等风险不得从展示材料中删除；
- 2026 部分年度不做强衰退结论；
- “复制风险”不得写成对企业行为的法律定性。

## 9. 重跑后的验收顺序

1. 验证输入路径和年份；
2. 检查 duplicate-aware 是否启用；
3. 对比稳定 Candidate ID；
4. 验证阶段 manifest 和成本审计；
5. 跑对应阶段测试；
6. 检查 formal writes 仍为 0；
7. 需要更新 P8 时再执行冻结和交付生成；
8. 检查 GitHub smoke 和安全审计。

## 10. 常见误区

- 直接运行旧 full batch 并把结果当 v3.0；
- 用 `outputs/current` 名字判断结果是否当前；
- 修改冻结 JSON 后重新生成图表；
- 把缓存删除后无预算重跑 LLM；
- 把所有英文 Python 文件名改中文导致导入失效；
- 因脚本不是日常入口就删除它，而忽略 P8 证据重放依赖。

---

# 团队交接、协作职责与比赛材料索引

## 1. 新成员接手顺序

第一天不要从历史 Todo、T 编号报告或任意输出目录开始。推荐顺序：

1. 当前文档 README 与项目总览；
2. 系统架构、数据资产、算法和 AIDD；
3. 代码配置角色总表；
4. 运行测试手册；
5. 执行 GitHub smoke；
6. 根据角色只进入自己负责的代码或材料区。

## 2. 团队角色建议

| 角色 | 主要关注 | 不应直接修改 |
|---|---|---|
| 数据负责人 | 来源合同、字段、duplicate cluster、年份覆盖 | P8 冻结证据和人审结论 |
| 算法负责人 | 技能图、双通道、5D、时序变化 | 原始数据来源声明 |
| 语义治理负责人 | 职责/产出、基线、Agent claims、规则 | 人审结果 |
| 人工审核负责人 | 审核工作簿、决策说明、置信度 | 系统证据和候选 ID |
| 工程负责人 | 运行、测试、manifest、缓存、安全导出 | 业务口径边界 |
| 文档/PPT 负责人 | fact sheet、图表、标准表述 | 从旧报告自行改数字 |

## 3. 交接时必须确认的状态

- 当前状态 `P8_COMPETITION_DELIVERY_READY`；
- AIDD 是人审确认的新岗位候选、不是正式岗位；
- 两个 AbilityUpdateBundle 仍 `HUMAN_PENDING`；
- 63 个受保护资产哈希变化 0；
- 正式岗位、技能、图谱写入均为 0；
- 2026 全量 v3.0 尚未完成；
- GitHub 是 L2 安全副本，不含原始数据。

## 4. 文档与写作材料

| 需求 | 首选材料 |
|---|---|
| 从零理解项目 | `docs/project_docs/current/` 全套 |
| 撰写大型项目书 | `deliverables/Career_Starmap_项目总材料_供挑战杯总文档整合.md` |
| 查正式数字 | `competition_fact_sheet.json` |
| 查设计依据 | v3.0 最终执行方案 |
| 查阶段证据 | `outputs/p8_competition_evidence_v1/` |
| 查代码/配置角色 | 当前文档 14 |
| 查资产 | 当前文档 15 和资产 inventory |

## 5. PPT 材料

`handoff/ppt/` 包含：

- `ppt_storyline.md`：建议页序与叙事；
- `figure_index.md`：图表、证明对象、风险和页码建议；
- `key_numbers.md`：统一关键数字；
- `slide_material_map.md`：每页对应的文档和素材；
- `claim_boundary.md`：可说与不可说。

`competition_assets/figures/` 中 14 组图同时提供 SVG 与 PNG。SVG 适合排版，PNG 适合快速预览；不要截取旧输出图代替冻结图。

## 6. 视频材料

`handoff/video/` 包含 3—5 分钟版与 60—90 秒版脚本、镜头表、操作步骤、配音参考和无网络备用方案。演示使用静态冻结资产，不在答辩现场重跑全量数据。

## 7. 答辩材料

`handoff/defense/` 包含技术问答、风险追问、十分钟陈述参考和 claim boundary。答辩人至少需要能解释：

1. 为什么从能力结构而不是标题发现；
2. duplicate-aware 如何改变统计；
3. Louvain 和 Emerging 各解决什么；
4. 5D 为什么不直接创建岗位；
5. AIDD 为什么不只是算法工程师方向；
6. 88.89% 为什么不是准确率；
7. 为什么人审后仍未发布；
8. 未成新岗位的信号如何回流已有岗位。

## 8. 修改规则

- 改算法：同时更新代码、配置、测试、当前文档和实验边界；
- 改数字：先重跑证据层，再生成 fact sheet 和 P8；
- 改人审：保留原工作簿和哈希，重新走 Phase 6.3—P8；
- 改 PPT 文案：只能使用 fact sheet 和 claim boundary；
- 归档文件：必须证明不再被代码、配置、测试、manifest、冻结成果或写作材料引用。

## 9. 当前团队剩余工作

比赛技术链已经停止扩 Phase。剩余工作主要是整件作品的写作整合、PPT 视觉排版、产品界面接入、视频录制和答辩训练。若要启动 2026 全量重跑，应作为独立数据运行任务管理，不应静默覆盖 P8 冻结案例。

---

# 术语、状态码与口径表

## 1. 数据与图

| 术语 | 定义 |
|---|---|
| JD | 招聘岗位描述及其来源、时间、公司、标题等元数据。 |
| Raw Evidence View | 保留每条原始记录的证据视图。 |
| Duplicate Cluster | 被判定为相同、近似重复或转载关系的一组记录。 |
| Independent Analysis Unit | 去重治理后用于统计的独立单元。 |
| Shared Template | 多条 JD 共用招聘模板，需复核，不能自动认定为复制。 |
| As-of Records | 目标年份以前、在当时可用的历史记录。 |
| Target Records | 用于当期发现和排名的目标年份记录。 |
| Future Validation | 候选冻结后用于持续性验证的未来记录。 |
| Skill Graph | 技能为节点、独立 JD 中共现为边的图。 |
| IDF | 降低通用高频技能影响的逆文档频率权重。 |
| Jaccard | 两技能支持记录集合的交并比。 |
| PMI | 衡量技能共同出现是否高于独立假设的指标。 |

## 2. 发现算法

| 术语 | 定义 |
|---|---|
| Louvain | 通过模块度局部优化发现全局技能社区。 |
| Emerging-seed | 以相对历史显著增长技能为种子的局部候选发现通道。 |
| Candidate Ability Cluster | 尚未经过岗位边界治理的候选能力簇。 |
| Stable Candidate ID | 由年份、通道、技能和证据指纹形成的稳定标识。 |
| Demand | 独立需求规模与窗口渗透率。 |
| Emergence | 目标窗口相对历史窗口的增长与新增份额。 |
| Cohesion | 候选簇内部连接的密度和强度。 |
| SkillNovelty | 候选技能与最近历史岗位技能基线的差异。 |
| MarketDiffusion | duplicate-aware 的有效企业扩散程度。 |
| Discovery Score | 五维等权形成的审查优先级，不是岗位成立概率。 |
| QualityFlags | 独立于分数披露的数据和证据风险。 |

## 3. 语义与治理

| 术语 | 定义 |
|---|---|
| Semantic Evidence Bundle | 候选的职责、产出、场景和原文证据集合。 |
| Responsibility Pattern | 动作、对象、过程、目标构成的职责模式。 |
| Business Output | 工作直接交付的模型、平台、候选物、分析或决策结果。 |
| ExistingRoleCoverage | 最近已有岗位对候选能力和职责的解释程度。 |
| DutyClosureDifference | 候选职责闭环与已有岗位的差异。 |
| OutputDifference | 候选业务产出与已有岗位的差异。 |
| CrossCompanyBoundaryRepeat | 岗位边界在独立企业间重复的程度。 |
| Novelty Advocate | 主动寻找独立新岗位支持证据的角色。 |
| Existing Falsifier | 主动寻找已有岗位解释的反证角色。 |
| Evidence Auditor | 校验 claim、证据、来源独立性和边界的角色。 |
| Human Review Gate | 系统建议进入资产分流前的不可绕过人工门。 |

## 4. 决策状态

| 状态 | 含义 |
|---|---|
| PROPOSE_NEW_POSITION | 建议形成新岗位候选资产。 |
| UPDATE_EXISTING_POSITION | 建议更新已有岗位能力画像。 |
| DIRECTION_OR_VARIANT | 真实信号，但更适合作为已有岗位方向或变体。 |
| DEFER | 证据不足或冲突未解决，进入观察池。 |
| REJECT | 没有形成需保留的独立变化。 |
| HUMAN_APPROVED_NEW_POSITION_CANDIDATE | 人工已确认候选资产，但未正式发布。 |
| NOT_PUBLISHED | 没有写入正式岗位 registry。 |
| HUMAN_PENDING | 仍需领域人工审核。 |

## 5. 已有岗位演化

| 术语 | 定义 |
|---|---|
| TemporalAbilityChange | 同一岗位能力随时间的频率或状态变化。 |
| StructuralAbilityChange | 从候选簇回流的岗位能力结构变化。 |
| AbilityUpdateBundle | 合并时序与结构证据的岗位更新建议包。 |
| Direction Archive | 方向/变体候选的可追溯归档。 |
| Deferred Observation Pool | 等待更多证据的候选池。 |

## 6. 工程与资产

| 术语 | 定义 |
|---|---|
| Manifest | 记录输入、输出、版本、哈希、状态和边界的机器可读清单。 |
| Frozen Asset | 已进入比赛事实链、受哈希保护的资产。 |
| Fact Sheet | 对外引用数字的统一事实源。 |
| GitHub Export | 排除原始/受限数据和大缓存的 L2 安全副本。 |
| Smoke Test | 不依赖全量数据的最小健康检查。 |
| Shadow Policy | 计算并比较治理结果但不正式写入的策略。 |
| Formal Write | 对岗位字典、技能字典、正式图谱或 registry 的实际修改。当前均为 0。 |

## 7. 容易混淆的词

- “候选”不等于“岗位”；
- “人工确认候选”不等于“正式发布”；
- “支持数”默认指独立单元，不等于原始 JD 行数；
- “企业支持”需区分原始企业数和有效企业支持；
- “新颖”不等于“独立岗位边界”；
- “88.89%”是 n=9 样本的过度新增调用减少率，不是准确率；
- “复制风险”是统计和文本关系，不是法律定性。

---

# 2026 全量运行现状、缺口与重跑方案

## 1. 结论先行

项目拥有 2022—2026 全量基础运行资产，也完成了更深入的 T15 重复转载审计，但尚未把 T15 duplicate cluster map 回灌后按 v3.0 的完整职责治理链重新运行 2026。因此现在不能声称已经得到“2026 全量 v3.0 新岗位结果”。

## 2. 已完成的旧全量基础运行

旧编排读取 309,437 条原始记录，保留 309,153 条有效记录；同年精确去重后为 277,373 条。2026 有效记录 12,528 条，精确去重后 12,306 条。结构化结果、检查点和运行 manifest 仍有复现价值。

该运行原位于容易造成误解的 `outputs/current/full_run_zero_llm_20220807/`，现移动到 `outputs/historical_pre_p8/full_run_zero_llm_20220807/`，明确标记为历史资产。

## 3. T15 已完成什么

T15 在精确去重之外完成近似重复、跨企业复制风险、跨年转载和共享模板审计，形成 43,201 个 duplicate clusters，并识别 77,636 条不应重复计作完整独立支持的记录；最终有效独立支持单元为 199,737。

T15 的价值是给下游提供 cluster map，不是单独产出新岗位结论。

## 4. 为什么旧全量结果不是 v3.0

旧运行存在以下差距：

- 没有按 T15 cluster map 重新计算所有图与支持度；
- 结构化配置中的旧职责字典匹配为 `responsibility_enabled=false`；
- 没有执行当前 Phase 5 候选级职责/产出/场景补证；
- 没有为每个高价值候选建立最近已有岗位语义基线；
- 没有执行 V2 治理规则、人工二审和 Phase 7 统一分流；
- 2026 是部分年度，旧结果没有完整落实当前披露规则。

旧 manifest 中的 196 个候选是历史运行口径，不能与当前 P8 的 219 个去重候选或 9 个人审样本混用。

## 5. v3.0 全量重跑的输入要求

1. 冻结原始数据版本和年度覆盖；
2. 将 T15 cluster ID、代表记录和成员公司回填到结构化 JD；
3. 验证岗位、技能、场景字典仍指向 `main_pipeline_candidate_v2`；
4. 明确 2026 数据截止日和 `PARTIAL_YEAR`；
5. 记录模型、依赖、配置和字典哈希；
6. 为职责补证设定候选阈值和预算，而非对全部 JD 调 LLM。

## 6. 推荐重跑链

```text
全量原始 JD
→ v2 结构化抽取
→ T15 duplicate cluster 回灌
→ Independent Analysis Unit
→ 2022—2026 年度视图
→ 技能图和 Louvain/Emerging
→ 5D 与 QualityFlags
→ 高价值候选筛选
→ 职责/产出/场景证据
→ 每候选最近已有岗位基线
→ V2 通用治理规则
→ 人工审核队列
→ Phase 7 结果分流
```

## 7. 2026 可以和不可以说什么

可以说：截至数据截止日出现了哪些技能、职责和候选；某项能力在现有样本中获得多少独立支持；哪些风险需要继续观察。

不可以说：某技能全年下降或消失；全年市场占比已经确定；某候选已成为正式岗位；部分年度结果与完整年度可直接比较。

## 8. 与 P8 冻结结论的关系

P8 主案例使用 2022—2023 严格历史回放，结论已经冻结。未来 2026 全量重跑应生成新的输出版本和 manifest，不应覆盖 `outputs/p8_competition_evidence_v1/`。若新结果与旧案例不同，应作为外部有效性扩展讨论，而不是修改历史发现事实。

## 9. 验收标准

- duplicate cluster 覆盖率和未映射率有报告；
- Raw 与 Independent 两套统计可对照；
- 2026 全部结果带部分年度标记；
- Candidate ID 稳定；
- 每个高价值候选都有最近岗位基线；
- 五类治理结果和证据 trace 完整；
- 正式写入仍为 0；
- 全量运行与 P8 冻结结果使用不同版本目录。

---

# 代码、配置与文件角色总表

## 1. 如何使用本表

本表不是逐行 API 文档，而是维护者判断“文件为什么存在、能否移动、何时运行”的依据。角色分为：

- 主链入口：当前阶段直接执行；
- 核心实现：被主链入口导入；
- 基础依赖：提供结构化、趋势、公共能力；
- 可选能力：需要显式开关或外部条件；
- 证据重放：支撑比赛实验和冻结结果；
- 兼容层：默认关闭但仍被当前配置或测试引用；
- 历史资产：不参与当前运行，只供追溯。

只有“历史资产且无当前引用”才适合移入 archive。

## 2. 根目录文件

| 文件 | 角色 |
|---|---|
| `README.md` | 仓库首页与最短导航 |
| `QUICKSTART.md` | 最短运行与检查 |
| `HANDOFF.md` | 团队状态交接 |
| v3.0 最终执行方案 | 完整设计规范和 Phase 定义 |
| `competition_fact_sheet.json` | 对外数字唯一事实源，由 P8 生成 |
| `current_main_chain_manifest.json` | 机器可读当前边界、入口和资产清单 |
| `documentation_audit.csv` | 所有 Markdown 当前性审计 |
| `github_export_audit.md` | 公开副本安全审计摘要 |
| `requirements-*.txt` | 按能力分组的依赖 |
| `pyrightconfig.json` | Python 静态检查配置 |

## 3. `src/discovery/`

| 文件 | 角色 |
|---|---|
| `new_job_discovery.py` | P0—P4 核心：去重、时间视图、图、Louvain、Emerging、5D、稳定 ID、证据表 |
| `phase5_semantic_enrichment.py` | 候选级职责、业务产出、场景和原文证据包 |
| `phase5_5_existing_role_semantic.py` | 已有岗位抽样、语义画像、四维比较和本地嵌入缓存 |
| `job_governance_main.py` | 旧发现治理编排，仍是 v2 工作流中的正式 review-gated 入口 |
| `run_guarded_llm_tasks.py` | 受预算与权限控制的 LLM 任务执行 |
| `merge_dual_model_decisions.py` | 合并双模型治理结果 |
| `validate_role_definitions.py` | 验证岗位定义合同 |
| `apply_definition_collision_guardrail.py` | 防止候选定义与已有岗位冲突 |
| `consolidate_role_definitions.py` | 归并岗位定义 |
| `finalize_internal_role_reviews.py` | 内部岗位审核收口 |
| `llm_workflow.py` | 提示词和兼容组件，不是默认主入口 |

## 4. `src/agent_governance/`

目录包含两层：比赛 Phase 6—7 的直接实现，以及可复用 Agent 治理框架。

| 子区域/文件 | 角色 |
|---|---|
| `phase6_frozen_governance.py` | 冻结候选治理合同 |
| `phase6_1_shadow_governance.py` | V2 通用规则与可审计条件轨迹 |
| `phase6_2_human_review.py` | 人审队列和工作簿数据合同 |
| `phase6_3_human_review_validation.py` | 人审结果校验和 Phase 7 gate |
| `phase7_existing_position_dual_channel.py` | 五类分流与 AbilityUpdateBundle |
| `schemas.py`、`ability_schemas.py` | 候选、claim、证据、能力更新 schema |
| `evidence/` | 证据包、范围、独立性和 claim-evidence 校验 |
| `tools/` | 候选、岗位、来源、证据、审核案例工具与缓存 |
| `agents/` | Agent 执行器和工具网关策略 |
| `graph/` | 固定、边界、能力工作流图 |
| `review/` | 审核存储、模拟和流程 |
| `orchestration/` | 运行准备、工件和编排 schema |
| `evolution/` | Agent 版本挑战、可靠性、回放和晋升研究 |
| `experiments/` | Agent 实验 runner 与 schema |
| `acceptance.py`、`preflight.py` | 验收与运行前检查 |
| `cli.py`、`v13_cli.py`、`__main__.py` | 通用治理命令行接口；不是比赛阶段顺序的首选入口 |
| `shadow.py`、`ability_shadow.py`、`ablation_shadow.py`、`c2_shadow.py` | shadow/消融/能力实验实现，仍被测试和证据链引用 |

## 5. 基础与下游代码

| 区域 | 文件 | 角色 |
|---|---|---|
| acquisition | `career_source_adapter.py` | 将可选 jd-source-hub 离线输出适配到主链输入合同 |
| pipeline | `jd_structured_main.py` | 结构化抽取总入口 |
| pipeline | `local_batch_semantic.py` | 本地 BGE 候选召回与置信门 |
| pipeline | `run_end_to_end.py` | 旧工程端到端 profile 编排，当前仍被配置/测试引用 |
| preprocessing | 全目录 | 跨年准备、开放技能召回、路由和混合输出 |
| analytics | `skill_trend_metrics.py` | 技能趋势 |
| analytics | `job_heat_metrics.py` | 岗位热度 |
| analytics | `job_ability_evolution.py` | 岗位能力时序变化，Phase 7 Channel A |
| common | `data_isolation.py` | 数据隔离与受限输入保护 |
| common | `deepseek_client.py` | 显式授权时的 DeepSeek 客户端 |
| common | `dictionary_paths.py` | 字典路径解析 |
| competition | `p8_evidence.py` | 实验、案例、图表数据和冻结清单汇总 |

## 6. 兼容能力

`src/pipeline/restored_skill_v33/` 与 `run_restored_skill_v33.py` 提供 requirement-section gate、academic-background gate 和实体复核等恢复能力。`main_pipeline_candidate_v2.json` 中相关开关当前为 false，但配置和回归仍引用其概念，因此本地保留，GitHub 比赛副本可不包含。

## 7. `scripts/` 分类

### 7.1 阶段主入口

`run_discovery_phase0_to4.py`、Phase 5/5.5、Phase 6.1/6.2/6.3、Phase 7、`run_p8_competition_evidence.py`、`build_p8_competition_delivery.py`、`run_github_smoke.py`。

### 7.2 当前证据与实验重放

`audit_jd_near_duplicates.py`、`audit_temporal_emergence.py`、`audit_title_inflation.py`、`audit_topk_token_families.py`，以及 `run_aidd_*`、`build_aidd_*`、`build_competition_*`、`run_candidate_generation_upgrade.py`、`run_historical_title_emergence_replay.py` 等。这些脚本不一定每天运行，但支撑 T01—T26、Experiment A—F、案例和图表事实。

### 7.3 辅助入口

- `run_phase6_candidate_agent_governance.py`：Phase 6 V1 基线；
- `build_phase6_2_human_review_workbook.mjs`：生成 Excel 审核工作簿；
- `run_full_batch_zero_llm.py`：旧全量基础运行入口，用于历史重跑理解，不代表当前 v3.0 结果；
- `collect_aidd_real_multisource.py`：需要明确来源权限的多源案例收集。

## 8. 配置分类

| 配置组 | 作用 |
|---|---|
| `main_pipeline_candidate_v2.json` | 当前结构化主配置和字典路径 |
| `phase5_5_semantic_baseline_v1.json` | 基线抽样、嵌入、聚类和预算 |
| `phase6_governance_rules_v2.json` | 当前通用治理规则 |
| `agent_governance_v1.json` | Agent 框架运行配置 |
| `project_scope_20260803.json` | 项目数据和范围边界 |
| `career_source_integration_v1.json` | 可选输入服务合同 |
| `competition_*.json` | T 阶段、A—F、案例、图表和验收配置；仍属证据链 |
| `llm.deepseek*.json` | 外部 LLM 连接参数模板，不含密钥 |
| `dictionary_build_candidate_v1.json` | 当前 v2 字典的构建血缘 |
| `main_pipeline_candidate_v1.json` 等早期配置 | 历史兼容/回归；移动前需确认测试和字典血缘 |

## 9. 测试文件

`tests/` 中 63 个 `test_*.py` 覆盖结构化、字典、技能路由、发现、治理、Agent、比赛 T 阶段、P8 和仓库治理。文件名虽为英文，但属于测试导入和 CI 接口；阅读入口由 `tests/README.md` 和本表提供。

## 10. 移动或归档判定

移动前必须用文本引用、导入关系、配置路径、测试、manifest、冻结哈希和写作材料六类证据检查。只要任一当前链仍引用，就应保留并改文档说明，而不是为了目录看起来简洁而移动。

---

# 数据、表格、模型缓存与成果资产逐项清单

## 1. 资产状态标签

- CURRENT：当前主链输入或输出；
- FROZEN：P8 哈希保护的比赛事实；
- SUPPORTING：支撑当前结果但不是最终事实源；
- HISTORICAL：旧口径运行，仅用于血缘和对照；
- RESTRICTED：不得读入发现链或公开；
- OPTIONAL：需额外权限、预算或依赖。

## 2. 输入数据与字典

| 资产 | 状态 | 作用 | 维护规则 |
|---|---|---|---|
| `data/raw/` | CURRENT/LOCAL | 2022—2026 本地 JD 输入 | 不公开；修改必须新建版本 |
| `data/samples/` | SUPPORTING | 小样本开发和字段理解 | 不作为正式指标 |
| `data/evaluation/` | RESTRICTED | 评测合同和受限数据 | 不读内容、不进 GitHub、不做发现输入 |
| `dictionaries/registry.json` | CURRENT | 字典版本登记 | 路径变更需同步配置 |
| `main_pipeline_candidate_v2/position/` | CURRENT | 当前岗位标准与别名边界 | 正式写入由独立治理控制 |
| `main_pipeline_candidate_v2/skill/` | CURRENT | 当前技能标准、别名、映射、redirect | 维持 active redirect 一致性 |
| `main_pipeline_candidate_v2/responsibility/` | SUPPORTING | 旧结构化职责兼容字典 | 默认不进入 v2 主抽取 |
| `main_pipeline_candidate_v2/scenario/` | CURRENT | 场景归一化 | 使用当前评测口径 |
| v0—v5MS 版本目录 | HISTORICAL/SUPPORTING | 字典演进和构建血缘 | 不随意删除 |

## 3. 大体积结构化产物

`outputs/discovery_phase0_to4_v3/full_extraction_2022_2023/` 包含约 1.67GB 的 `structured_jds.jsonl`、约 397.6MB 的准备输入和约 58.5MB 的开放技能审核队列，是当前 P0—P5 的本地数据底座。

`full_extraction_fast_2022_2023/` 是快速运行对照，结构化输出约 1.42GB。两者用途不同，不能只因体积大删除；前者是正式验证输入，后者用于性能/消融对照。

`validation_run/p4_discovery_input_2022_2023_t15.jsonl` 约 709MB，是当前 Phase 5 和 P8 的直接冻结输入。`validation_run_bge/` 是 BGE 消融对照。

## 4. P0—P4 文件角色

| 文件 | 角色 |
|---|---|
| `phase0_frozen_baseline.json` | 初始口径和输入哈希 |
| `P0_P4_discovery_layer_validation.*` | 发现层验收结论 |
| `P0_P4_aidd_recall_root_cause.json` | AIDD 召回根因分析 |
| `p4_discovery_input_2022_2023_t15.jsonl` | Phase 5/P8 直接输入 |
| `候选新岗位发现结果表.*` | 全部候选和分数 |
| `目标窗口技能共现图.json` | 节点和边 |
| `目标窗口能力簇.*` | Louvain/Emerging 能力簇 |
| `已有岗位能力基线.csv` | 发现层技能基线，不等同 Phase 5.5 语义基线 |
| `JD证据表.*` | 候选支持记录 |
| `人工审核队列.csv` | 早期发现层队列，不是 Phase 6.2 最终工作簿 |

## 5. Phase 5 与 5.5

Phase 5 的 `candidates/*.json` 是 9 个候选的完整语义包；`candidate_phase5_summary.*` 用于总览；`AIDD_human_readable_evidence_report.md` 适合人工阅读；`cache/semantic_tasks.json` 用于稳定重放。

Phase 5.5 的 `existing_role_semantic_baseline_v1.json` 是算法工程师历史语义基线；`AIDD_semantic_boundary_profile_v1.json` 是 AIDD 聚合画像；两个 comparison JSON/MD 分别处理历史基线和 2023 控制；`algorithm_engineer_selected_jds.json` 保存抽样结果；`.npy` 是 BGE 嵌入缓存。`cost_audit.json` 和 incident 文件用于披露外部调用和异常。

## 6. Phase 6 表格与人审资产

| 资产 | 角色 |
|---|---|
| `governance_matrix.csv/json/md` | V1 的 9 候选治理总表 |
| `phase6_tool_trace.json` | Agent 工具调用与证据轨迹 |
| `candidate_shadow_results.json` | V2 规则对每个候选的 shadow 结果 |
| `governance_v1_vs_v2_comparison.*` | 规则校准差异 |
| `phase6_2_human_review_queue.csv` | 便于审计的平面队列 |
| `phase6_2_human_review_queue.xlsx` | 供审核填写的工作簿模板 |
| `phase6_2_evidence_index.json` | 工作簿行到证据的索引 |
| `phase6_3_human_review_validation.*` | 对已完成工作簿的合同校验 |
| `reviewed_governance_artifact.json` | 经过校验、可进入 Phase 7 的人审资产 |

外部的 `Phase6_2_人工二审已完成_置信度修正版.xlsx` 是人工输入源，不自动上传公开仓库；其路径和哈希由验证结果记录。

## 7. Phase 7

五个 JSON 分别承载五类治理流向，`ability_update_bundles.json` 合并已有岗位两条通道，`phase7_manifest.json` 保存输入输出哈希和状态，validation 文件说明为何通过。

## 8. P8 冻结与交付

`p8_competition_evidence_v1/` 的实验 A—F、案例数据、候选映射、治理摘要、图表数据和测试追溯属于 FROZEN。`p8_manifest.json` 保存 63 项受保护资产哈希。

`p8_competition_delivery_v1/` 只保存最终交付 manifest 与 validation；实际图、材料和安全副本位于根目录 `competition_assets/`、`handoff/`、`deliverables/` 和 `github_export/`。

## 9. 图表资产

14 组图覆盖六模块架构、AIDD 重放、职责产出、最近岗位对照、5D、风险、去重、6D/5D、双通道、Agent 价值、人审门、已有岗位演化、双通道回流和治理分布。每组有 SVG/PNG；图表编号与 `competition_assets/figure_index.md` 一致。

## 10. 归档区

`archive/repository_governance_20260812/` 保存已确认脱离当前入口的旧脚本、旧交付材料、旧根模块和测试临时资产。归档是可恢复移动，不是事实删除；任何恢复都要重新检查依赖和文档口径。

## 11. 资产变更原则

- 大文件不能仅因体积归档；先判断是否为当前输入或冻结依赖；
- 表格不能仅因已有 JSON 就删除；CSV/XLSX 可能承担人审和交接功能；
- 缓存不能盲删；付费/非确定性任务需要缓存复现；
- 旧字典不能盲删；当前 v2 的 provenance 可能引用它；
- 冻结资产禁止原位重算覆盖；需要新版本目录。

---

# 阶段成果、输入输出与证据追溯矩阵

## 1. 追溯目的

本表回答三类问题：某个结论由哪个阶段产生；重跑一个阶段会影响哪些下游；写作中的数字应回到哪个文件核验。

## 2. P0—P8 追溯

| 阶段 | 前置输入 | 关键处理 | 直接产物 | 被谁使用 |
|---|---|---|---|---|
| P0 | v2 字典、结构化 JD、配置 | 冻结版本、哈希和口径 | frozen baseline | P1—P8 |
| P1 | 2022—2023 记录 | strict data views | as-of/target/future 边界 | P2—P5.5 |
| P2 | duplicate 元数据 | 独立单元与有效企业支持 | duplicate-aware 输入 | 图、5D、实验 A |
| P3 | 目标年独立单元 | 图、双通道、Hard Gates、5D | 候选、图、证据表 | P4、P5、实验 B—D |
| P4 | P3 候选 | AIDD strict replay 与稳定 ID | AIDD 冻结发现结果 | P5、实验 E、P8 |
| P5 | 9 候选及支持 JD | 职责/产出/场景抽取与验证 | semantic bundles | P5.5、P6 |
| P5.5 | AIDD、历史/当期算法工程师 JD | 多样性抽样、画像聚合、四维比较 | existing-role baseline | P6.1、AIDD 案例 |
| P6.0 | Phase 5 包、Agent 框架 | 支持/反证/证据审计 | V1 governance matrix | P6.1、实验 F |
| P6.1 | V1 结果、V2 rules | 通用规则 shadow replay | V2 decision trace | P6.2 |
| P6.2 | V2 结果、证据索引 | 生成审核包 | CSV/XLSX/manifest | 人工审核、P6.3 |
| P6.3 | 已完成人审工作簿 | 合同与哈希校验 | reviewed artifact gate | P7 |
| P7 | 人审资产、时序变化 | 五类分流、双通道合并 | new asset / updates / archives | P8 |
| P8a | P0—P7 成果 | A—F、案例、追溯、哈希冻结 | P8 evidence | P8b、写作、PPT |
| P8b | fact sheet、P8 evidence | 生成图、文档、handoff、export | 比赛交付包 | 团队交付 |

## 3. 结论到证据

| 结论 | 最短证据链 |
|---|---|
| 去重会改变候选排序 | `experiment_A_duplicate.json` → fact sheet → F07 |
| 当前发现用统一 5D | `experiment_C_6d_vs_5d.json` → F08 |
| Emerging 有增量召回 | `experiment_D_louvain_emerging.json` → F09 |
| AIDD 在 2023 当时可发现 | `experiment_E_aidd_replay.json` + source validation → F02 |
| AIDD 具有职责和产出闭环 | Phase 5 AIDD bundle → P8 AIDD case data → F03 |
| 算法工程师只能部分解释 | Phase 5.5 comparison → AIDD case data → F04 |
| 9 个 new-like 收敛为 1 NEW | governance summary + Experiment F → F10/F14 |
| 人工确认但未发布 | reviewed artifact + new position asset → F11 |
| 信号能回流已有岗位 | Phase 7 structural changes + temporal changes → F12/F13 |

## 4. 重跑影响范围

- 改原始数据或字典：影响 P0 之后所有阶段；
- 改 duplicate 规则：影响图、评分、候选、支持度和所有语义抽样；
- 改图或 5D：影响 P3 候选顺序和 P5 cohort；
- 改职责抽取：影响 P5.5、P6、P7 和案例；
- 改治理规则：至少重跑 P6.1—P8；
- 改人审：至少重跑 P6.3—P8；
- 只改文案/排版：可只重跑 P8b，但不得改变 fact sheet 数字。

## 5. 冻结保护

P8a 将 63 项关键源资产写入 `frozen_hashes_after`。P8b 重建先读取 before，再在生成后读取 after；任何差异都会记录在 `changes` 并使状态不能保持 READY。冻结保护的目的是阻止“为了让图好看而静默改数据”。

## 6. 结果版本原则

新的数据、算法或人工审核不应覆盖当前 v1 输出目录。应创建新版本目录和 schema version，保留旧 manifest，再明确新旧差异。这样项目书中的历史数字仍可复核。

---

# 项目书、大型报告与论文写作材料组织指南

## 1. 本文用途

本文帮助把项目知识转成完整写作，而不是只提供宣传摘要。可直接使用的长篇正文汇编位于 `deliverables/Career_Starmap_项目总材料_供挑战杯总文档整合.md`；本文件说明如何选择、裁剪和引用。

## 2. 推荐大型文档结构

### 第一章：问题背景与需求

写清招聘市场为什么需要从能力结构观察岗位演化；标题方法、关键词方法和简单频次方法分别有什么不足；重复转载、未来泄漏和技能新颖性误判为何会损害结论。

### 第二章：总体目标与设计原则

说明系统不是自动岗位发布器，而是“发现—反证—人审—分流”的决策支持系统。介绍 Raw/Independent 双视图、strict as-of、分数/风险分离、技能/职责分工和正式写入门控。

### 第三章：数据与字典

说明数据年份、字段、来源边界、字典版本、重复治理和受限数据隔离。不要公开原始企业 JD，也不要把 T15 文本复制风险写成法律结论。

### 第四章：技术方法

依次写结构化抽取、技能图边权、Louvain、Emerging-seed、Hard Gates、5D、QualityFlags、职责补证、已有岗位基线、Agent 反证、人审和 Phase 7 回流。

### 第五章：系统实现

按 P0—P8 描述入口、输入、输出、manifest、缓存、成本、安全和测试。强调配置驱动和稳定 ID。

### 第六章：案例与实验

AIDD 是主新岗位候选案例；编译器/AI 编译是已有岗位能力演化案例。Experiment A—F 要分别写目的、对照、结果、解释和限制，避免只罗列数字。

### 第七章：创新、价值与应用

统一为四点：能力结构先于标题；Louvain+Emerging 双通道；技能高召回+职责高精度；新岗位与已有岗位演化统一治理。业务价值包括人才培养、课程调整、招聘标准、岗位画像和产业观察。

### 第八章：限制和未来工作

必须披露来源集中、n=9、部分年度、bundle 待审、原始数据不公开、非生产系统。未来工作可以写 2026 全量回灌、更多来源、生产 registry 和持续监测，但不能写成已完成。

## 3. 建议篇幅

| 部分 | 项目书建议字数 |
|---|---:|
| 背景与问题 | 1,200—2,000 |
| 数据与治理 | 1,500—2,500 |
| 核心算法 | 3,000—5,000 |
| 系统实现 | 2,000—3,500 |
| 实验 | 2,000—3,000 |
| 案例 | 1,500—2,500 |
| 创新与价值 | 1,000—1,800 |
| 局限与展望 | 800—1,500 |

## 4. 图表安排

- 总体技术路线：F01；
- 数据治理对比：F07；
- 双通道：F09；
- 五维与风险：F05/F06/F08；
- AIDD 发现、职责和对照：F02/F03/F04；
- Agent 与人审：F10/F11/F14；
- 已有岗位演化：F12/F13。

正文首次引用图时必须同时写出“图证明什么”和“不能证明什么”。

## 5. 关键论证链

### 5.1 为什么发现层成立

去重改变图和候选 → 双通道补充局部结构 → 统一 5D 形成稳定优先级 → AIDD 在严格历史窗口仍被发现。

### 5.2 为什么治理层必要

技能新颖性产生 9 个 new-like → 加入职责和已有岗位反证 → 最终只有 1 NEW，其余进入 UPDATE/DIRECTION/DEFER。

### 5.3 为什么系统价值不依赖“造新岗位数量”

未成为新岗位的能力结构仍进入已有岗位更新、方向归档和观察池，减少信息损失并支持岗位画像演化。

## 6. 数字引用规范

所有当前数字从 fact sheet 引用；实验细节回到 P8 evidence；旧 6D、旧候选数和旧 ID 只在方法对比中出现并明确标注历史。不要用 `196` 替代当前实验口径，也不要把 182 写成所有历史测试总数。

## 7. 可直接使用的标准标题

- “从岗位标题到能力结构：Career Starmap 的新岗位发现方法”；
- “基于招聘 JD 的新兴能力簇发现与岗位边界治理”；
- “技能共现图、职责反证与人机协同的岗位演化识别”；
- “新岗位候选与已有岗位能力演化的统一治理框架”。

## 8. 写作审校清单

- 是否把候选误写成正式岗位；
- 是否解释独立支持而不是只报 JD 行数；
- 是否披露 AIDD 来源集中；
- 是否把 88.89% 错写为准确率；
- 是否解释 Emerging 候选的最终流向；
- 是否区分发现分数、治理维度和人工决定；
- 是否说明 2026 全量缺口；
- 是否引用当前文件而不是 archive。

---

# PPT、答辩与可视化材料设计

## 1. PPT 的任务

PPT 不是把项目文档缩小。它需要在有限时间内完成三件事：让评委理解问题；相信技术链能解决问题；看到边界披露和落地价值。推荐 10—12 页正文，附录保留算法、数据和问答。

## 2. 推荐 12 页结构

| 页 | 标题 | 核心信息 | 素材 |
|---:|---|---|---|
| 1 | 招聘市场如何更早发现岗位变化 | 标题稳定晚于能力结构 | 项目标题、问题示意 |
| 2 | 三类传统误判 | 标题包装、技能堆叠、转载放大 | 自制问题图 |
| 3 | 六模块总体架构 | 从 JD 到统一治理出口 | F01 |
| 4 | 可信数据基础 | Raw/Independent、时间隔离 | F07 |
| 5 | 双通道能力簇发现 | Louvain 全局 + Emerging 局部 | F09 |
| 6 | 五维排序和风险分离 | 先排序，风险不隐藏 | F05/F06/F08 |
| 7 | AIDD 当时能否被发现 | 2022→2023 strict replay | F02 |
| 8 | AIDD 是否形成岗位边界 | 职责、产出、算法工程师反证 | F03/F04 |
| 9 | Agent 与 Human Review | 9→1、NOT_PUBLISHED | F10/F11/F14 |
| 10 | 不成新岗位也有价值 | 已有岗位双通道演化 | F12/F13 |
| 11 | 实验与可信性 | A—F、21/21、63 hash | 实验矩阵 |
| 12 | 创新、应用和边界 | 四点创新、应用、限制 | 总结页 |

## 3. 每页讲法

每页只保留一个主结论、一个视觉中心和最多三个数字。先说结论，再解释证据，最后主动给出边界。例如 F10 页应说：“在 9 个高价值候选中，加入职责反证和人审后，新增岗位调用从 9 个收敛到 1 个；88.89% 是样本内过度新增调用减少率，不是准确率。”

## 4. 14 组图的角色

| 图 | 角色 |
|---|---|
| F01 | 六模块总体架构，开场和结尾均可使用 |
| F02 | AIDD 严格历史发现数字 |
| F03 | AIDD 职责与业务产出闭环 |
| F04 | AIDD 与算法工程师对照 |
| F05 | 5D Discovery Score |
| F06 | QualityFlags 独立风险 |
| F07 | Raw 与 duplicate-aware 对比 |
| F08 | 旧 6D 与新 5D 排序变化 |
| F09 | Louvain 与 Emerging 双通道 |
| F10 | Agent 反证价值 9→1 |
| F11 | 人工审核门和 NOT_PUBLISHED |
| F12 | 已有岗位能力时序演化 |
| F13 | 时序+结构双通道更新 |
| F14 | 五类治理分布 |

## 5. 三条叙事主线

### 主线 A：技术可信

数据治理 → 图 → 双通道 → 5D → 职责与反证 → 人审。

### 主线 B：案例可信

AIDD 当时可发现 → 有职责和产出闭环 → 算法工程师只能部分解释 → 人工确认候选但未发布。

### 主线 C：业务完整

1 个 NEW 不是失败；3 UPDATE、3 DIRECTION、2 DEFER 说明系统能把不同信号送到正确治理出口。

## 6. 答辩高风险问题

- 数据合法吗、为什么不公开原始 JD；
- 为什么不是标题聚类；
- Louvain 是否过时、为什么没用更多算法；
- 5D 权重为什么等权；
- AIDD 是否只是算法工程师加药物领域；
- n=9 是否太小；
- 人工审核是否证明系统不自动化；
- 2026 全量为什么没完成；
- 为什么没有正式写入岗位字典。

回答要遵循：先承认边界，再说明当前证据能支持什么，最后说明未来扩展，不要用新概念掩盖问题。

## 7. 视觉规范建议

- 所有数字从 `handoff/ppt/key_numbers.md` 复制；
- 当前状态用一种颜色，历史对照用灰色，风险用橙色；
- NEW、UPDATE、DIRECTION、DEFER、REJECT 颜色在所有页一致；
- AIDD 始终显示稳定 ID 或统一简称，不显示旧 ID；
- 页脚注明 `candidate / not published`；
- 复杂算法公式放附录，正文使用流程和直觉解释。

## 8. 已有材料入口

详细页序、图表索引、关键数字、页面素材映射和 claim boundary 位于 `handoff/ppt/`；视频和问答分别位于 `handoff/video/` 与 `handoff/defense/`。这些文件由 P8 生成器维护，改动生成逻辑后必须重新跑测试。

---

# 当前状态、限制、风险与后续路线

## 1. 当前成熟度判断

Career Starmap 已达到比赛研究原型和可审计决策支持系统的完成度：核心链路已实现，主案例、对照案例、实验、人审和交付材料已闭环。它尚未达到生产级岗位标准平台的完成度。

## 2. 已经成立的能力

- 能按严格历史窗口构建 duplicate-aware 技能图；
- 能用 Louvain+Emerging 发现候选；
- 能用 5D 与 QualityFlags 形成可解释优先级；
- 能为候选构造职责和业务产出证据；
- 能与最近已有岗位做语义比较；
- 能输出五类通用治理建议和规则 trace；
- 能校验人工审核并进行 Phase 7 分流；
- 能冻结证据、生成图表和安全公开副本。

## 3. 不能外推的内容

- AIDD 候选结论不能代表全国岗位标准已建立；
- 9 个治理样本不能估计总体准确率；
- 招聘 JD 不能完整代表企业内部真实职责；
- 来源集中使市场扩散结论需要谨慎；
- 2026 部分年度不能做完整同比和衰退判断；
- 编译器案例和两个 bundle 不能说明已有岗位画像已正式更新。

## 4. 技术债与风险

| 风险 | 当前控制 | 后续需要 |
|---|---|---|
| 来源集中 | QualityFlag、独立支持统计 | 扩展合法多源覆盖 |
| 重复转载 | T15、Independent Unit | 回灌 2026 全量链 |
| 语义成本 | 候选后置、缓存、预算门 | 本地模型评估与抽样优化 |
| 基线偏差 | 历史+当期控制、同一抽取合同 | 多岗位基线自动选择 |
| 样本小 | 严格限定指标解释 | 扩大人审样本和一致性研究 |
| 人审主观性 | 工作簿合同、置信度、trace | 多审核人一致性和仲裁 |
| 正式发布风险 | formal writes=0 | 版本化 registry 与审批回滚 |
| 代码历史层较多 | manifest 和角色文档 | 分阶段消除真正无引用兼容层 |

## 5. 近期优先级

比赛提交前不再增加算法 Phase。优先完成：大型项目书整合、PPT 视觉设计、UI 接入、视频录制、答辩演练和所有材料的口径校对。

## 6. 比赛后优先级

1. T15 回灌后的 2026 全量 v3.0 重跑；
2. 更广的多源合法数据覆盖；
3. 扩大治理人审样本和审核一致性；
4. 多候选最近已有岗位基线自动化；
5. 生产级 registry、审批、版本和回滚；
6. 增量技能图与持续监测；
7. 在相同评测合同下比较 Leiden、Infomap 或更多社区算法；
8. 更完整的 temporal lineage 和外部有效性研究。

## 7. 何时可以归档代码或资产

满足以下全部条件才归档：不被当前入口导入；不被配置引用；不被测试或证据重放使用；不在 manifest 或冻结哈希中；不解释当前字典和成果血缘；有替代实现且迁移记录完整。否则应保留并把角色说明清楚。

## 8. 项目成功标准

项目成功不以“发现多少新岗位”为唯一指标，而以是否能在证据可追溯、时间无泄漏、重复受控、边界可解释和人审可治理的前提下，把新兴能力信号送到正确出口为标准。

---
