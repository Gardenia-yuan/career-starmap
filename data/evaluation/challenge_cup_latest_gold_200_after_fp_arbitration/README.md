# 唯一正式 200 条冻结回归集（r1）

本目录保存 `ChallengeCup_latest_gold_200_after_FP_arbitration.xlsx` 及两份派生 JSONL：

- `ChallengeCup_latest_gold_200_after_FP_arbitration.jsonl`：完整金标，仅供评测；
- `ChallengeCup_latest_gold_200_inference_only.jsonl`：仅含 JD 输入字段，不含任何金标，可交给抽取主流程。

两份派生文件均来自工作簿“统一金标200”工作表，共 200 个唯一测试 ID。该集合已经参与历史校准，只能用于冻结回归和集成验收，不是未知盲测。

正式金标口径：

- 岗位：FP 仲裁后岗位金标；对25条预测分歧做匿名 Flash+Pro A/B 证据复核，仅修订双方一致且经职责证据核查的6条；
- 技能：FP 仲裁后技能语义不增删，按当前审核字典的 active redirects 将51行、57个旧/重复ID统一为唯一规范ID；
- 场景：仲裁前旧场景金标，共 191 个标准场景 ID 出现；
- 职责：仅保留原始文本，暂不进入主流程。

2026-08-07 已将仲裁前旧场景金标、岗位证据复核结果和技能规范ID直接写回工作簿及完整金标 JSONL，正式版本为 `challenge_cup_gold_200_official_v20260807_r1`。主评测无需再通过额外金标参数拼接。

主流程默认会阻止 `evaluation` 路径作为业务输入；受控回归时必须显式传入 `--allow-restricted-input`。评测入口：

```powershell
.\.venv\Scripts\python.exe scripts\evaluate_main_pipeline_candidate_200.py preflight `
  --config config\main_pipeline_candidate_v2.json `
  --output-dir outputs\main_pipeline_candidate_v2_preflight
```
