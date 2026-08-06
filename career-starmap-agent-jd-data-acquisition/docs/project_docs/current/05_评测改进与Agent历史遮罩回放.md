# 评测改进与 Agent 历史遮罩回放

> 状态日期：2026-07-18。  
> 文档整理日期：2026-07-19。本文记录本轮新增代码、真实运行结果和仍未解决的实验边界。

## 1. 为什么要改

原流程工程上已经跑通，但有两个科研可信度缺口：

1. 旧的“技能F1=80.75%”只是比较人工标注CSV里已有的旧抽取列，并没有重新运行第三轮冻结字典；
2. 单一Louvain社区会把Agent、RAG等新兴技能并入大型AI社区，社区超过最大技能数后整体被过滤，导致2024已有明显信号却无法形成候选。

## 2. 当前抽取评测

`src/evaluation/evaluate_current_extraction.py` 会加载当前岗位字典和技能字典，重新处理150条人工标注JD，再计算指标和逐条误差。

| 指标 | 当前值 |
|---|---:|
| 岗位大类准确率 | 92.67% |
| 技能微平均Precision | 60.73% |
| 技能微平均Recall | 81.28% |
| 技能微平均F1 | 69.52% |
| TP / FP / FN | 317 / 205 / 73 |

结论：当前抽取偏高召回、低精度。最常见的表面假阳性包括LLM、RAG、Agent、OpenCV、ERP等，但人工标签本身不穷尽，必须先复核标注遗漏，不能直接把所有FP从字典删除。

## 3. Agent语义消歧

规则抽取新增“智能体 → Agent”中文别名，同时要求命中点附近出现大模型、LLM、RAG、LangChain、Dify、工具调用、工作流等上下文。游戏NPC、行为树、传统强化学习智能体和“智能体验顾问”不会仅凭字符串命中Agent。

这一步不调用LLM，适用于全量规则抽取。现有277,213条冻结数据保持不变；只有下一次从原始JD重跑时才会应用新规则，避免静默篡改已经审计的正式成果。

## 4. 新兴种子技能局部簇

改进前，2024年的Agent技能节点有389条JD支持，最强邻居为RAG、LangChain、SFT、RLHF和LLM；但完整Louvain社区包含34个技能，超过原上限30，因此整个社区被过滤。

新增通道的步骤是：

```text
计算目标窗口技能DF与历史窗口技能DF
→ 筛选支持量达标且频率增幅明显的种子技能
→ 选择种子的若干强邻居
→ 仅保留“含种子且至少含一个邻居”的JD
→ 形成锚定局部簇
→ 与Louvain社区及其他局部簇按技能Jaccard去重
```

该算法是通用的，不写死Agent名称。Louvain负责发现成熟的大结构，新兴种子局部簇负责召回被大社区吞没的早期方向。

## 5. 2024遮罩回放结果

实验设置：

- 候选发现可见数据：2022—2024，共168,656条；
- 目标检测窗口：2024，共60,762条；
- 未来揭示：2025—2026，共108,557条；
- LLM调用：0；
- 目标：LLM Agent工程师方向。

结果：

- 2024 LLM Agent语境JD：480条，每万条78.9967；
- 2025：3,918条，每万条407.0311；
- 2026不完整年度：934条，每万条759.4113；
- 未来峰值相对2024提升9.6132倍；
- 改进前：11个候选中没有Agent，`Hit@5=false`；
- 使用正式2022—2026冻结字典的回放：`RAG + LLM + Agent`局部簇综合排名第2，`Hit@5=true`；
- 相对2025年Agent岗位标题集中出现，提前量为1年。

这一组结果的等级为 `time_masked_replay`，因为正式冻结字典本身看过2025—2026。

## 6. 严格历史快照与回测

严格版本已经完成，入口为 `src/evaluation/build_historical_snapshot.py`。时间边界如下：

```text
2022—2023：建立基础技术词表和历史岗位标题基线
2024：只通过通用上下文技术标识符规则发现当期OOV词，随后冻结
2025—2026：只使用冻结快照匹配和揭示，不参与词表、IDF、阈值、基线或候选生成
LLM：0次
```

改进版快照包含2,764个ASCII技术标识符、72个中文高层技能词和8,363个2022—2023岗位标题基线项；页面标签噪声 `div` 已删除。所有2022—2026原始文件、快照文件和独立归一化JSONL均保存SHA-256。

严格回测结果：

- `validity_grade=strict_historical_backtest`；
- 2024及以前可见168,656条，未来揭示108,557条；
- 候选153个；超大社区不再整块丢弃，而是递归拆分；
- 广义Agent相关大模型簇首次命中排名第4；
- 明确的 `RAG + Agent + LLM` 簇排名第6；
- 必备技能：RAG、Agent、LLM、LangChain、Prompt；
- 2024支持324条JD、211家企业；
- 最近历史岗位为“大模型算法工程师/专家”，综合相似度0.329006；
- 宽口径概念召回 `Hit@5=true`，但显式Agent簇不满足Top5；相对2025年岗位标题集中出现领先1年；
- 2025 LLM Agent语境JD 3,918条，2026部分年度934条；未来峰值相对2024为9.6132倍。

## 7. 不能夸大的地方

严格时间隔离已经解决，但实验仍有这些边界：

1. 开放词汇召回较高，153个候选中仍有商业平台名、软件套件拆词等噪声；
2. 本次严格快照不使用未来职责/场景字典，因此职责相似度为空，主要验证技能图召回；
3. `Hit@5`证明算法能提前召回方向，不等于所有候选Precision已经达标；
4. Agent目标和2024检测年份是预先选定的案例，还需要RAG、VLM等多个目标和负对照；
5. 阈值仍需在独立开发集上校准，不能使用2025—2026结果反向调参。

## 8. 成果位置

```text
outputs/evaluation/current_extraction/当前抽取评测.json
outputs/evaluation/current_extraction/逐条误差明细.csv
outputs/evaluation/agent_mask_2024/回测审计与指标.json
outputs/evaluation/agent_mask_2024/检测窗口候选.csv
outputs/evaluation/agent_mask_2024/未来揭示验证.csv
data/processed/historical_snapshot_2024_v2/snapshot_manifest.json
data/processed/historical_snapshot_2024_v2/skill_snapshot.json
data/processed/historical_snapshot_2024_v2/position_snapshot.json
outputs/evaluation/agent_mask_2024_strict_v2/回测审计与指标.json
outputs/evaluation/agent_mask_2024_strict_v2/检测窗口候选.csv
outputs/evaluation/agent_mask_2024_strict_v2/未来揭示验证.csv
```

下一优先级不是继续增加LLM调用，而是建立500—1000条与字典构建完全隔离、技能标签穷尽的金标准，并对153个严格回测候选做抽样Precision和负对照评估。
