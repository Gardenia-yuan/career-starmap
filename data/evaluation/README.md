# 评测数据分区

> 更新日期：2026-08-03

| 分区 | 允许用途 |
|---|---|
| `development/` | 开发、错误分析和规则测试 |
| `challenge_cup_2022_2026_200/` | 无标签推理输入；对应金标已揭示 |
| `blind/`、`NEWTEST/` | 历史评测材料，不能仅凭目录名认定仍然盲 |

最新 200 条融合金标位于 `outputs/019fc022-272b-7ab1-8343-93a3a0265e58/latest_gold_200_v20260802_freeze2/`。它参与过岗位边界校准，必须标记为 `frozen_regression_acceptance_not_unseen_blind`。

主流程默认拒绝路径中含 `gold`、`test`、`evaluation`、`raw-out` 的文件作为业务推理输入。评分前应先从金标生成仅含原始 JD 字段的 inference input，推理结束后再单独读取金标。

现行评估入口：

```powershell
.\.venv\Scripts\python.exe -m src.evaluation.evaluation_main --list
```
