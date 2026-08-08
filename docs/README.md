# 职海星图文档导航

> 当前主流程：`main_pipeline_candidate_v2`
> 当前分支：`candidate-main-pipeline-v1`
> 更新日期：2026-08-08

文档分为“当前规范”“验收证据”“历史归档”三层。开发和复现时只应先读当前规范；历史文档不代表当前配置。

## 第一次阅读

建议按以下顺序：

1. [项目根 README](../README.md)
2. [当前项目状态与结论](project_docs/current/00_当前项目状态与结论.md)
3. [系统架构与端到端数据流](project_docs/current/01_系统架构与端到端数据流.md)
4. [双通道端到端跑通指南](project_docs/current/12_双通道端到端跑通指南.md)
5. [GitHub 仓库使用与复现指南](GITHUB_REPOSITORY_GUIDE.md)

## 当前技术规范

| 文档 | 内容 |
|---|---|
| [00 当前状态](project_docs/current/00_当前项目状态与结论.md) | 当前版本、范围、指标、完成项和限制 |
| [01 系统架构](project_docs/current/01_系统架构与端到端数据流.md) | 多源获取到岗位洞察的数据流 |
| [02 文件角色](project_docs/current/02_非归档目录与文件角色总表.md) | 目录和正式入口说明 |
| [03 字典谱系](project_docs/current/03_字典谱系与四类字典说明.md) | 岗位、技能、场景、职责版本关系 |
| [04 抽取规则](project_docs/current/04_JD结构化抽取归一规则算法与阈值.md) | 岗位、技能、场景抽取算法与阈值 |
| [05 字典治理](project_docs/current/05_字典构筑审核与发布流程.md) | 候选进入字典的审核门槛 |
| [06 趋势与能力演化](project_docs/current/06_趋势热度与岗位能力演化.md) | 趋势、热度和新增/删除/修改 |
| [07 新岗位治理](project_docs/current/07_新岗位发现与岗位治理.md) | 候选簇、别名拦截、定义和人工审批 |
| [08 评测口径](project_docs/current/08_评测体系数据隔离与指标口径.md) | 金标隔离、回归与盲测边界 |
| [09 安全运行](project_docs/current/09_运行配置与安全操作手册.md) | API、批量运行和敏感信息要求 |
| [10 缺陷与路线](project_docs/current/10_缺陷遗漏决策与下一步路线.md) | 未完成事项和发布前门槛 |
| [11 AI 接续](project_docs/current/11_网页版AI接续指南.md) | 后续 AI 会话恢复项目上下文 |
| [12 双通道指南](project_docs/current/12_双通道端到端跑通指南.md) | 高精度与批量零 LLM 运行方式 |

## 关键验收证据

| 文档 | 结论 |
|---|---|
| [工程主流程 V1 冻结验收](project_docs/current/evidence/22_工程主流程V1冻结验收报告.md) | 历史 V1 工程冻结基线 |
| [career 数据获取接入](project_docs/current/evidence/21_career数据获取接入与比赛要求对齐.md) | `jd-source-hub` 与主流程交接边界 |
| [岗位洞察与多源交叉验证](project_docs/current/evidence/26_岗位洞察链路完善与多源交叉验证报告.md) | 当前全量、候选岗位和能力更新结果 |
| [jd-source-hub 正式使用审计](project_docs/current/evidence/27_jd-source-hub正式使用审计.md) | 多源底座的可用范围与生产前置条件 |

`project_docs/current/evidence/` 中其余文件是专项验收记录。编号较早的报告可能引用历史 V1/V3/V4/V5 版本，应结合当前状态文档阅读。

## 原始要求和交接

- [比赛要求 PDF](references/XH-202621_多源异构数据驱动岗位和能力图谱构.pdf)
- [JD 结构化解析交接说明](handoff/JD结构化解析归一化交接说明.md)
- [多来源采集服务说明](../career-starmap-agent-jd-data-acquisition/services/jd-source-hub/README.md)

## 历史归档

`project_docs/archive/`、`archive/` 和带有旧版本号的报告只用于追溯，不应覆盖当前配置、字典或结论。历史事实与当前代码冲突时，优先级如下：

1. `config/main_pipeline_candidate_v2.json`
2. `data/dictionaries/versions/main_pipeline_candidate_v2/manifest.json`
3. 当前入口代码与测试
4. `project_docs/current/`
5. `project_docs/current/evidence/`
6. 历史归档

## GitHub 数据边界

Git 仓库只保存源码、配置、字典、受控评测材料、测试和说明文档。以下内容不上传：

- `data/raw/`、`data/processed/`，以及本地归档中的旧 `raw-out`
- `outputs/` 中的运行产物
- `.cache/`、`.venv/`、`tmp/`、`node_modules/`
- 本地交付包和历史全量实验快照
- `.env`、API Key、Cookie、账号或代理配置
