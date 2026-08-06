# ChallengeCup TalentGraph2026

本项目从招聘 JD 构建岗位—技能—职责—场景结构化数据，并在此基础上完成技能趋势、岗位热度、新岗位发现和既有岗位能力更新。

> 状态日期：2026-08-03  
> 当前工程主流程：`main_pipeline_candidate_v1`，已冻结、可继续开发，但尚未切换 production。  
> 当前生产兼容别名：`production` / `formal` 仍为 `v3_frozen`。

## 当前主流程

```text
统一字典构筑与人工治理
  → 原始 JD / career 离线标准导出
  → 岗位、技能、职责、场景结构化抽取与归一化
  → 技能趋势与岗位热度
  → 新岗位发现及治理
  → 既有岗位能力更新
```

核心入口：

- 字典构筑：`python -m src.preprocessing.dictionary_build_main`
- JD 结构化：`python -m src.pipeline.jd_structured_main`
- 评估登记：`python -m src.evaluation.evaluation_main --list`
- 工程冻结校验：`python scripts/freeze_engineering_main_v1.py --verify`

默认安全边界：JD 主流程最多运行 3 条；扩大规模和调用 API 都必须显式授权；测试集、金标和 `raw-out` 默认禁止作为业务推理输入。

## 当前冻结资产

统一字典包位于 `data/dictionaries/versions/main_pipeline_candidate_v1/`：

| 组件 | 当前资产 | 数量 |
|---|---|---:|
| 岗位 | V1.3 字典 + V1.4 边界校准规则 | 123 |
| 技能 | V3.2 上下文策略 + V3.3 实体校验 | 6,676 |
| 职责 | V5.3 reviewed | 213 |
| 场景 | V5.4 second-reviewed | 49 |

## 冻结回归指标

同一 200 条已揭示冻结回归集上的现有结果：

| 指标 | 结果 |
|---|---:|
| 岗位主标签准确率 | 95.00% |
| 岗位主标签或第二合理标签 | 98.50% |
| 技能精确实体 F1 | 77.41% |
| 技能增强标准 ID F1 | 83.02% |
| 技能全量端到端归一 F1 | 80.87% |

该 200 条参与过规则修正，只能作为冻结回归证据，不是未知盲测泛化成绩。场景和职责的后续专项评测已取消，不再列入当前开发计划。

## 目录导航

| 路径 | 作用 |
|---|---|
| `src/pipeline/` | JD 结构化主流程与恢复后的技能 V3.3 链路 |
| `src/preprocessing/` | 字典构筑、技能路由和维护组件 |
| `src/common/` | 字典解析、API 客户端和数据隔离 |
| `data/dictionaries/registry.json` | 字典版本与别名登记 |
| `data/dictionaries/versions/main_pipeline_candidate_v1/` | 工程主流程冻结字典包 |
| `data/evaluation/challenge_cup_2022_2026_200/` | 200 条无标签测试输入 |
| `docs/` | 当前说明、交接文档、证据记录和历史归档 |
| `archive/cleanup_20260803/` | 本轮代码、评估和临时证据归档 |

## 文档入口

- [文档总导航](docs/README.md)
- [当前项目状态](docs/project_docs/current/00_当前项目状态与结论.md)
- [系统架构与端到端数据流](docs/project_docs/current/01_系统架构与端到端数据流.md)
- [非归档目录与文件角色总表](docs/project_docs/current/02_非归档目录与文件角色总表.md)
- [字典谱系与四类字典说明](docs/project_docs/current/03_字典谱系与四类字典说明.md)
- [JD 抽取归一规则、算法与阈值](docs/project_docs/current/04_JD结构化抽取归一规则算法与阈值.md)
- [网页版 AI 接续指南](docs/project_docs/current/11_网页版AI接续指南.md)
- [JD 同学交接说明](docs/handoff/JD结构化解析归一化交接说明.md)

## 快速验证

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -q
.\.venv\Scripts\python.exe scripts\freeze_engineering_main_v1.py --verify
.\.venv\Scripts\python.exe -m src.pipeline.jd_structured_main --help
```

API Key 只允许从环境变量读取，不写入项目文件。`career-starmap-agent-jd-data-acquisition` 是受保护的独立数据采集子项目，本轮仅通过离线契约适配，没有整理或改写其源码。
