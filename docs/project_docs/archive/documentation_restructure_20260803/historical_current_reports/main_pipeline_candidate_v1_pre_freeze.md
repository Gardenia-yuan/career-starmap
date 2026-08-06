# JD结构化候选主流程 V1

## 当前定位

该流程已经把岗位V1.4、技能V3.2/V3.3路由、职责V5.3、场景V5.4接到统一结构化JSONL，并可继续调用新岗位发现和既有岗位能力更新模块。当前状态仍是 `candidate_not_production_frozen`，未修改正式字典别名。

## 安全边界

- 默认最多处理3条；超过10条或不限量必须显式传入 `--allow-large-run`；
- 默认拒绝 `evaluation`、`test`、`gold`、`raw-out` 路径作为输入；
- 默认不调用API；API抽取必须显式传入 `--execute-skill-api` 并设置预算；
- 本地仅直接发布明确、非泛化类别的硬技能；方法能力和高歧义词面保留在候选层；
- 小样本下游结果只能证明链路可运行，不能形成新岗位或能力趋势结论。

## 入口

```powershell
.\.venv\Scripts\python.exe -m src.pipeline.jd_structured_main `
  --input <原始JD.csv> `
  --output-dir <输出目录> `
  --max-records 3
```

如需同时验证两个下游入口，可增加：

```text
--run-discovery --run-evolution --target-year 2026
```

## 主要输出

- `structured_jds.jsonl`：岗位、技能、职责、场景及证据；
- `skill_open_review_queue.jsonl`：按预算路由的开放技能复核队列；
- `run_manifest.json`：输入、资产哈希、API状态、记录数和有效性边界；
- `new_job_discovery/`：可选的新岗位候选输出；
- `job_ability_evolution/`：可选的既有岗位能力更新输出。

