# 数据目录说明

> 更新日期：2026-08-08

`data/` 只保留当前运行、版本治理和受控回归需要的数据。历史输出不再混放在这里。

| 目录 | 作用 | 是否进入主流程 |
|---|---|---|
| `raw/` | 2022—2026 原始招聘数据，本地只读，不提交 Git | 批量通道输入 |
| `samples/` | 小样本与结构化示例，本地使用 | 烟测/教学 |
| `dictionaries/` | 字典 registry、当前 V2 包和完整版本谱系 | 是 |
| `evaluation/development/` | 字典维护与规则开发数据 | 仅开发 |
| `evaluation/challenge_cup_latest_gold_200_after_fp_arbitration/` | 当前唯一 200 条正式回归集 | 仅推理后评分 |
| `evaluation/blind/` | 盲测隔离政策说明，不存放已揭示旧文件 | 否 |

历史 `NEWTEST`、旧无标签 200 条和旧 blind 文件已迁入 `archive/evaluation_lineage/`。原 `data/raw-out/` 已迁入被 Git 忽略的本地归档 `archive/local_data_history_20260808/`。

当前工程主流程使用 `config/main_pipeline_candidate_v2.json` 和 `data/dictionaries/versions/main_pipeline_candidate_v2/`。任何评测文件都不得作为业务推理输入。
