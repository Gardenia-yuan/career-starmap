# Career Starmap 项目概览

Career Starmap 解决的是“招聘市场中新的能力结构何时真正形成岗位边界，以及未形成新岗位的能力变化如何回流已有岗位”的问题。

传统标题驱动方法容易把名称包装、工具组合和转载 JD 当作新岗位。项目因此从能力结构出发：先在 duplicate-aware 的招聘 JD 上建立技能共现图，通过 Louvain 和 Emerging-seed 发现能力簇，再补充职责、业务产出和应用场景证据，由 Novelty Advocate、Existing Falsifier、Evidence Auditor 和人工审核共同约束岗位结论。

六模块统一主线：

```text
多来源招聘 JD → 可信数据治理 → 技能共现图 → 双通道能力簇发现
→ 职责证据 + 多智能体反证 → 新岗位 / 已有岗位能力演化
```

系统将“新岗位发现”和“已有岗位能力演化”统一起来：证据支持独立职责闭环的进入新岗位候选；已有岗位可覆盖的能力簇进入 UPDATE 或 DIRECTION；证据不足的 DEFER；不成立的 REJECT。

AIDD 是当前唯一人工确认的新岗位候选资产，主键为 `CAND_2023_D7080B349414`，但仍为 `NOT_PUBLISHED`。编译器 / AI 编译是已有岗位能力演化主案例。算法工程师和运维工程师是双通道回流 supporting cases，其 AbilityUpdateBundle 仍为 `HUMAN_PENDING`。

当前技术主链已完成 P0–P7、Experiment A–F 和 P8 冻结输入。本系统不会自动写正式岗位字典、正式技能字典或正式知识图谱。
