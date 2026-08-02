# Phase 5: 学习路径规划（前三部分）

## 已完成内容

- `LearningPathScheduler`：加载 `data/skills_dependency.toml` 与 `data/learning_resources.toml`，递归展开前置技能、检测依赖环、执行稳定的拓扑排序，并按学习深度生成阶段路径。
- `LearnerProfile`：从 `ResumeData` 和 `SkillGaps` 中构建目标岗位、已有技能、缺失技能、当前等级、优势技能和待学习前置技能。事实字段只来自已验证输入与 TOML。
- `LearningPlanner`：先生成规则路径骨架，再按需调用 Agent 生成画像摘要、学习策略和阶段说明。LLM 输出只能更新描述字段；模型不可用或格式错误时自动回退到规则路径。

## 数据格式

`skills_dependency.toml` 保持已有的 `[prerequisites]` 和 `[clusters]` 结构，是技能学习顺序的唯一事实来源。

`learning_resources.toml` 使用资源目录格式：

```toml
[skills."Python"]
recommended_hours = 18
summary = "技能学习说明"

[[skills."Python".resources]]
title = "资源名称"
type = "文档"
url = "https://example.com"
provider = "资源提供方"
difficulty = "入门"
estimated_hours = 10
```

同一技能下的多个资源是备选材料，路径总时长使用 `recommended_hours`，不会错误地把所有备选资源时长相加。

## 边界

本阶段不包含学习路径 API 和 Streamlit 页面；它们属于 Phase 5 的后两项。服务层已提供 `LearningPlanner.plan_from_gap_analysis()`，后续 API 可直接使用。

## 验证

```powershell
.venv\Scripts\python.exe -m pytest tests\test_learning_planner.py -q
```
