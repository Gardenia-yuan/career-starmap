# 源码目录说明

> 更新日期：2026-07-23  
> 当前主线：规则优先跨年归一化、三轮字典自举、冻结字典全量重跑、技能趋势/岗位热度/新岗位发现/能力更新。

- `preprocessing/`：跨年 JD 清洗、规则抽取、低置信样本 DeepSeek 审核、字典候选治理、三轮自举和 v4 候选字典构建。
- `analytics/`：技能趋势、岗位热度和既有岗位能力变化指标。
- `discovery/`：技能共现图、Louvain 社区、新兴种子局部簇、岗位基线、三分类、岗位定义证据校验。
- `evaluation/`：当前抽取重评、历史快照、Agent 遮罩回测、v3/v4 字典对照。
- `common/`：DeepSeek 客户端等共享基础代码。
- `visualization/`：报告及前端使用的离线图表，需要安装根目录的可选可视化依赖。

已退出当前主线的实验代码归档到 `../archive/legacy_code/`。当前 `src/` 只保留
正式流程、兼容入口、评测和可视化代码。

当前正式入口优先看：

1. `preprocessing/iterative_dictionary_bootstrap.py`
2. `preprocessing/prepare_cross_year_data.py`
3. `analytics/skill_trend_metrics.py`
4. `analytics/job_heat_metrics.py`
5. `discovery/new_job_discovery.py`
6. `analytics/job_ability_evolution.py`
7. `evaluation/evaluate_current_extraction.py`
8. `evaluation/historical_mask_backtest.py`

旧入口 `preprocessing/prepare_2026_full_data.py` 和 `scripts/run_full_2026_pipeline.py`
保留作 2026 单窗口兼容，不是当前正式跨年主入口。
