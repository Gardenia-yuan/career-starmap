# 测试目录索引

> 更新日期：2026-08-08

测试文件不按目录搬迁，以避免破坏历史测试中的项目根路径计算。它们按用途分为四组：

## 当前主流程与端到端

- `test_main_pipeline_candidate.py`
- `test_end_to_end_profiles.py`
- `test_career_source_adapter.py`
- `test_job_dynamics.py`

## 新岗位与治理安全

- `test_candidate_guardrails.py`
- `test_new_job_discovery.py`
- `test_internal_role_reviews.py`
- `test_job_governance_plan.py`

## 技能抽取与路由

- `test_skill_extraction_router.py`
- `test_tiered_semantic_extraction.py`
- `test_hybrid_skill_output.py`
- `test_apply_routed_skill_overlays.py`
- `test_export_skill_extraction_queues.py`
- `test_evaluate_routed_full_skill_strategy.py`
- `test_independent_skill_gold.py`

## 字典谱系与历史防泄漏

- `test_dictionary_registry.py`
- `test_dictionary_build_main.py`
- `test_cross_year_preprocessing.py`
- `test_historical_mask_backtest.py`

运行全部主项目测试：

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```
