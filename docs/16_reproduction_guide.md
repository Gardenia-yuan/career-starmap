# 复现指南

## 无数据验证

运行 P8 证据与交付合同测试不需要原始 JD：

```powershell
.\.venv\Scripts\python.exe -m pytest --basetemp=.pytest_tmp_repro `
  tests/test_p8_competition_evidence.py `
  tests/test_p8_competition_delivery.py -q
```

## 重新生成比赛交付

```powershell
.\.venv\Scripts\python.exe scripts/build_p8_competition_delivery.py
```

## 完整发现重放

使用 `scripts/run_discovery_phase0_to4.py`，输入必须为合法本地数据并满足脚本参数。不要将受限评测、blind、holdout 或人工金标作为发现输入。

## Phase 5–7

按 `scripts/run_phase5_candidate_semantic_enrichment.py`、`run_phase5_5_existing_role_semantic_baseline.py`、`run_phase6_1_governance_rule_recalibration.py`、`run_phase6_2_human_review_queue.py`、`run_phase6_3_human_review_validation.py`、`run_phase7_existing_position_dual_channel.py` 的顺序使用。人工工作簿必须通过哈希与合同校验。

任何重放都不得隐式写正式字典或正式图谱。
