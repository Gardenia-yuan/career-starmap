# 系统架构与统一主链

## 六模块

1. 多来源招聘 JD：保存来源、版本、原始证据和时间字段。
2. 可信数据治理：重复簇、独立分析单元、来源集中风险和 strict as-of 视图。
3. 技能共现图：以独立 JD 为统计单元构建技能节点与共现边。
4. 双通道能力簇发现：Louvain 识别全局社区，Emerging-seed 捕捉被大社区淹没的局部新兴结构。
5. 职责证据与多智能体反证：补充职责、产出、场景和已有岗位对照，不使用简单投票代替证据。
6. 统一治理出口：NEW、UPDATE、DIRECTION、DEFER、REJECT，以及已有岗位双通道 AbilityUpdateBundle。

## 数据方向

发现层只使用 `year <= target`；历史岗位基线只使用 `year < target`。未来数据不影响历史 Candidate Generation、Ranking、IDF 或 Existing Role Decision。

## 分数和风险

统一 5D Discovery Score 包括 Demand、Emergence、Cohesion、SkillNovelty、MarketDiffusion。QualityFlags 与总分分离，避免风险标记被折算后消失。

## 决策边界

发现分数决定“值得审查的能力结构”，不直接决定正式岗位。治理需要职责闭环、业务产出、跨企业边界重复和已有岗位覆盖；最终正式发布必须经过另行人工批准与 registry 流程，本项目未实现 production publisher。
