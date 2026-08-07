# 源码目录说明

> 更新日期：2026-08-08

`src/` 只有约 0.9 MB 源码。为避免破坏导入关系，本次不做物理归档，而是按运行层和支持层区分。

## 主运行层

| 目录 | 作用 |
|---|---|
| `pipeline/` | V2 JD 结构化、双通道编排、本地 BGE 与技能 V3.3 兼容链 |
| `acquisition/` | normalization-record 离线接入和跨来源交叉验证 |
| `analytics/` | 技能趋势、岗位热度、既有岗位能力演化 |
| `discovery/` | 新岗位发现、碰撞拦截、证据定义和人工复核收口 |

## 支持与维护层

| 目录 | 作用 | 是否直接参与运行 |
|---|---|---|
| `common/` | 字典解析、数据隔离、DeepSeek 客户端 | 是 |
| `preprocessing/` | 技能路由、开放召回、字典维护与跨年预处理 | 部分被主流程调用 |
| `evaluation/` | 回归、金标审计和历史遮罩评估 | 否，仅评测 |
| `visualization/` | 趋势图表 | 否，仅展示 |

## 当前入口

```powershell
# 双通道统一入口
.\.venv\Scripts\python.exe -m src.pipeline.run_end_to_end --help

# 单独 JD 结构化
.\.venv\Scripts\python.exe -m src.pipeline.jd_structured_main --help

# 字典维护计划，默认不发布
.\.venv\Scripts\python.exe -m src.preprocessing.dictionary_build_main

# 评测任务列表，默认不执行
.\.venv\Scripts\python.exe -m src.evaluation.evaluation_main --list
```

当前工程配置是 `main_pipeline_candidate_v2`。岗位使用 V1.6，技能使用审核应用版，场景使用 JD 场景完结版，职责默认关闭。V1 源码兼容入口和字典包仅用于历史复现。
