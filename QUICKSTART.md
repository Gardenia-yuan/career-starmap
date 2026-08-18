# 五分钟运行指南

## 1. 阅读

依次阅读：

1. `README.md`
2. `docs/project_docs/current/README.md`
3. `docs/project_docs/current/20_v3.2最终审计展示与对外交付.md`
4. `docs/project_docs/current/02_当前主链代码与运行入口.md`
5. `competition_assets/cases/aidd_case.md`

需要完整理解项目时，不要停在快速指南；按 current README 的 30 分钟、技术、工程和写作四条阅读路径继续。

## 2. 环境

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-extraction.txt
.\.venv\Scripts\python.exe -m pip install -r requirements-test.txt
```

重建图表还需安装`requirements-visualization.txt`。

## 3. 无原始数据最小验证

```powershell
.\.venv\Scripts\python.exe scripts\run_github_smoke.py
```

## 4. 当前相关回归

```powershell
.\.venv\Scripts\python.exe -m pytest `
  tests\test_new_job_discovery.py `
  tests\test_phase5_semantic_enrichment.py `
  tests\test_phase5_5_existing_role_semantic_baseline.py `
  tests\test_phase6_frozen_governance.py `
  tests\test_phase6_1_governance_recalibration.py `
  tests\test_phase6_2_human_review_queue.py `
  tests\test_phase6_3_human_review_validation.py `
  tests\test_phase7_existing_position_dual_channel.py `
  tests\test_p8_competition_evidence.py `
  tests\test_p8_competition_delivery.py `
  tests\test_repository_governance.py -q
```

## 5. 重建当前v3.2最终交付层

```powershell
.\.venv\Scripts\python.exe scripts\finalize_competition_v3_2_community_post_review.py
.\.venv\Scripts\python.exe scripts\build_competition_v3_2_final_handoff.py
.\.venv\Scripts\python.exe scripts\audit_competition_v3_2_final_handoff.py
```

这三步只重建聚合事实、展示材料、handoff、GitHub安全副本和对外上传包；不会重跑或覆盖冻结的2022—2026全量主数据。

## 6. 历史P8基线交付

```powershell
.\.venv\Scripts\python.exe scripts\build_p8_competition_delivery.py
```

P8生成器用于复现历史基线，不是当前v3.2最终交付入口。所有命令均不得调用外部API/LLM、写正式字典或正式图谱；禁止用受限评测数据作为业务输入。
