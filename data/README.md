# 数据目录说明

> 更新日期：2026-08-03

| 目录 | 当前作用 |
|---|---|
| `raw/` | 原始招聘数据，只读；不要纳入普通交接包 |
| `processed/` | 历史全量结构化结果与回测快照 |
| `dictionaries/` | 唯一字典版本库和 registry |
| `evaluation/development/` | 允许开发使用的旧开发集 |
| `evaluation/challenge_cup_2022_2026_200/` | 200 条无标签测试输入 |
| `evaluation/blind/`、`evaluation/NEWTEST/` | 历史评测材料；使用前先确认是否已揭示 |
| `raw-out/` | 历史实验来源与产物，已经整理归档，不是现行入口 |

JD 工程主流程使用 `data/dictionaries/versions/main_pipeline_candidate_v1/`。200 条最新金标目前保存在带审计 UUID 的 `outputs/.../latest_gold_200_v20260802_freeze2/` 中，属于已揭示冻结回归集，不是未知盲测。

数据与评估口径见 `docs/project_docs/current/03_数据字典与评估口径.md`。
