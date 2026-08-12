# 运行脚本分层

## 当前主链

按顺序使用：

1. `run_discovery_phase0_to4.py`
2. `run_phase5_candidate_semantic_enrichment.py`
3. `run_phase5_5_existing_role_semantic_baseline.py`
4. `run_phase6_1_governance_rule_recalibration.py`
5. `run_phase6_2_human_review_queue.py`
6. `run_phase6_3_human_review_validation.py`
7. `run_phase7_existing_position_dual_channel.py`
8. `run_p8_competition_evidence.py`
9. `build_p8_competition_delivery.py`

`run_github_smoke.py`用于无原始数据的最小验证。

## 当前治理旁路

`audit_jd_near_duplicates.py`、`audit_title_inflation.py`、`audit_temporal_emergence.py`和T01—T26案例/证据构建脚本保留用于复现比赛证据，但不是v3.0阶段入口。

## 历史脚本

旧字典自举、旧DeepSeek裁决、旧200条评估、旧清理脚本已移至`archive/repository_governance_20260812/legacy_scripts/`。需要历史重放时从归档中明确调用，不要将其恢复为根目录主入口。
