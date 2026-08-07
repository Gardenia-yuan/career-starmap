# 运行结果目录

> 更新日期：2026-08-08

`outputs/` 仅保存当前需要查看或继续复核的本地结果，除本说明外不提交 Git。

## 当前结构

```text
outputs/current/
├─ full_run_zero_llm_20220807/          # 277,373 条全量零 LLM 主结果
├─ regression/
│  ├─ precision_gold200_llm/            # 200 条高精度通道结果与缓存
│  ├─ batch_local_gold200_bge_v4/       # 最新批量本地 BGE 回归
│  └─ main_pipeline_candidate_v2_evaluation/
├─ multisource/
│  ├─ contract_smoke/
│  └─ end_to_end_bge_smoke/
└─ gold_update_audit/                    # 正式金标更新审计
```

旧 V1、重复 smoke、旧阈值实验和预检结果已迁入被 Git 忽略的 `archive/local_run_history_20260808/`。归档只改善目录结构，不代表这些结果仍是当前口径。

## 当前已验证结果

- 全量零 LLM：277,373 条 JD，外部 API 调用 0；
- 新岗位能力簇：196 个，内部复核后保留 3 个待人工批准岗位候选；
- 2025 完整年度能力动作：新增 25、删除 9、修改 111；
- 正式岗位字典不会被候选流程自动修改。

新运行统一写入 `outputs/runs/<日期_流程_数据_用途>/`，不要直接覆盖 `outputs/current/`。确认结果有效后再人工晋升为 current。
