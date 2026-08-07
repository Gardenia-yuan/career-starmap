# 评测数据分区

> 更新日期：2026-08-08

| 分区 | 允许用途 |
|---|---|
| `development/` | 开发、错误分析、字典维护和规则测试 |
| `challenge_cup_latest_gold_200_after_fp_arbitration/` | 当前唯一正式 200 条已揭示回归集 |
| `blind/` | 仅保留未来盲测隔离政策；不得放入已揭示旧文件 |

历史 `NEWTEST`、旧无标签 200 条和旧 blind 工作簿已迁至 `archive/evaluation_lineage/`，不得再被称为当前测试集。

当前回归版本为 `challenge_cup_gold_200_official_v20260807_r1`。场景采用仲裁前旧场景金标；岗位和技能 ID 的调整范围记录在该目录 manifest。该集合参与过规则和金标复核，必须标记为已揭示回归集，而不是未知盲测。

主流程默认拒绝路径中含 `gold`、`test`、`evaluation`、`raw-out` 的文件作为业务推理输入。必须先生成只含原始 JD 字段的 inference input，完成推理后再读取金标评分。
