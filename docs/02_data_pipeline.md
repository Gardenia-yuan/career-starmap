# 数据管线、重复治理与时间隔离

JD 原始行保留为证据，但图统计、支持度和企业扩散以 Independent Analysis Unit 计算。duplicate cluster、content hash 和 JD ID 按保守优先级形成独立单元，跨企业转载不会贡献完整的多企业扩散票数。

Experiment A 在同一 2022–2023 输入上比较 Raw JD 与 duplicate-aware：目标窗口从 63,417 条 Raw 单元收敛为 50,342 个独立单元；节点 4,396→4,316，边 32,051→31,665，候选 230→219，证明去重会真实改变支持度、图结构和排名。

strict as-of 视图分为：

- as-of：`year <= target`，用于发现统计和 IDF；
- target：`year == target`，用于目标窗口发现；
- historical baseline：`year < target`，用于已有岗位对照；
- future validation：`year > target`，只能后置验证。

无历史基线时 SkillNovelty 为 null，不允许回退到目标或未来数据。
