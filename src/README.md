# 源码目录说明

> 更新日期：2026-08-08

## 当前主线

| 目录 | 作用 |
|---|---|
| `pipeline/` | JD 结构化主流程、岗位 V1.4、技能 V3.3 恢复链 |
| `preprocessing/` | 统一字典构筑、技能路由、开放候选与兼容预处理 |
| `common/` | 字典版本解析、数据隔离、DeepSeek 客户端 |
| `acquisition/` | career normalization-record 离线适配与多源交叉验证输入 |
| `analytics/` | 技能趋势、岗位热度、既有岗位能力更新 |
| `discovery/` | 新岗位发现、定义碰撞拦截、内部复核和正式候选收口 |
| `evaluation/` | 统一评估入口及保留的核心评估模块 |

## 现行入口

```powershell
# 字典计划，默认不执行
.\.venv\Scripts\python.exe -m src.preprocessing.dictionary_build_main

# JD 结构化，默认最多3条且不调用API
.\.venv\Scripts\python.exe -m src.pipeline.jd_structured_main `
  --input <JD.csv或jsonl> `
  --output-dir <输出目录> `
  --max-records 3

# 两通道端到端跑通：精度通道启用岗位/技能/场景LLM
.\.venv\Scripts\python.exe -m src.pipeline.run_end_to_end `
  --profile precision --max-records 1 `
  --output-dir outputs\end_to_end_precision_smoke

# 批量目标通道的小规模验证：严格零LLM
.\.venv\Scripts\python.exe -m src.pipeline.run_end_to_end `
  --profile batch-local `
  --output-dir outputs\end_to_end_batch_smoke

# 查看评估任务，默认不执行
.\.venv\Scripts\python.exe -m src.evaluation.evaluation_main --list
```

工程主流程是 `main_pipeline_candidate_v2`，已接入岗位 V1.6、审核后技能字典和 JD 场景完结版；职责默认关闭。它仍是候选版本，`production` / `formal` 未切换。V1 保留为不可变历史冻结证据。

开发 JD 解析前请阅读 `docs/project_docs/current/02_JD结构化解析与归一化开发说明.md`。
