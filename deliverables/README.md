# 本地交付包说明

`deliverables/` 保存可由源码、字典和文档重新生成的本地交接包，不提交 Git，以避免重复文件和大体积附件污染仓库。

GitHub 协作应直接使用：

- `README.md`
- `docs/README.md`
- `docs/project_docs/current/`
- `data/dictionaries/versions/main_pipeline_candidate_v2/`
- `data/evaluation/challenge_cup_latest_gold_200_after_fp_arbitration/`
- `src/`、`scripts/`、`config/` 和 `tests/`

如需重新制作交接包，应从上述正式资产生成，而不是从旧交付目录反向覆盖主项目。
