# Career Starmap · 职海星图

从多来源招聘 JD 构建岗位—技能—场景结构化数据，并进一步分析技能趋势、岗位热度、新岗位候选和既有岗位能力变化。

> 当前分支：`candidate-main-pipeline-v1`
> 当前工程主流程：`main_pipeline_candidate_v2`
> 状态：工程候选版本，尚未切换 `production` / `formal` 别名
> 更新日期：2026-08-08

## 项目范围

当前仓库已经跑通用户负责的数据链路：

```text
多来源 JD / 合法离线数据集
  → 来源、版本和原始证据保存
  → 岗位、技能、场景结构化解析
  → 技能趋势与岗位热度
  → 新岗位能力簇发现
  → 岗位别名硬拦截、证据定义与人工审核
  → 既有岗位能力新增、删除、修改候选
```

职责抽取默认不进入 V2 主流程；简历解析、人岗匹配和前端图谱属于其他工作流，不在当前链路的完成范围内。

## 两条抽取通道

| 通道 | 用途 | 方法 | 外部 LLM |
|---|---|---|---|
| `precision` | 200 条回归集和小样本高精度解析 | 关键词 + 本地 BGE + DeepSeek Flash + Pro | 显式启用 |
| `batch-local` | 数十万 JD 批量处理 | 确定性规则 + 词典 + 本地 BGE + 证据门控 | 不调用 |

批量通道不会因为缺少 LLM 而停止；本地 BGE 仅召回候选，发布仍需分数、间隔和原文证据门槛。

## 当前资产

| 组件 | 版本 | 数量 |
|---|---|---:|
| 岗位 | V1.6 boundary-gold-aligned | 126 |
| 技能 | 人工审核应用版 + V3.2 上下文策略 | 5,897 |
| 场景 | JD 场景完结版 V5.4 | 49 |
| 职责 | V5.3 兼容资产，默认关闭 | 213 |
| 正式回归集 | Challenge Cup 200 条 | 200 |

主要配置位于 [config/main_pipeline_candidate_v2.json](config/main_pipeline_candidate_v2.json)，字典包位于 [data/dictionaries/versions/main_pipeline_candidate_v2](data/dictionaries/versions/main_pipeline_candidate_v2)。

## 当前评估结果

以下结果来自已经揭示并用于回归的 200 条集合，不是未知盲测：

| 任务 | Precision | Recall | F1 |
|---|---:|---:|---:|
| 岗位标准 ID（高精度通道） | 90.50% | 90.50% | 90.50% |
| 技能标准 ID（高精度通道） | 85.96% | 94.68% | 90.11% |
| 场景标准 ID（仲裁前旧场景金标） | 89.64% | 90.58% | 90.10% |
| 岗位标准 ID（批量零 LLM） | 81.30% | 56.50% | 66.67% |
| 技能标准 ID（批量零 LLM） | 79.77% | 71.02% | 75.14% |
| 场景标准 ID（批量零 LLM） | 75.23% | 85.86% | 80.20% |

高精度和批量通道面向不同成本目标，不能混用指标。正式发布前仍需要独立未见样本盲测。

## 全量运行摘要

- 2022—2026 共处理 277,373 条 JD。
- 全量运行外部 API 调用为 0，本地 BGE 正常启用。
- 196 个输出是能力簇候选，不是 196 个正式新岗位。
- 岗位字典的 1,104 个标准名/别名在候选入口执行硬拦截。
- 内部复核后保留 3 个待人工批准候选：数字孪生工程师、具身智能算法工程师、AIDD 算法工程师/科学家。
- 2025 完整年度形成 25 条新增、9 条删除、111 条修改候选；均需人工审核。

巨型运行产物不提交 Git，摘要和重算方式见 [outputs/README.md](outputs/README.md)。

## 多来源采集

[jd-source-hub](career-starmap-agent-jd-data-acquisition/services/jd-source-hub) 提供 Greenhouse、Lever、Ashby、本地上传以及趋势信号采集，支持不可变版本、原始对象存储、批次、检查点、Outbox 和 Redis Streams。

它当前适合作为受控离线或内网采集层，不能直接暴露到公网生产环境：生产部署仍需 API 鉴权、TLS、非默认密钥、备份、高可用、监控和逐来源授权。BOSS 适配器默认关闭，不绕过登录、验证码或访问限制。

## 快速开始

### 1. 安装批量通道依赖

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-extraction.txt
```

### 2. 零 LLM 小样本端到端

运行前需在本地准备 `data/raw/人工智能招聘大数据2022.csv` 至 `2026.csv`；原始数据不提交 Git。

```powershell
.\.venv\Scripts\python.exe -m src.pipeline.run_end_to_end `
  --profile batch-local `
  --output-dir outputs\runs\end_to_end_batch_smoke
```

### 3. 高精度通道

高精度通道会产生外部模型调用和费用，必须在环境变量中配置 `DEEPSEEK_API_KEY`：

```powershell
.\.venv\Scripts\python.exe -m src.pipeline.run_end_to_end `
  --profile precision `
  --max-records 1 `
  --output-dir outputs\runs\end_to_end_precision_smoke
```

### 4. 运行测试

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

当前主项目 107 项测试通过。`jd-source-hub` 的离线测试为 133 项通过、2 项 live 测试未执行；其生产化状态见文档说明。

## 仓库结构

| 路径 | 作用 |
|---|---|
| `src/pipeline/` | JD 结构化与双通道编排 |
| `src/acquisition/` | 多来源离线导出适配与交叉验证 |
| `src/analytics/` | 趋势、热度和岗位能力演化 |
| `src/discovery/` | 新岗位发现、定义与治理 |
| `src/preprocessing/` | 主流程直接依赖的技能路由与标准化 |
| `tools/` | 评测、字典维护和可视化（不进入运行时） |
| `archive/source_workflows/` | 已停用、仅用于追溯的历史编排 |
| `data/dictionaries/` | 版本化岗位、技能、场景和职责字典 |
| `data/evaluation/` | 受控回归集与评估说明 |
| `career-starmap-agent-jd-data-acquisition/` | 独立多来源采集子项目 |
| `docs/` | 当前文档、验收证据和历史归档 |
| `tests/` | 主流程单元和契约测试 |

## 文档入口

- [文档总导航](docs/README.md)
- [当前项目状态](docs/project_docs/current/00_当前项目状态与结论.md)
- [系统架构与数据流](docs/project_docs/current/01_系统架构与端到端数据流.md)
- [双通道运行指南](docs/project_docs/current/12_双通道端到端跑通指南.md)
- [岗位洞察与多源交叉验证报告](docs/project_docs/current/evidence/26_岗位洞察链路完善与多源交叉验证报告.md)
- [jd-source-hub 正式使用审计](docs/project_docs/current/evidence/27_jd-source-hub正式使用审计.md)
- [GitHub 仓库使用与复现指南](docs/GITHUB_REPOSITORY_GUIDE.md)

## 数据与安全边界

- 不提交原始招聘数据、模型缓存、运行输出、API Key、Cookie 或账号信息。
- `.env` 永远只保存在本地；仓库仅保留 `.env.example`。
- 评测集、金标和 `raw-out` 默认禁止作为业务推理输入。
- 新岗位和能力变化只生成候选，不能自动写入正式字典。
- 真实采集必须满足来源授权、robots.txt、服务条款和适用法律。

详细限制与待办见 [当前项目状态](docs/project_docs/current/00_当前项目状态与结论.md)。
