# ChallengeCup TalentGraph2026

Career StarMap is a multi-source data-driven platform for job-skill graph construction, capability evolution analysis, emerging job discovery, resume parsing, and talent-job matching.

> 当前状态：2026-07-23 项目目录和字典版本已统一；2022—2026 全量正式流程已完成；V4 Pro 字典是待未来300条盲测的候选版，尚未替换第三版冻结成果。

本项目从招聘 JD 构建岗位与能力图谱，已经完成统一字典下的技能趋势、岗位热度、新岗位发现和既有岗位能力更新。第一版不把跨年度能力簇轨迹作为前置条件；历史年度用于岗位能力基线和趋势统计。

## 一句话结论

项目当前已经从早期的 2026 单窗口演示，升级为 2022—2026 五年正式全量流程。正式成果使用第三版冻结字典从头重跑 277,213 条去重 JD；第四版字典目前只是候选验证版，不能与正式结果混用。

## 已完成结果

- 2022—2026 原始记录 309,437 条，精确去重后 277,213 条；
- 三轮字典自举，每轮按年度均衡抽取 10,000 条；
- Flash 审核高风险 JD 和字典候选，Pro 复核影响全局字典的候选；
- 冻结字典：94 个岗位、182 个技能、63 类职责、13 类场景；
- 170,329 条 JD 命中至少一个标准技能，覆盖率 61.44%；
- 岗位热度覆盖 94 个正式岗位，2026 为不完整年度；
- 2026 目标窗口发现 15 个能力簇：7 个行业普遍趋势、6 个既有岗位能力更新、2 个潜在独立岗位候选；
- 既有岗位能力更新产生 275 条观察性变化和 790 条证据；
- 自动化测试覆盖字典版本解析、当前字典重评、大小写/否定上下文消歧、显式技能层级推断、Agent 语义消歧、历史快照、超大社区拆分、能力涌现识别和严格遮罩回测。

第四版候选字典新增中文方法能力与具体技术，清理了重复/歧义技能、泛化岗位和场景长句别名。在150条现有人工标注上，岗位大类准确率保持92.67%，核心技术技能F1由69.52%升至71.86%；该版本仍需职责/场景人工抽样后才可冻结。

在此基础上，DeepSeek V4 Pro 使用现有150+50条开发集完成自动审核，生成
109岗位、228技能、63职责、13场景的 `v4_pro_candidate`。它没有使用未来
300条盲测集。该候选版已经完成277,213条全量实验重跑，形成4个去重后的候选
岗位族，但当前仍不能替换V3正式版。

潜在独立岗位候选为“智能驾驶系统工程师”和“机器人系统工程师”。它们已经完成 Pro 定义生成与证据引用校验，但仍应表述为候选，不等于行业正式认定的新岗位。

## 正式流程

```text
2022—2026 原始 JD
  → 规则优先归一化与置信度分级
  → Flash 均衡抽样审核高风险 JD
  → Flash 初审字典候选
  → Pro 复审影响全局字典的候选
  → 仅发布双模型高置信一致且程序校验通过的词条
  → 三轮后冻结统一字典
  → 全量 277,213 条 JD 从头重跑
  → 技能趋势 / 岗位热度 / 能力簇 / 新岗位三分类 / 既有岗位能力更新
  → Pro 生成潜在岗位定义并校验证据
```

## 主要目录

| 路径 | 内容 |
|---|---|
| `data/raw/` | 2020—2026 原始数据；本次正式窗口使用 2022—2026 |
| `data/processed/cross_year_2022_2026_final/` | 冻结字典重跑后的 277,213 条统一 JSONL |
| `data/dictionaries/registry.json` | 唯一字典版本登记；`production`=V3，`candidate`=V4 Pro |
| `data/dictionaries/versions/` | V0、V1、V2、V3、V4、V4 Pro 六个完整版本快照 |
| `data/evaluation/development/` | 现有150+50条开发/更新数据 |
| `data/evaluation/blind/` | 未来300条盲测隔离区；当前不含数据 |
| `data/processed/historical_snapshot_2024_v2/` | 2022—2023基线、2024 OOV检测并冻结的改进版无未来信息快照 |
| `data/processed/historical_snapshot_2023_v2/` | 仅用2022建基线、2023检测、2024验证的改进版滚动历史快照 |
| `outputs/dictionary_bootstrap_2022_2026/` | 三轮 Flash/Pro 字典自举、共识和版本审计 |
| `outputs/full_2022_2026/skill_trends/` | 技能和技能组合年度趋势 |
| `outputs/full_2022_2026/job_heat/` | 94 个标准岗位热度 |
| `outputs/full_2022_2026/new_job_discovery/` | 能力簇、三分类、证据、潜在岗位定义 |
| `outputs/full_2022_2026/job_evolution/` | 既有岗位能力画像、变化和证据 |
| `outputs/full_2022_2026_v4_pro_candidate/` | V4 Pro候选版独立全量实验、岗位族定义和V3对照 |
| `outputs/evaluation/current_extraction/` | 当前冻结字典在150条人工标注上的重新评测 |
| `outputs/evaluation/agent_mask_2024/` | 2024检测、2025—2026揭示的Agent历史遮罩回放 |
| `outputs/evaluation/agent_mask_2024_strict/` | 不使用2025—2026词表或岗位信息的严格Agent回测 |
| `outputs/evaluation/rolling_multi_target_mask/` | 排除Agent目标、包含负对照与随机基线的多时间起点汇总 |
| `outputs/dictionary_improvement_v4/` | 第四版候选字典、v3/v4同样本、评测和审计报告 |
| `docs/project_docs/README.md` | 当前文档入口、阅读顺序和口径优先级 |
| `docs/project_docs/current/01_2022-2026全量正式运行报告.md` | 本次全量成果说明 |
| `docs/project_docs/current/05_评测改进与Agent历史遮罩回放.md` | 最新评测口径、算法改进和边界 |
| `docs/project_docs/current/06_第四版字典与抽取改进.md` | v4改动、对照指标、使用边界与冻结条件 |
| `docs/project_docs/current/07_多目标滚动历史遮罩实验.md` | 其他岗位遮罩、负对照、成功与失败时间切分 |
| `docs/project_docs/current/09_项目目录重构与字典版本规范.md` | 新目录结构、六版字典谱系和盲测隔离规范 |
| `docs/project_docs/current/10_V4Pro候选字典全量运行报告.md` | V4 Pro候选字典全量实验、岗位更新和新岗位候选 |
| `archive/source_deliveries/` | 原 `2026/`、`tzb/`、`tzb2026try/` 来源交付 |
| `archive/legacy_workflows/` | 原 `历史数据/`，已退出当前主流程 |
| `archive/legacy_code/` | 从 `src/` 移出的旧实验代码 |
| `docs/project_docs/archive/development_notes/` | 已归档的开发纪要 |

