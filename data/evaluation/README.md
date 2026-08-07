# 评测数据分区

> 更新日期：2026-08-07

| 分区 | 允许用途 |
|---|---|
| `development/` | 开发、错误分析和规则测试 |
| `challenge_cup_2022_2026_200/` | 无标签推理输入；对应金标已揭示 |
| `blind/`、`NEWTEST/` | 历史评测材料，不能仅凭目录名认定仍然盲 |

当前唯一正式 200 条金标位于 `challenge_cup_latest_gold_200_after_fp_arbitration/`，版本为 `challenge_cup_gold_200_official_v20260807_r1`。场景正式口径采用仲裁前旧场景金标；岗位在原仲裁版基础上，对25条预测分歧做匿名 Flash+Pro A/B 复核并逐条检查职责证据，仅修订双模型一致的6条；技能语义不增删，只把51行中的旧/重复ID规范到当前审核字典的唯一标准ID；职责暂不进入主流程。该集合参与过历史校准，必须标记为 `frozen_regression_acceptance_not_unseen_blind`。

主流程默认拒绝路径中含 `gold`、`test`、`evaluation`、`raw-out` 的文件作为业务推理输入。评分前应先从金标生成仅含原始 JD 字段的 inference input，推理结束后再单独读取金标。

现行评估入口：

```powershell
.\.venv\Scripts\python.exe -m src.evaluation.evaluation_main --list
```
