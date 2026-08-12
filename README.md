# Career Starmap · 职海星图

Career Starmap 从大规模招聘 JD 中发现正在形成的能力结构，再用职责闭环、业务产出、跨企业重复和已有岗位反证，判断它应成为新岗位候选，还是回流为已有岗位能力演化。

> 当前比赛状态：`P8_COMPETITION_DELIVERY_READY`（完成最终验收后由 manifest 确认）  
> 技术主链：P0–P7 PASS，A–F 实验 CLOSED，P8 输入 READY  
> 正式岗位字典 / 技能字典 / 正式图谱自动写入：0 / 0 / 0

## Problem

仅从岗位标题寻找“新职业”容易受到名称包装、技能堆叠和转载招聘信息影响，也会把已有岗位的新工具、新方向误判成新岗位。Career Starmap 先发现能力结构，再验证岗位边界。

## Key Idea

> Career Starmap 不直接从新岗位标题寻找新岗位，而是首先从大规模招聘 JD 中发现正在形成的新能力结构，再通过职责闭环、业务产出、跨企业重复以及已有岗位反证，判断其是否真正形成独立岗位边界；若不能形成新岗位，则继续判断其是否代表已有岗位能力演化。

## Architecture

```text
① 多来源招聘 JD
        ↓
② 可信数据治理
        ↓
③ 技能共现图
        ↓
④ 双通道能力簇发现
        ↓
⑤ 职责证据 + 多智能体反证
        ↓
⑥ 新岗位 / 已有岗位能力演化
```

实现细节中的 P0–P8、Phase 6.1–6.3 仅用于工程追踪，不作为高层故事主线。

## Four Innovations

1. 从“岗位标题发现”转向“能力结构发现”。
2. 使用 Louvain + Emerging-seed 双通道发现全局社区和局部新兴结构。
3. 技能负责高召回发现，职责与业务产出负责岗位边界高精度验证。
4. 将新岗位发现和已有岗位能力演化纳入同一治理出口。

## Main Cases

### AIDD 新岗位候选

- 稳定 ID：`CAND_2023_D7080B349414`
- 2022 基线、2023 目标窗口；2024–2026 不参与发现、排名、IDF 或已有岗位决策
- 排名 38，Discovery Score 0.8079
- 独立支持 40，企业支持 32
- 最近已有岗位：算法工程师
- 状态：`HUMAN_APPROVED_NEW_POSITION_CANDIDATE`
- 发布状态：`NOT_PUBLISHED`

### 编译器 / AI 编译已有岗位能力演化

编译器案例展示 2023–2024 基线与 2025 目标窗口之间的能力变化候选，证明系统不仅发现新岗位，也能识别已有岗位能力变化。相关变化仍需人工批准。

### Supporting Cases

算法工程师和运维工程师的 AbilityUpdateBundle 合并了 TemporalAbilityChange 与 StructuralAbilityChange，当前均为 `HUMAN_PENDING`，系统仅给出 `PARTIAL_ACCEPT_RECOMMENDED`。

## Competition Results

- Raw JD 单元 63,417；duplicate-aware 独立单元 50,342
- Raw / 去重候选：230 / 219
- Louvain / Emerging-seed：211 / 8
- 9 个高价值治理样本中，SkillNovelty-only 的 new-like 调用为 9；最终 NEW 1、UPDATE 3、DIRECTION 3、DEFER 2、REJECT 0
- 该样本的过度新增调用从 9 收敛为 1，减少 88.89%；这不是准确率、Precision 或总体误报率
- v3.0 Section 46 测试追溯 21/21；P8 输入冻结回归 165/165
- 63 个受保护资产 SHA-256 前后一致

## Repository Structure

| 路径 | 用途 |
|---|---|
| `src/` | 数据治理、发现、语义证据、治理与能力演化实现 |
| `scripts/` | P0–P8 可复现入口与审计脚本 |
| `config/` | 冻结配置和治理规则 |
| `tests/` | 单元、合同、追溯与交付测试 |
| `docs/` | 当前项目文档与历史材料索引 |
| `competition_assets/` | SVG/PNG 图表、案例和实验解释 |
| `handoff/` | PPT、视频和答辩交接材料 |
| `deliverables/` | 提供给挑战杯总文档负责人的标准材料源 |
| `outputs/p8_competition_evidence_v1/` | P8 冻结事实输入 |
| `github_export/Career-Starmap/` | 清理后的 GitHub-ready 交接副本 |

## Quick Start

参见 [QUICKSTART.md](QUICKSTART.md)。最小验证：

```powershell
.\.venv\Scripts\python.exe -m pytest --basetemp=.pytest_tmp_delivery `
  tests/test_new_job_discovery.py `
  tests/test_phase7_existing_position_dual_channel.py `
  tests/test_p8_competition_evidence.py -q
```

完整主链需要本地合法 JD 数据；原始招聘数据、受限评测资产和模型缓存不随 GitHub export 发布。

## Human Review and Boundaries

- `PROPOSE_NEW_POSITION` 不等于正式岗位发布。
- AIDD 尚未写入正式岗位字典。
- 两个 AbilityUpdateBundle 仍为 `HUMAN_PENDING`。
- QualityFlags 不进入 5D 总分；它们用于风险披露。
- 外部 LLM/API 调用在 P8 冻结与最终交付生成中均为 0。
- 本仓库是 competition-ready / GitHub-ready，不宣称 production-ready。

## Documentation

- [项目概览](docs/00_project_overview.md)
- [系统架构](docs/01_system_architecture.md)
- [当前状态](docs/14_project_status.md)
- [术语表](docs/glossary.md)
- [AIDD Strict Replay](docs/aidd_strict_replay_explanation.md)
- [项目总材料](deliverables/Career_Starmap_项目总材料_供挑战杯总文档整合.md)
- [团队交接](HANDOFF.md)

## License

当前项目未选择统一开源许可证。GitHub-ready 副本提供 NOTICE 和使用边界说明，但不会擅自授予未确认的开源许可。
