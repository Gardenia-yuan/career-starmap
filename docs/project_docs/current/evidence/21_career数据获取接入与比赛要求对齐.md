# career 数据获取接入与比赛要求对齐

## 比赛要求对应关系

比赛方案要求完整实现“多源数据采集 → 新岗位发现与定义、既有岗位能力更新 → 能力图谱动态 → 简历解析 → 匹配与差距分析”的闭环；同时要求解决 JD 的时滞、噪声、抄袭和能力幻觉问题，并为岗位变化提供数据源。当前接入解决的是闭环第一段及其证据传递，不宣称已经解决简历与匹配模块。

数据获取相关硬要求包括：

- 多源异构数据清洗与交叉验证；
- JD 时滞、噪声、抄袭/通胀治理；
- 新岗位定义和既有岗位能力更新可追溯到数据源；
- 至少 100 条岗位 JD 与测试用例；
- JD 解析、简历提取、人岗匹配三项准确率均要求达到 90%。

## 审计结论

`career-starmap-agent-jd-data-acquisition` 中真正需要接入的是 `services/jd-source-hub`。该目录实现多源发现、获取、原始对象存储、浅层字段映射、不可变版本、内容哈希、批次、检查点、Outbox 和 Redis Streams 契约。

其顶层 `src/`、`data/dictionaries/`、`outputs/` 和旧报告主要是此前项目副本，不应再次合并进当前主项目，否则会重新引入重复代码、旧字典和旧结果。

## 可行性、有效性与建议

| 能力 | 可行性 | 对比赛的有效性 | 建议 |
|---|---|---|---|
| 公开/授权 JD 采集 | 高，但真实来源需逐站审查 | 构成多源数据入口 | 推荐，默认关闭真实采集 |
| 不可变岗位版本与内容哈希 | 高，已有数据库模型和服务 | 支持变化追踪、技术去重和证据审计 | 推荐正式接入 |
| normalization-record 接口 | 高，字段稳定且不含语义判断 | 可直接衔接现有抽取主流程 | 推荐作为唯一服务交接契约 |
| 跨来源完全相同内容去重 | 高 | 防止转载/复制 JD 放大岗位热度与能力频率 | 推荐立即使用 |
| 同一岗位版本选择 | 高 | 防止旧版和新版在同一截面重复计数 | 默认只用最新版本；版本历史另做变化审计 |
| 近似抄袭与字段冲突 | 主流程适配层已实现保守检测 | 防止复制 JD 放大趋势并暴露异构字段冲突 | 已接入；高风险项进入审核，不自动删除 |
| 语义噪声和来源可信度评分 | 当前服务未实现 | 对比赛创新性很重要 | 后续应在独立 Cleaning/Trust 层实现，不放进采集 Adapter |
| 内部 Cleaning/Extraction/Evolution Agent | 当前只是 Stub | 不能提供真实业务结果 | 不接入，继续使用当前主项目实现 |
| 国内商业招聘平台自动采集 | 授权不确定 | 数据价值高但合规风险高 | 不推荐默认开启，只接正式 API、授权数据或用户合法导出 |
| 海外公开 ATS 种子 | 已有少量可执行 Adapter | 可做系统演示和多源跑通 | 推荐作为受控演示，不代表国内市场覆盖 |

## 当前接线

```text
jd-source-hub
  -> GET /raw-job-versions/{version_id}/normalization-record
  -> 离线 JSON/JSONL 导出
  -> src/acquisition/career_source_adapter.py
       -> 采集契约校验
       -> failed/partial/缺字段进入审核队列
       -> 同一 raw_job_id 选择最新版本
       -> 同公司/岗位/地点下的跨来源精确与近似内容确认
       -> 不同公司复制文本、同公司岗位地点冲突进入审核队列
       -> 保留来源、URL、版本、哈希、发布时间、抓取时间
  -> src/pipeline/jd_structured_main.py --career-source-export
  -> 技能趋势 / 岗位热度
  -> 新岗位发现和定义证据
  -> 既有岗位能力更新证据
```

主流程不会自动启动 `jd-source-hub`，也不会自动访问外部网站。服务部署、来源审批和采集执行仍是独立运维动作。

## 数据路由边界

来源目录中的不同数据类型不能混为 JD：

- `jd`：进入 JD 结构化抽取、趋势、岗位热度、新岗位发现和能力更新；
- `occupation_standard`、`competency_standard`：只作为字典和岗位定义的参考证据，不能计入招聘频率；
- `trend_signal`：进入独立趋势信号层，不能伪装成招聘需求；
- `curriculum`、`certification`、`learning_resource`：留给后续学习路径模块；
- `discovery_index`：只用于发现来源。

## 证据链字段

结构化 JD 现在保留：

- `source_name`、`source_type`、`source_url`；
- `source_raw_job_id`、`source_version_id`、`source_version_number`；
- `identity_hash`、`content_hash`；
- `publish_time`、`fetched_at`；
- `source_provenance`、`source_count`；
- `collection_quality` 与发布时间到采集时间的时滞天数。

新岗位发现和既有岗位能力更新的证据表继续保留来源名称、URL、版本 ID、内容哈希和时间，满足“变化说明及数据源”的要求。

## 当前限制

- 当前只验证了离线导出契约，没有启动数据库、Redis、Celery、MinIO 或真实采集。
- 适配层已支持保守的近似文本确认和复制风险检测，但这不是语义真实性评分；误导性内容、招聘夸大和来源权威度仍需后续 Cleaning/Trust 层。
- 来源多样性已经保留，但尚未改变新岗位评分公式，避免未经评测就改变历史候选排名。
- `source_catalog.yaml` 中大量国内来源仍是 `site_review_required` 或 `authorization_required`，不能表述为已经完成覆盖。
- 比赛要求的简历解析和人岗匹配仍不属于本次接入范围。

## 2026-08-08 交叉验证补强

`src/acquisition/career_source_adapter.py` 现在提供四级防线：

1. 同一 `raw_job_id` 只选择最新不可变版本；
2. 仅当公司、岗位、地点身份一致时，才允许跨来源完全相同内容合并；
3. 身份一致且 SimHash 距离不超过阈值时，作为跨来源近似确认合并，并保留全部来源；
4. 不同公司出现相同正文时标记 `cross_company_copy_risk`，同公司同岗位但地点冲突时标记 `cross_source_location_conflict`，两者均保持分离并进入 `cross_source_review_queue.jsonl`。

因此该子项目能够承担多源获取、版本和来源证据层，主项目能够承担确定性交叉验证和风险排队。但当前全量 27.7 万条数据仍是同一数据集家族的跨年数据，不能据此宣称已完成真实多平台覆盖；需要从 `jd-source-hub` 实际导出至少两个获准来源后，才能形成真实多源统计结论。
