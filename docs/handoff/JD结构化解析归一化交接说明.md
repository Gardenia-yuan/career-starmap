# JD 结构化解析与归一化交接说明

## 你接手的范围

继续开发“原始 JD → 岗位/技能/职责/场景结构化 JSONL”的工程主流程，重点提高岗位和技能在未知 JD 上的实体抽取与标准归一能力。

不需要接手：全量趋势跑批、新岗位治理、历史实验清理、场景与职责专项评测。下游模块只需保持现有输出兼容。

注意：冻结 V1 的 `run_manifest.json` 仍会显示当时的 `deferred_last`，这是为保持冻结哈希而保留的历史字段。当前取消决定记录在 `config/project_scope_20260803.json`。

## 当前版本

- 工程主流程：`main_pipeline_candidate_v1`
- 工程别名：`engineering_main`
- 生产兼容别名：`production/formal=v3_frozen`，不要修改
- 主配置：`config/main_pipeline_candidate_v1.json`
- 主字典：`data/dictionaries/versions/main_pipeline_candidate_v1/`

## 从这里开始

1. 阅读 `docs/project_docs/current/00_当前项目状态与结论.md`；
2. 阅读 `docs/project_docs/current/04_JD结构化抽取归一规则算法与阈值.md`；
3. 运行 `python -m src.pipeline.jd_structured_main --help`；
4. 运行交接包内测试；
5. 只用 3 条非金标输入完成一次无 API 跑通；
6. 再决定要修改岗位边界、技能抽取还是标准归一。

## 最小命令

```powershell
python -m src.pipeline.jd_structured_main `
  --input samples/jd_smoke_3.jsonl `
  --output-dir outputs/smoke `
  --max-records 3 `
  --disable-position-seed
```

`--disable-position-seed` 用来检查新 JD 的真实实时链路，避免误用 200 条冻结语义种子。

## 当前指标

200 条已揭示冻结回归集：岗位主标签 95.00%，岗位主或第二合理标签 98.50%；技能精确实体 F1 77.41%，增强标准 ID F1 83.02%，端到端归一 F1 80.87%。

这些指标用于回归，不可作为未知泛化成绩。你的新改动必须先保持冻结回归不显著退化，再用独立未知小样本验证。

## 关键代码

- `src/pipeline/jd_structured_main.py`
- `src/pipeline/run_restored_skill_v33.py`
- `src/pipeline/restored_skill_v33/`
- `src/preprocessing/skill_extraction_router.py`
- `src/preprocessing/open_skill_recall.py`
- `src/preprocessing/tiered_semantic_extraction.py`
- `src/preprocessing/run_routed_open_skill_pipeline.py`
- `src/preprocessing/hybrid_skill_output.py`
- `src/common/deepseek_client.py`
- `src/common/data_isolation.py`
- `src/acquisition/career_source_adapter.py`
- `scripts/evaluate_main_pipeline_candidate_200.py`

## 测试数据规则

- `test_data/unlabeled/`：可以作为纯推理输入；
- `test_data/gold/`：只在推理完成后评分，不能传入主流程；
- `test_data/regression_evidence/`：保存既有预测和指标；
- 200 条不是盲测；
- 新规则不得直接读取金标或按测试 ID 写特例。

## 推荐开发顺序

1. 补充 3—10 条全新 JD 无 API 跑通集；
2. 定位岗位 pending、宽泛回退和职责边界错误；
3. 定位技能 FP/FN、边界和错误标准 ID；
4. 把规则写成通用特征并增加单元测试；
5. 运行 93 项现行测试；
6. 仅在需要时执行冻结 200 条回归；
7. 用未参与开发的新样本做一次性验收。

## 不要做

- 不要把冻结语义种子表现写成实时 API 能力；
- 不要为了提高分数删除 OOV 实体；
- 不要直接扩大到全量数据；
- 不要默认调用 API；
- 不要修改 production/formal；
- 不要重新启用已归档 V4/V5.1/V5.2 入口。
