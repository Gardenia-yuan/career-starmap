# JD 结构化解析与归一化交接说明

> 更新日期：2026-08-08

## 当前范围

主链覆盖岗位获取、JD 岗位/技能/场景结构化、趋势与热度、新岗位候选、既有岗位能力更新。职责兼容资产保留但默认关闭。

## 当前版本

- 工程主流程：`main_pipeline_candidate_v2`；
- 工程别名：`engineering_main`；
- 生产兼容别名：`production/formal=v3_frozen`，不要自动修改；
- 主配置：`config/main_pipeline_candidate_v2.json`；
- 双通道：`config/end_to_end_profiles_v1.json`；
- 主字典：`data/dictionaries/versions/main_pipeline_candidate_v2/`；
- 正式回归集：`data/evaluation/challenge_cup_latest_gold_200_after_fp_arbitration/`。

## 两条运行方式

```powershell
# 高精度：允许显式调用 DeepSeek，建议从 1 条开始
.\.venv\Scripts\python.exe -m src.pipeline.run_end_to_end `
  --profile precision --max-records 1 `
  --output-dir outputs\runs\precision_smoke

# 批量：严格零外部 LLM
.\.venv\Scripts\python.exe -m src.pipeline.run_end_to_end `
  --profile batch-local `
  --output-dir outputs\runs\batch_local_smoke
```

## 当前已揭示回归指标

| 任务 | 高精度 F1 | 批量零 LLM F1 |
|---|---:|---:|
| 岗位标准 ID | 90.50% | 66.67% |
| 技能标准 ID | 90.11% | 75.14% |
| 场景标准 ID | 90.10% | 80.20% |

这些结果只能作为回归。新规则不得按测试 ID 写特例，也不得继续修改金标追求分数。

## 关键代码

- `src/pipeline/run_end_to_end.py`
- `src/pipeline/jd_structured_main.py`
- `src/pipeline/local_batch_semantic.py`
- `src/acquisition/career_source_adapter.py`
- `src/analytics/`
- `src/discovery/`
- `scripts/run_full_batch_zero_llm.py`
- `scripts/evaluate_main_pipeline_candidate_200.py`

修改后先运行 `python -m unittest discover -s tests -v`。当前应有 107 项通过；只有需要验证多源采集子项目时才单独进入 `jd-source-hub` 运行其测试。
