# 文档中心

本目录不再把所有 Markdown 混作“当前文档”。当前知识、设计规范、历史证据和交接材料分别管理。

## 当前完整知识库

请从 [`project_docs/current/README.md`](project_docs/current/README.md) 开始。当前包共 21 篇，覆盖架构、数据、算法、代码、配置、资产、运行、实验、案例、写作、PPT、交接和后续路线。

## 设计规范

根目录 `Career_Starmap_统一主链重构最终方案_v3.0_挑战杯最终执行版.md` 是完整设计规范。它解释目标、公式、Phase 和停止条件；current 包解释实际实现和当前事实。两者不能互相替代。

## 历史文档

`project_docs/archive/` 保存旧 current、阶段报告、旧交接和旧网页材料，只供决策追溯。历史文件中的旧候选 ID、旧评分、旧候选数、旧测试数和未完成状态不得覆盖当前事实。

## 写作与比赛材料

- 大型写作汇编：`../deliverables/Career_Starmap_项目总材料_供挑战杯总文档整合.md`；
- PPT/视频/答辩：`../handoff/`；
- 图和案例：`../competition_assets/`；
- 统一数字：`../competition_fact_sheet.json`。

## 文档更新规则

影响实现或数字的修改应先更新 current，再重建 P8；不要只改生成后的总材料。`documentation_audit.csv` 记录全部 Markdown 当前性。