## 核心代码

- `src/preprocessing/iterative_dictionary_bootstrap.py`：三轮字典迭代和最终冻结重跑；
- `src/common/dictionary_paths.py`：统一解析字典版本并验证四类文件哈希；
- `src/preprocessing/deepseek_low_confidence_workflow.py`：Flash 高风险 JD 联合抽取；
- `src/preprocessing/dictionary_update_workflow.py`：四类字典候选审核和版本发布；
- `src/preprocessing/compare_dictionary_reviews.py`：Flash/Pro 双模型共识；
- `src/analytics/skill_trend_metrics.py`：技能与组合趋势；
- `src/analytics/job_heat_metrics.py`：正式岗位热度；
- `src/discovery/new_job_discovery.py`：技能共现图、Louvain社区、超大社区递归拆分、新兴种子局部簇、三分类和六维评分；
- `src/discovery/merge_dual_model_decisions.py`：Flash/Pro 三分类合并和 Pro 仲裁；
- `src/discovery/validate_role_definitions.py`：岗位定义证据校验；
- `src/analytics/job_ability_evolution.py`：既有岗位能力更新。
- `src/evaluation/evaluate_current_extraction.py`：重新运行当前字典评测150条人工标注；
- `src/evaluation/build_historical_snapshot.py`：构建2022—2023基础词表、2024检测词表和审计哈希；
- `src/evaluation/historical_mask_backtest.py`：严格分离候选发现与未来揭示的历史回测。
- `src/evaluation/multi_target_mask_backtest.py`：区分能力组合涌现与仅标题增长，并计算Hit@K、负对照和随机基线；
- `src/evaluation/aggregate_mask_backtests.py`：汇总多个检测年份，并保留改进前诊断基线。
- `src/preprocessing/build_dictionary_v4.py`：从v3可重复生成不覆盖正式版的v4候选字典；
- `src/evaluation/compare_dictionary_versions.py`：生成v3/v4字典、标注集与同样本对照报告。

## 验证

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -q
```

API Key 只从 Windows 用户环境变量 `DEEPSEEK_API_KEY` 读取，不写入项目文件。全量 JD 不逐条调用大模型；大模型只处理抽样高风险记录、字典候选和少量语义模糊能力簇。

## 文档导航

- 文档入口：`docs/project_docs/README.md`
- 当前真实口径：`docs/project_docs/current/00_当前项目状态与结论.md`
- 完整正式报告：`docs/project_docs/current/01_2022-2026全量正式运行报告.md`
- 项目理解地图：`docs/project_docs/current/02_项目全景理解地图.md`
- 逐文件说明：`docs/project_docs/current/03_逐文件角色说明.md`
- CSV 字段字典：`docs/project_docs/current/04_CSV表字段说明.md`
- Agent严格回测：`docs/project_docs/current/05_评测改进与Agent历史遮罩回放.md`
- v4字典改进：`docs/project_docs/current/06_第四版字典与抽取改进.md`
- 多目标滚动遮罩：`docs/project_docs/current/07_多目标滚动历史遮罩实验.md`
- 目录与字典版本规范：`docs/project_docs/current/09_项目目录重构与字典版本规范.md`
- V4 Pro候选全量运行：`docs/project_docs/current/10_V4Pro候选字典全量运行报告.md`
- 开发纪要归档：`docs/project_docs/archive/development_notes/2026-07-19_本窗口开发纪要_从同学新文件到严格遮罩改进.md`

## 2026-07-23 整理说明

- `docs/project_docs/current/` 保留当前口径、正式报告、评测报告和版本规范；过程纪要已归档。
- `src/` 保留当前主流程和兼容入口；旧跨窗口能力簇轨迹实验已归档到 `archive/legacy_code/`。
- 项目内 Python 运行缓存已删除；`.venv` 依赖缓存未清理。
