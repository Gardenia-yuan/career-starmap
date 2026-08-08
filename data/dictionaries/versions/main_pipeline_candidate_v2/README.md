# Main Pipeline Candidate V2

> 集成日期：2026-08-07；状态：候选主流程，未切换 `production` / `formal`。

本字典包是当前 `engineering_main` 使用的组合资产：

- 岗位：`position_dictionary_v1_6_boundary_gold_aligned.json`，126 项；
- 技能：审核应用版源文件物化后的 `skill/skill_dict.reviewed.json`，折叠同名重复项后 5,897 项；
- 场景：JD 场景完结版 V5.4，49 项；
- 职责：保留 V5.3 兼容字典，但 V2 默认关闭职责抽取。

运行配置为 `config/main_pipeline_candidate_v2.json`。岗位、技能和场景都与已揭示的 FP 仲裁后 200 条回归集存在版本联动，不能把回归结果表述为未知盲测。

技能目录同时保留人工审核 JSON、运行时 CSV/JSON 适配资产和旧 ID 重定向。重新生成时使用：

```powershell
.\.venv\Scripts\python.exe scripts\materialize_reviewed_skill_bundle.py `
  --source 技能字典审核\02_第一轮结果\skill_dictionary_human_editable_final_no_redirects_review_applied.json `
  --base-dir data\dictionaries\versions\main_pipeline_candidate_v1\skill `
  --output-dir data\dictionaries\versions\main_pipeline_candidate_v2\skill
```
