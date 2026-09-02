# Experiment A–F 比赛解释

## A Duplicate治理

- 为什么做：检验转载/复制是否虚增市场支持
- 比较什么：Raw JD vs duplicate-aware independent unit
- 核心结果：63,417→50,342 单元；230→219 候选；图和排名均改变
- 说明什么：去重是发现统计的必要治理
- 不能说明什么：不能说明去重必然提高某个准确率

## B Novelty修复

- 为什么做：避免标题和职责重复计入岗位新颖性
- 比较什么：Legacy novelty vs SkillNovelty
- 核心结果：Top20 overlap=3；治理分类变化 NOT_COMPUTABLE
- 说明什么：新口径隔离技能新颖性
- 不能说明什么：不能把Agent效果归因于Novelty单项

## C 6D vs 5D

- 为什么做：验证统一5D排序的实际变化
- 比较什么：Legacy 6D vs Unified 5D + QualityFlags
- 核心结果：Spearman=0.348683；AIDD rank 35→38
- 说明什么：分数定义会实质改变优先级
- 不能说明什么：9条人审样本不是完整金标

## D Louvain + Emerging

- 为什么做：检验局部新兴结构增量召回
- 比较什么：Louvain only vs 双通道
- 核心结果：211 + 8；2个Emerging进入高价值治理
- 说明什么：Emerging补到Louvain未覆盖结构
- 不能说明什么：8个候选不是8个新岗位

## E AIDD Strict Replay

- 为什么做：验证历史发现可复现且无未来泄漏
- 比较什么：2022 baseline / 2023 target
- 核心结果：rank 38，score 0.8079，support 40/32
- 说明什么：AIDD信号在严格时间隔离下成立
- 不能说明什么：不等于正式岗位发布

## F Agent反证价值

- 为什么做：检验职责反证是否抑制技能新颖性过度新增
- 比较什么：SkillNovelty-only vs治理+人审
- 核心结果：n=9：9→1，减少8（88.89%）
- 说明什么：样本内过度新增调用显著收敛
- 不能说明什么：88.89%不是准确率、Precision、Recall或总体误报下降
