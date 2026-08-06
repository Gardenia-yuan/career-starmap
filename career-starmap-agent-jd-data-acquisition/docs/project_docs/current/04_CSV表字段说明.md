# CSV 表字段说明

> 更新日期：2026-07-19  
> 用途：解释当前项目中主要 CSV 文件的每一列含义。  
> 口径：当前正式结果为 `data/processed/cross_year_2022_2026_final/` 与 `outputs/full_2022_2026/`；文中 `full_2026` 长表章节仅作为旧单窗口字段参考。

## 1. 先理解几类表

项目里的 CSV 大致分成五类：

| 类别 | 位置 | 作用 |
|---|---|---|
| 原始/结构化输入表 | `archive/source_deliveries/legacy_2026/`、`data/raw/` | 保存招聘 JD 原始字段或已经抽取好的结构化字段 |
| 预处理中间表 | `data/processed/*/` | 把一条 JD 拆成岗位表、技能长表、职责长表、场景长表 |
| 技能趋势结果表 | `outputs/*/skill_trends/` | 统计技能和技能组合的年度出现次数、渗透率、增长等 |
| 岗位热度结果表 | `outputs/*/job_heat/` | 统计标准岗位热度、覆盖企业/城市、相对热度分 |
| 新岗位发现结果表 | `outputs/*/new_job_discovery/` | 保存能力簇、候选新岗位、证据、人工审核队列 |
| 岗位能力演化结果表 | `outputs/*/job_evolution/` | 保存岗位能力画像、变化明细、替代候选和证据 |

`full_2022_2026` 是当前正式结果；`sample_2022_2026` 是小样本开发和回归测试结果；`full_2026` 是保留的旧单窗口产物。

## 2. 原始输入表

### 2.1 `archive/source_deliveries/legacy_2026/人工智能招聘大数据2026_能力图谱.csv`

这是早期 2026 单窗口结构化输入表。它仍是重要的历史输入和评测资源，但当前正式全量流程已经转向 `data/raw/` 中的 2022—2026 原始 CSV，并使用第三版冻结字典统一重跑。

| 列名 | 含义 |
|---|---|
| `人工智能关键词` | 原始数据中标记该 JD 关联的 AI 关键词或方向。 |
| `企业名称` | 发布招聘的企业名称。 |
| `招聘岗位` | 原始岗位标题。 |
| `标准化岗位` | 上游或前序处理给出的标准岗位名，后续还会被项目岗位字典重新匹配。 |
| `position_type` | 岗位类型或岗位族，例如算法、产品、研发等。 |
| `工作城市` | 招聘工作城市。 |
| `工作区域` | 城市内区域或区县。 |
| `最低月薪` | 月薪下限，通常是数值。 |
| `最高月薪` | 月薪上限，通常是数值。 |
| `平均月薪` | 月薪均值或预处理得到的薪资中位值。 |
| `职位描述` | 原始职位描述文本。 |
| `清洗后职位描述` | 去噪、合并、清洗后的职位描述，后续证据抽取主要看它。 |
| `提取技能` | 已从 JD 中抽取出的技能列表，通常用逗号分隔。 |
| `技能级别` | 对应技能熟练度，例如 familiar、proficient、expert 等。 |
| `技能分类` | 技能所属类别，例如编程语言、数据库、AI 算法等。 |
| `技术分层` | 技能所属技术层，例如 language、framework、ai、cloud 等。 |
| `学历要求` | 原始学历要求。 |
| `要求经验` | 原始工作经验要求。 |
| `招聘人数` | 招聘人数。 |
| `招聘类别` | 行业或招聘类别。 |
| `初级分类` | 更粗粒度的岗位或行业分类。 |
| `工作地点` | 原始工作地点文本，可能包含城市和区域。 |
| `招聘发布年份` | 招聘发布年份。当前主输入基本为 2026。 |
| `data_source` | 数据来源平台或来源编号。 |
| `data_quality` | 数据质量标签，例如 complete、noise、short_jd。 |
| `matching_support` | 上游匹配或抽取的辅助说明，技能证据不足时可能作为补充证据。 |

### 2.2 `data/evaluation/development/legacy_2026_150.csv`

这是 150 条人工标注评测集。它前半部分和原始 JD 字段类似，后半部分是人工标注答案。

| 列名 | 含义 |
|---|---|
| `人工智能关键词` | JD 的 AI 关键词或方向。 |
| `企业名称` | 企业名称。 |
| `招聘岗位` | 原始岗位标题。 |
| `工作城市` | 工作城市。 |
| `工作区域` | 工作区域。 |
| `最低月薪` | 月薪下限。 |
| `最高月薪` | 月薪上限。 |
| `职位描述` | 原始职位描述。 |
| `学历要求` | 原始学历要求。 |
| `要求经验` | 原始经验要求。 |
| `招聘人数` | 招聘人数。 |
| `招聘类别` | 行业或招聘类别。 |
| `初级分类` | 粗分类。 |
| `公司地点` | 公司所在地。 |
| `工作地点` | 工作地点文本。 |
| `招聘发布日期` | 招聘开始日期。 |
| `招聘结束日期` | 招聘结束日期。 |
| `招聘发布年份` | 发布年份。 |
| `招聘结束年份` | 结束年份。 |
| `来源` | 原始来源。 |
| `data_source` | 数据平台或来源编号。 |
| `record_hash` | 记录哈希，用来唯一识别或去重。 |
| `平均月薪` | 平均月薪。 |
| `清洗后职位描述` | 清洗后的职位描述。 |
| `标准化岗位` | 自动或上游生成的标准岗位。 |
| `提取技能` | 自动抽取技能。 |
| `技能级别` | 自动抽取技能级别。 |
| `技能分类` | 自动抽取技能类别。 |
| `技术分层` | 自动抽取技术层级。 |
| `position_type` | 自动岗位类型。 |
| `data_quality` | 自动数据质量标签。 |
| `matching_support` | 自动匹配辅助证据。 |
| `标注岗位类别` | 人工标注的岗位类别，用来评估 `position_type`。 |
| `标注技能标签` | 人工标注的技能集合，用来评估技能抽取。 |
| `标注薪资等级` | 人工标注薪资等级。当前质量报告未重点使用。 |
| `标注经验要求` | 人工标注经验要求。当前质量报告未重点使用。 |
| `标注数据质量` | 人工标注数据质量，用来评估 `data_quality`。 |

### 2.3 `data/raw/人工智能招聘大数据2020.csv` 到 `data/raw/人工智能招聘大数据2026.csv`

这些是尚未接入当前验收主流程的跨年原始数据。列结构基本一致。

| 列名 | 含义 |
|---|---|
| `人工智能关键词` | 原始 AI 关键词。 |
| `企业名称` | 企业名称。 |
| `招聘岗位` | 原始岗位标题。 |
| `工作城市` | 工作城市。 |
| `工作区域` | 工作区域。 |
| `最低月薪` | 月薪下限。 |
| `最高月薪` | 月薪上限。 |
| `职位描述` | 原始职位描述。 |
| `学历要求` | 原始学历要求。 |
| `要求经验` | 原始经验要求。 |
| `招聘人数` | 招聘人数。 |
| `招聘类别` | 行业或招聘类别。 |
| `初级分类` | 粗分类。 |
| `公司地点` | 公司所在地。 |
| `工作地点` | 工作地点文本。 |
| `招聘发布日期` | 招聘发布日期。 |
| `招聘结束日期` | 招聘结束日期。 |
| `招聘发布年份` | 发布年份。 |
| `招聘结束年份` | 结束年份。 |
| `来源` | 原始数据来源。 |
| 空表头尾列 | 2020、2021、2025 文件存在一个空表头尾列，应在跨年清洗时删除。 |

## 3. 预处理中间表

当前正式跨年主数据是：

```text
data/processed/cross_year_2022_2026_final/normalized_jds_2020_2026.jsonl
```

它是 JSONL，不是 CSV；每一行是一条统一 JD。字段包括 `jd_id`、`year`、`raw_job_title`、`standard_job_id`、`standard_job_name`、`job_is_pending`、`company`、`city`、`cleaned_description`、`normalized_skills`、`normalized_responsibilities`、`normalized_scenarios`、`review_priority` 等。正式算法直接读取这个统一 JSONL。

下面的 `full_2026` CSV 长表是旧单窗口预处理导出的审计辅助表，字段仍有参考价值，但不代表当前正式全量主输入。

### 3.1 `data/processed/full_2026/normalized_job_records.csv`

一行是一条 JD 的岗位级摘要。

| 列名 | 含义 |
|---|---|
| `jd_id` | 项目生成的 JD 唯一编号。 |
| `year` | 年份。 |
| `raw_job_title` | 原始岗位标题。 |
| `standard_job_id` | 标准岗位 ID，由标准岗位名稳定生成。 |
| `standard_job_name` | 标准岗位名。 |
| `company` | 企业名称。 |
| `city` | 工作城市。 |
| `skill_count` | 该 JD 识别出的去重技能数量。 |
| `responsibility_count` | 该 JD 识别出的去重职责数量。 |

### 3.2 `data/processed/full_2026/normalized_skill_occurrences.csv`

一行是一条 “JD - 技能” 关系。若一条 JD 有 5 个技能，就会有 5 行。

| 列名 | 含义 |
|---|---|
| `jd_id` | JD 唯一编号。 |
| `year` | 年份。 |
| `raw_job_title` | 原始岗位标题。 |
| `standard_job_id` | 标准岗位 ID。 |
| `standard_job_name` | 标准岗位名。 |
| `company` | 企业名称。 |
| `city` | 工作城市。 |
| `raw_skill` | 原始抽取技能名。 |
| `skill_id` | 标准技能 ID。 |
| `standard_name` | 标准技能名。 |
| `category` | 技能类别。 |
| `parent_skill` | 技能上级层级或技术层。 |
| `skill_level` | 技能熟练度。 |
| `evidence` | 支撑该技能识别的 JD 文本片段。 |
| `confidence` | 技能识别置信度。 |

### 3.3 `data/processed/full_2026/normalized_responsibility_occurrences.csv`

一行是一条 “JD - 职责” 关系。

| 列名 | 含义 |
|---|---|
| `jd_id` | JD 唯一编号。 |
| `year` | 年份。 |
| `raw_job_title` | 原始岗位标题。 |
| `standard_job_id` | 标准岗位 ID。 |
| `standard_job_name` | 标准岗位名。 |
| `company` | 企业名称。 |
| `city` | 工作城市。 |
| `raw_responsibility` | 原始匹配到的职责文本或关键词。 |
| `responsibility_id` | 标准职责 ID。 |
| `standard_name` | 标准职责名称。 |
| `evidence` | 支撑该职责识别的 JD 片段。 |
| `confidence` | 职责识别置信度。 |

### 3.4 `data/processed/full_2026/normalized_scenario_occurrences.csv`

一行是一条 “JD - 应用场景” 关系。

| 列名 | 含义 |
|---|---|
| `jd_id` | JD 唯一编号。 |
| `year` | 年份。 |
| `raw_job_title` | 原始岗位标题。 |
| `standard_job_id` | 标准岗位 ID。 |
| `standard_job_name` | 标准岗位名。 |
| `company` | 企业名称。 |
| `city` | 工作城市。 |
| `raw_scenario` | 原始匹配到的应用场景文本或关键词。 |
| `scenario_id` | 标准场景 ID。 |
| `standard_name` | 标准场景名称。 |
| `evidence` | 支撑该场景识别的 JD 片段。 |
| `confidence` | 场景识别置信度。 |

### 3.5 `data/processed/sample_2022_2026/normalized_job_records.csv`

小样本岗位级摘要。它比 `full_2026` 多了学历、经验和岗位归一化状态字段，但没有企业、城市字段。

| 列名 | 含义 |
|---|---|
| `jd_id` | 小样本 JD 唯一编号。 |
| `year` | 年份。 |
| `raw_job_title` | 原始岗位标题。 |
| `standard_job_id` | 标准岗位 ID。 |
| `standard_job_name` | 标准岗位名。 |
| `job_family` | 岗位族或岗位大类。 |
| `job_normalization_confidence` | 岗位归一化置信度。 |
| `job_is_pending` | 岗位是否仍待人工归一化。 |
| `normalized_min_education` | 归一化后的最低学历要求。 |
| `education_level` | 学历等级数值或等级编码。 |
| `min_years` | 经验年限下限。 |
| `max_years` | 经验年限上限。 |
| `experience_type` | 经验要求类型，例如不限、应届、若干年经验等。 |

### 3.6 小样本技能/职责/场景长表

以下三个文件与 `full_2026` 的长表思想相同，但多了小样本特有字段：

- `data/processed/sample_2022_2026/normalized_skill_occurrences.csv`
- `data/processed/sample_2022_2026/normalized_responsibility_occurrences.csv`
- `data/processed/sample_2022_2026/normalized_scenario_occurrences.csv`

共同字段：

| 列名 | 含义 |
|---|---|
| `jd_id` | 小样本 JD 唯一编号。 |
| `year` | 年份。 |
| `raw_job_title` | 原始岗位标题。 |
| `standard_job_id` | 标准岗位 ID。 |
| `standard_job_name` | 标准岗位名。 |
| `job_family` | 岗位族。 |
| `evidence` | 识别该技能/职责/场景的证据文本。 |
| `confidence` | 识别置信度。 |
| `is_pending` | 是否待人工确认。 |

技能表额外字段：

| 列名 | 含义 |
|---|---|
| `raw_skill` | 原始技能名。 |
| `skill_id` | 标准技能 ID。 |
| `standard_name` | 标准技能名。 |
| `category` | 技能类别。 |
| `parent_skill` | 上级技能或技术层。 |
| `source_type` | 技能来源类型，例如 required 等。 |

职责表额外字段：

| 列名 | 含义 |
|---|---|
| `raw_responsibility` | 原始职责文本。 |
| `responsibility_id` | 标准职责 ID。 |
| `standard_name` | 标准职责名称。 |

场景表额外字段：

| 列名 | 含义 |
|---|---|
| `raw_scenario` | 原始场景文本。 |
| `scenario_id` | 标准场景 ID。 |
| `standard_name` | 标准场景名称。 |

## 4. 技能趋势结果表

这些文件在 `outputs/full_2022_2026/skill_trends/`、`outputs/full_2026/skill_trends/` 和 `outputs/sample_2022_2026/skill_trends/` 下字段相同。当前正式引用优先使用 `full_2022_2026`。

### 4.1 `year_totals.csv`

| 列名 | 含义 |
|---|---|
| `year` | 年份。 |
| `total_jd` | 该年参与计算的 JD 总数，是渗透率分母。 |

### 4.2 `skill_annual_metrics.csv`

一行是 “技能 × 年份” 的年度指标。

| 列名 | 含义 |
|---|---|
| `skill_id` | 标准技能 ID。 |
| `skill_name` | 标准技能名。 |
| `category` | 技能类别。 |
| `parent_skill` | 上级技能或技术层。 |
| `year` | 年份。 |
| `year_total_jd` | 该年 JD 总数。 |
| `annual_jd_count` | 该年包含该技能的 JD 数。 |
| `annual_penetration` | 年度渗透率，等于 `annual_jd_count / year_total_jd`。 |
| `prev_year_jd_count` | 上一年包含该技能的 JD 数。 |
| `prev_year_penetration` | 上一年渗透率。 |
| `yoy_growth_rate` | 同比增长率，按渗透率变化计算。单窗口下通常为空。 |
| `yoy_jd_count_diff` | 与上一年相比 JD 数差值。 |
| `job_coverage_count` | 覆盖的标准岗位数量。 |
| `job_coverage_names` | 覆盖的标准岗位名称列表。 |
| `latest_continuous_growth_years` | 截至最新年份的连续增长年数。单窗口下解释力有限。 |
| `max_continuous_growth_years` | 历史最大连续增长年数。单窗口下解释力有限。 |

### 4.3 `skill_summary_metrics.csv`

一行是一个技能的跨年汇总。当前正式 `full_2022_2026` 可按 2022—2026 跨年解释；旧 `full_2026` 只能当期解释。

| 列名 | 含义 |
|---|---|
| `skill_id` | 标准技能 ID。 |
| `skill_name` | 标准技能名。 |
| `category` | 技能类别。 |
| `parent_skill` | 上级技能或技术层。 |
| `total_jd_count` | 所有年份中包含该技能的 JD 总数。 |
| `first_year` | 数据中该技能首次出现年份。 |
| `latest_year` | 数据中该技能最新出现年份。 |
| `first_year_jd_count` | 首次出现年份的 JD 数。 |
| `latest_year_jd_count` | 最新年份的 JD 数。 |
| `first_year_penetration` | 首次出现年份渗透率。 |
| `latest_year_penetration` | 最新年份渗透率。 |
| `overall_penetration_growth_rate` | 首次到最新年份的总体渗透率增长率。 |
| `latest_yoy_growth_rate` | 最新年份同比增长率。 |
| `latest_continuous_growth_years` | 最新连续增长年数。 |
| `max_continuous_growth_years` | 最大连续增长年数。 |
| `job_coverage_count` | 覆盖岗位数量。 |
| `job_coverage_names` | 覆盖岗位名称列表。 |
| `first_nonzero_year` | 首次非零出现年份。 |

### 4.4 `skill_combo_annual_metrics.csv`

一行是 “技能组合 × 年份”。技能组合是同一 JD 中共同出现的一组技能。

| 列名 | 含义 |
|---|---|
| `combo_id` | 技能组合 ID。 |
| `combo_name` | 技能组合名称，通常由技能名拼接。 |
| `skill_ids` | 组合包含的技能 ID 列表。 |
| `skill_names` | 组合包含的技能名称列表。 |
| `year` | 年份。 |
| `year_total_jd` | 该年 JD 总数。 |
| `annual_jd_count` | 该年同时包含该技能组合的 JD 数。 |
| `annual_penetration` | 组合年度渗透率。 |
| `prev_year_jd_count` | 上一年组合 JD 数。 |
| `prev_year_penetration` | 上一年组合渗透率。 |
| `yoy_growth_rate` | 组合同比增长率。 |
| `yoy_jd_count_diff` | 组合 JD 数同比差值。 |
| `job_coverage_count` | 组合覆盖岗位数量。 |
| `job_coverage_names` | 组合覆盖岗位名称。 |
| `latest_continuous_growth_years` | 最新连续增长年数。 |
| `max_continuous_growth_years` | 最大连续增长年数。 |

### 4.5 `skill_combo_summary_metrics.csv`

一行是一个技能组合的汇总。

| 列名 | 含义 |
|---|---|
| `combo_id` | 技能组合 ID。 |
| `combo_name` | 技能组合名称。 |
| `skill_ids` | 组合内技能 ID 列表。 |
| `skill_names` | 组合内技能名称列表。 |
| `total_jd_count` | 所有年份中包含该组合的 JD 总数。 |
| `first_year` | 首次出现年份。 |
| `latest_year` | 最新出现年份。 |
| `first_year_jd_count` | 首次出现年份的 JD 数。 |
| `latest_year_jd_count` | 最新年份的 JD 数。 |
| `first_year_penetration` | 首次出现年份渗透率。 |
| `latest_year_penetration` | 最新年份渗透率。 |
| `overall_penetration_growth_rate` | 首次到最新年份总体渗透率增长率。 |
| `latest_yoy_growth_rate` | 最新年份同比增长率。 |
| `latest_continuous_growth_years` | 最新连续增长年数。 |
| `max_continuous_growth_years` | 最大连续增长年数。 |
| `job_coverage_count` | 覆盖岗位数量。 |
| `job_coverage_names` | 覆盖岗位名称。 |
| `first_nonzero_year` | 首次非零出现年份。 |

## 5. 岗位热度结果表

这些文件在 `outputs/full_2022_2026/job_heat/`、`outputs/full_2026/job_heat/` 和 `outputs/sample_2022_2026/job_heat/` 下字段相同。当前正式引用优先使用 `full_2022_2026`。

### 5.1 `岗位热度年度指标.csv`

一行是 “标准岗位 × 年份” 的热度指标。

| 列名 | 含义 |
|---|---|
| `year` | 年份。 |
| `standard_job_id` | 标准岗位 ID。 |
| `standard_job_name` | 标准岗位名。 |
| `job_family` | 岗位族或岗位大类。 |
| `year_total_jd` | 该年全部 JD 数。 |
| `job_jd_count` | 该年该岗位 JD 数。 |
| `job_penetration` | 岗位渗透率，等于 `job_jd_count / year_total_jd`。 |
| `previous_year_penetration` | 上一年岗位渗透率。 |
| `yoy_growth_rate` | 岗位渗透率同比增长率；2026 为不完整年度时不作为完整年度同比强结论。 |
| `yoy_comparable` | 是否具备同比可比性。当前 2026 标记为不完整年度，所以通常为 false。 |
| `company_count` | 该岗位覆盖企业数。 |
| `city_count` | 该岗位覆盖城市数。 |
| `continuous_growth_windows` | 连续增长窗口数。单窗口下解释力有限。 |
| `heat_components` | 热度分各组成项，通常是 JSON 字符串。 |
| `effective_weights` | 实际参与计算的权重。缺失或不可用维度会被移除后重新归一化。 |
| `heat_score` | 0-1 热度分，用于同一口径内排序。 |
| `partial_year` | 该年是否是不完整年度。 |
| `low_confidence` | 该岗位样本量是否低于低置信门槛。 |

### 5.2 `岗位热度汇总.csv`

一行是一个标准岗位的汇总排序。

| 列名 | 含义 |
|---|---|
| `standard_job_id` | 标准岗位 ID。 |
| `standard_job_name` | 标准岗位名。 |
| `job_family` | 岗位族。 |
| `first_year` | 该岗位首次出现年份。 |
| `latest_year` | 该岗位最新出现年份。 |
| `support_year_count` | 该岗位出现过的年份数量。 |
| `total_jd_count` | 所有年份中该岗位 JD 总数。 |
| `latest_jd_count` | 最新年份该岗位 JD 数。 |
| `latest_penetration` | 最新年份岗位渗透率。 |
| `latest_heat_score` | 最新年份热度分。 |
| `peak_year` | 热度分最高的年份。 |
| `peak_heat_score` | 历史最高热度分。 |
| `penetration_trend_slope` | 渗透率趋势斜率。单窗口下意义有限。 |
| `latest_low_confidence` | 最新年份是否低置信。 |
| `latest_partial_year` | 最新年份是否是不完整年度。 |

## 6. 新岗位发现结果表

当前正式文件在 `outputs/full_2022_2026/new_job_discovery/`，小样本演示位于 `outputs/sample_2022_2026/new_job_discovery/`。

### 6.1 `目标窗口能力簇.csv`

一行是目标窗口中的一个能力簇。

| 列名 | 含义 |
|---|---|
| `cluster_id` | 能力簇 ID。 |
| `year` | 目标窗口年份。 |
| `skill_count` | 能力簇包含的技能数量。 |
| `skill_ids` | 能力簇包含的技能 ID 列表。 |
| `skill_names` | 能力簇包含的技能名称列表。 |
| `responsibility_ids` | 支撑 JD 中常见职责 ID 列表。 |
| `responsibility_names` | 支撑 JD 中常见职责名称列表。 |
| `support_jd_count` | 支撑该能力簇的 JD 数。 |
| `support_job_count` | 支撑 JD 覆盖的标准岗位数量。 |
| `support_company_count` | 支撑 JD 覆盖的企业数量。 |
| `density` | 能力簇内部连接密度，越高表示技能共现更紧密。 |
| `cohesion` | 能力簇内部凝聚度，越高表示技能组合更稳定。 |
| `cluster_method` | `louvain` 或 `emerging_seed_ego`；后者为新兴种子技能局部簇。 |
| `seed_skill_name` | 局部簇的锚定种子技能；Louvain簇为空。 |
| `seed_lift` | 种子技能目标窗口相对历史窗口的频率增幅；Louvain簇为空。 |
| `support_jd_ids` | 支撑 JD 的 ID 列表。 |

### 6.2 `已有岗位能力基线.csv`

一行是一个已有标准岗位的能力基线，用来和能力簇比较。

| 列名 | 含义 |
|---|---|
| `year` | 基线年份。单窗口回退时就是目标年份。 |
| `standard_job_id` | 标准岗位 ID。 |
| `standard_job_name` | 标准岗位名。 |
| `support_jd_count` | 构成该岗位基线的 JD 数。 |
| `skill_ids` | 该岗位基线中的技能 ID 列表。 |
| `skill_names` | 该岗位基线中的技能名称列表。 |
| `responsibility_ids` | 该岗位基线中的职责 ID 列表。 |
| `responsibility_names` | 该岗位基线中的职责名称列表。 |

### 6.3 `候选新岗位发现结果表.csv`

这是新岗位发现最核心的表。一行是一个候选能力簇经过规则/LLM 判断后的候选结果。

| 列名 | 含义 |
|---|---|
| `candidate_id` | 候选 ID。 |
| `source_cluster_id` | 来源能力簇 ID。 |
| `target_window` | 目标窗口年份。 |
| `tentative_name` | 程序根据核心技能生成的暂定名称，不是正式岗位名。 |
| `aliases` | 支撑 JD 中常见的原始岗位标题别名。 |
| `candidate_gate_passed` | 是否通过样本量和支持量硬门槛。 |
| `classification` | 候选分类，例如既有岗位能力更新、证据不足/观察中、潜在独立岗位候选等。 |
| `classification_reason` | 分类理由。 |
| `decision_source` | 判定来源：`rule`、`llm_pending` 或 `llm`。 |
| `llm_judgement_required` | 是否需要 LLM 语义判定。 |
| `llm_decision_applied` | 是否已经回填 LLM 判定结果。 |
| `llm_confidence` | LLM 自报置信度。不能代替人工审核。 |
| `llm_model` | 使用的 LLM 模型名。 |
| `llm_evidence_ids` | LLM 判定引用的证据 ID。 |
| `core_responsibilities` | 候选能力簇的核心职责。 |
| `required_skills` | 候选能力簇的必备技能。 |
| `bonus_skills` | 候选能力簇的加分或辅助技能。 |
| `typical_scenarios` | 典型应用场景。 |
| `nearest_existing_job` | 最接近的已有标准岗位。 |
| `sim_skill` | 与最近岗位的技能集合相似度。 |
| `coverage_cluster` | 能力簇技能被已有岗位基线覆盖的比例。 |
| `sim_duty` | 与最近岗位的职责集合相似度。 |
| `sim_title` | 候选名称/别名与岗位名的文本相似度。 |
| `sim_final` | 综合相似度，用于判断更像新岗位还是已有岗位更新。 |
| `novelty` | 新颖度，通常近似为 `1 - sim_final`。 |
| `baseline_candidates` | Top-K 已有岗位基线比较结果。 |
| `difference_from_existing_job` | 相对最近已有岗位的主要差异说明。 |
| `window_support` | 支撑窗口统计，例如支撑 JD 数、窗口 JD 数、渗透率等。 |
| `demand_strength_score` | 需求强度分。 |
| `novelty_score` | 新颖度分。 |
| `cohesion_score` | 能力簇凝聚度分。 |
| `universality_score` | 企业/岗位覆盖广度分。 |
| `independence_score` | 独立性分。 |
| `credibility_score` | 证据可信度分。 |
| `overall_score` | 六维平均后的综合分。 |
| `representative_jd_ids` | 代表性 JD ID。 |
| `evidence_ids` | 候选对应的证据 ID 列表。 |
| `review_status` | 审核状态，例如待人工审核、等待 LLM 语义判定等。 |
| `low_confidence_due_to_window_size` | 是否因目标窗口样本量小而低置信。 |
| `baseline_fallback_used` | 是否使用同窗口回退基线。当前正式 `full_2022_2026` 使用历史岗位基线；旧 `full_2026` 单窗口结果需要特别注意这一列。 |

### 6.4 `JD证据表.csv`

一行是一条支撑候选的 JD 证据。

| 列名 | 含义 |
|---|---|
| `evidence_id` | 证据 ID。 |
| `candidate_id` | 所属候选 ID。 |
| `jd_id` | 证据来自的 JD ID。 |
| `year` | 年份。 |
| `raw_job_title` | 原始岗位标题。 |
| `evidence_type` | 证据类型，例如技能或职责。 |
| `standard_item` | 对应的标准技能/职责/场景名称。 |
| `evidence_text` | JD 中的证据文本。 |
| `extraction_confidence` | 证据抽取置信度。 |

### 6.5 `人工审核队列.csv`

这是给人工复核用的表。前半部分由程序生成，后半部分留给人工填写。

| 列名 | 含义 |
|---|---|
| `candidate_id` | 候选 ID。 |
| `tentative_name` | 暂定名称。 |
| `classification` | 当前程序/LLM 分类。 |
| `decision_source` | 判定来源。 |
| `llm_decision_applied` | 是否已回填 LLM 判定。 |
| `overall_score` | 候选综合分。 |
| `nearest_existing_job` | 最近已有岗位。 |
| `sim_final` | 综合相似度。 |
| `review_action` | 人工审核动作，待填写，例如确认、驳回、合并、改名。 |
| `reviewed_name` | 人工确认或修改后的名称。 |
| `merge_target_candidate_id` | 如果合并到其他候选，填写目标候选 ID。 |
| `review_comment` | 审核意见。 |
| `reviewer` | 审核人。 |
| `reviewed_at` | 审核时间。 |

## 7. 岗位能力演化结果表

这些文件在 `outputs/full_2022_2026/job_evolution/`、`outputs/full_2026/job_evolution/` 和 `outputs/sample_2022_2026/job_evolution/` 下字段相同。当前正式引用优先使用 `full_2022_2026`；旧 `full_2026` 因为只有单窗口，变化明细、替代候选和证据基本为空。

### 7.1 `岗位能力年度画像.csv`

一行是 “标准岗位 × 年份 × 能力项” 的画像。能力项可以是技能或职责。

| 列名 | 含义 |
|---|---|
| `year` | 年份。 |
| `standard_job_id` | 标准岗位 ID。 |
| `standard_job_name` | 标准岗位名。 |
| `item_type` | 能力项类型：技能或职责。 |
| `item_id` | 能力项 ID。 |
| `item_name` | 能力项名称。 |
| `category` | 能力项类别。 |
| `parent_skill` | 上级技能或技术层；职责项可能为空。 |
| `job_jd_count` | 该岗位该年的 JD 数。 |
| `item_jd_count` | 该岗位该年包含该能力项的 JD 数。 |
| `frequency` | 能力项在该岗位该年的出现频率。 |
| `company_count` | 该能力项覆盖企业数。 |
| `average_extraction_confidence` | 该能力项平均抽取置信度。 |
| `idf` | 逆文档频率，用来衡量能力项区分度。 |
| `importance` | 综合频率、IDF、置信度、企业覆盖后的重要度分。 |

### 7.2 `岗位能力变化明细.csv`

一行是某个岗位某个能力项的一条变化判断。

| 列名 | 含义 |
|---|---|
| `change_id` | 变化 ID。 |
| `standard_job_id` | 标准岗位 ID。 |
| `standard_job_name` | 标准岗位名。 |
| `job_family` | 岗位族。 |
| `target_year` | 目标年份。 |
| `baseline_years` | 历史基线年份列表。 |
| `item_type` | 能力项类型：技能或职责。 |
| `item_id` | 能力项 ID。 |
| `item_name` | 能力项名称。 |
| `category` | 能力项类别。 |
| `parent_skill` | 上级技能或技术层。 |
| `change_type` | 变化类型：新增候选、增强、弱化、删除候选、持续核心等。 |
| `baseline_job_jd_count` | 历史基线中该岗位 JD 总数。 |
| `current_job_jd_count` | 当前窗口该岗位 JD 数。 |
| `baseline_item_jd_count` | 历史基线中包含该能力项的 JD 数。 |
| `current_item_jd_count` | 当前窗口包含该能力项的 JD 数。 |
| `baseline_frequency` | 历史基线出现频率。 |
| `current_frequency` | 当前窗口出现频率。 |
| `frequency_difference` | 当前频率减历史频率。 |
| `frequency_ratio` | 当前频率 / 历史频率。 |
| `change_strength` | 变化强度分。 |
| `confidence` | 变化判断置信度。 |
| `partial_year` | 目标年份是否不完整。 |
| `review_status` | 审核状态。 |
| `representative_jd_ids` | 支撑该变化的代表 JD。 |

### 7.3 `岗位能力演化汇总.csv`

一行是一个标准岗位的能力变化汇总。

| 列名 | 含义 |
|---|---|
| `standard_job_id` | 标准岗位 ID。 |
| `standard_job_name` | 标准岗位名。 |
| `job_family` | 岗位族。 |
| `target_year` | 目标年份。 |
| `available_years` | 该岗位有样本的年份列表。 |
| `baseline_years` | 实际使用的历史基线年份。 |
| `baseline_job_jd_count` | 历史基线 JD 数。 |
| `current_job_jd_count` | 当前窗口 JD 数。 |
| `analysis_status` | 分析状态，例如可分析、历史基线样本不足、当前窗口样本不足等。 |
| `added_count` | 新增候选数量。 |
| `enhanced_count` | 增强项数量。 |
| `weakened_count` | 弱化项数量。 |
| `deleted_count` | 删除候选数量。 |
| `stable_core_count` | 持续核心能力数量。 |
| `change_count` | 变化总数。 |
| `top_changed_items` | 代表性变化能力项。 |

### 7.4 `技能替代候选.csv`

一行是一对可能存在替代关系的旧技能和新技能。

| 列名 | 含义 |
|---|---|
| `replacement_id` | 替代候选 ID。 |
| `standard_job_id` | 标准岗位 ID。 |
| `standard_job_name` | 标准岗位名。 |
| `target_year` | 目标年份。 |
| `old_skill_id` | 旧技能 ID。 |
| `old_skill_name` | 旧技能名称。 |
| `old_change_type` | 旧技能变化类型，通常是弱化或删除候选。 |
| `new_skill_id` | 新技能 ID。 |
| `new_skill_name` | 新技能名称。 |
| `new_change_type` | 新技能变化类型，通常是新增或增强。 |
| `taxonomy_basis` | 判定替代的分类依据，例如同一类别或同一上级技能。 |
| `current_cooccurrence_rate` | 新旧技能在当前窗口的共现率。 |
| `replacement_score` | 替代可能性评分。 |
| `review_status` | 审核状态。 |

### 7.5 `JD证据表.csv`

岗位能力演化模块中的证据表，一行是一条支持某个变化的 JD 证据。

| 列名 | 含义 |
|---|---|
| `evidence_id` | 证据 ID。 |
| `change_id` | 所属变化 ID。 |
| `standard_job_id` | 标准岗位 ID。 |
| `standard_job_name` | 标准岗位名。 |
| `item_type` | 能力项类型。 |
| `item_id` | 能力项 ID。 |
| `item_name` | 能力项名称。 |
| `jd_id` | JD ID。 |
| `year` | 年份。 |
| `raw_job_title` | 原始岗位标题。 |
| `evidence_text` | JD 中的证据文本。 |
| `extraction_confidence` | 抽取置信度。 |

## 8. 可视化报告用 CSV

这些文件位于 `outputs/sample_2022_2026/skill_trends/可视化图表/`，是给报告画图或贴表用的 Top 表。

### 8.1 `报告用_Top累计技能.csv`、`报告用_Top最新年份技能.csv`

| 列名 | 含义 |
|---|---|
| `skill_name` | 技能名称。 |
| `category` | 技能类别。 |
| `total_jd_count` | 累计出现 JD 数。 |
| `latest_year_jd_count` | 最新年份出现 JD 数。 |
| `latest_year_penetration` | 最新年份渗透率。 |
| `overall_penetration_growth_rate` | 总体渗透率增长率。 |
| `latest_yoy_growth_rate` | 最新年份同比增长率。 |
| `job_coverage_count` | 覆盖岗位数量。 |

### 8.2 `报告用_Top累计技能组合.csv`、`报告用_Top最新年份技能组合.csv`

| 列名 | 含义 |
|---|---|
| `combo_name` | 技能组合名称。 |
| `total_jd_count` | 累计出现 JD 数。 |
| `latest_year_jd_count` | 最新年份出现 JD 数。 |
| `latest_year_penetration` | 最新年份渗透率。 |
| `overall_penetration_growth_rate` | 总体渗透率增长率。 |
| `latest_yoy_growth_rate` | 最新年份同比增长率。 |
| `job_coverage_count` | 覆盖岗位数量。 |

## 9. 评测与字典改进 CSV

### 9.1 `outputs/evaluation/current_extraction/逐条误差明细.csv`

`outputs/dictionary_improvement_v4/evaluation_v3_current_matcher/逐条误差明细.csv` 和 `outputs/dictionary_improvement_v4/evaluation_v4/逐条误差明细.csv` 字段相同。

| 列名 | 含义 |
|---|---|
| `row_number` | 人工标注集中对应行号。 |
| `raw_job_title` | 原始岗位标题。 |
| `actual_position_family` | 人工标注岗位大类。 |
| `predicted_position_family` | 当前字典/抽取器预测岗位大类。 |
| `true_positive_skills` | 自动抽取与人工标注都包含的技能。 |
| `false_positive_skills` | 自动抽取多出来、人工标注未列出的技能；其中一部分可能是人工漏标，需要复核。 |
| `false_negative_skills` | 人工标注有但自动抽取漏掉的技能。 |

### 9.2 `outputs/evaluation/agent_mask_2024_strict/检测窗口候选.csv`

`agent_mask_2024` 和 `agent_mask_2024_strict` 的候选表字段相同；严格版更适合作为可信回测引用。

| 列名 | 含义 |
|---|---|
| `rank_by_overall` | 按综合分排序的候选名次。 |
| `candidate_id` | 候选 ID。 |
| `source_cluster_id` | 来源能力簇 ID。 |
| `tentative_name` | 候选暂定名称。 |
| `required_skills` | 候选核心技能。 |
| `bonus_skills` | 候选辅助技能。 |
| `core_responsibilities` | 候选核心职责；严格快照中可能较少或为空。 |
| `overall_score` | 候选综合分。 |
| `classification` | 候选分类。 |
| `nearest_existing_job` | 最近历史岗位。 |
| `sim_final` | 与最近历史岗位的综合相似度。 |
| `concept_relevance` | 与目标概念的相关性判断。 |
| `agent_skill_present` | 是否包含 Agent 相关技能。 |
| `supporting_concept_skills` | 支撑目标概念命中的技能。 |
| `semantic_signal` | 语义信号说明。 |
| `is_concept_hit` | 是否命中目标概念。 |

### 9.3 `outputs/evaluation/agent_mask_2024_strict/未来揭示验证.csv`

| 列名 | 含义 |
|---|---|
| `year` | 揭示年份。 |
| `phase` | 阶段，例如可见历史或未来揭示。 |
| `jd_count` | 该阶段 JD 数。 |
| `llm_agent_context_jd_count` | LLM Agent 语境 JD 数。 |
| `llm_agent_context_per_10000` | 每万条 JD 中的 LLM Agent 语境 JD 数。 |
| `agent_role_title_count` | 岗位标题中明显出现 Agent 角色表达的 JD 数。 |
| `agent_role_title_per_10000` | 每万条 JD 中的 Agent 角色标题数。 |

### 9.4 `outputs/dictionary_improvement_v4/candidate_audit/dictionary_human_review.csv`

这是 v4 候选字典的人工审核表。v4 尚未冻结，所以这里的候选不能直接当正式字典使用。

| 列名 | 含义 |
|---|---|
| `candidate_id` | 字典候选 ID。 |
| `candidate_type` | 候选类型：skill、position、responsibility、scenario 等。 |
| `raw_term` | 原始候选词。 |
| `frequency` | 候选词出现频次。 |
| `company_count` | 覆盖企业数量。 |
| `years` | 出现年份。 |
| `evidence_summary` | 证据摘要。 |
| `decision` | 程序或模型建议动作，例如 add、merge_alias、reject、observe。 |
| `suggested_standard_name` | 建议标准名。 |
| `category` | 建议类别。 |
| `layer` | 建议层级。 |
| `aliases` | 建议别名。 |
| `definition` | 建议定义。 |
| `reason` | 建议理由。 |
| `confidence` | 建议置信度。 |
| `evidence_ids` | 支撑证据 ID。 |
| `validation_errors` | 程序校验错误。 |
| `human_decision` | 人工审核决定，正式发布前必须填写。 |
| `human_comment` | 人工审核备注。 |

## 10. 常见列名快速翻译

| 列名片段 | 怎么理解 |
|---|---|
| `jd_count` | JD 数量。 |
| `penetration` | 渗透率，即包含某对象的 JD 数 / 总 JD 数。 |
| `yoy` | year-over-year，同比。当前正式结果中 2026 是不完整年度，因此涉及 2026 的同比不能作为完整年度强结论。 |
| `coverage` | 覆盖度，可能指岗位覆盖、企业覆盖、技能覆盖。 |
| `confidence` | 自动抽取或判断置信度。 |
| `evidence` | 可追溯证据，通常来自 JD 文本。 |
| `baseline` | 基线。若 `baseline_fallback_used=true`，说明使用的是同窗口回退基线，不是历史基线。 |
| `partial_year` | 不完整年度标记。为 true 时，增长、删除等时间判断要非常谨慎。 |
| `low_confidence` | 样本量不足或窗口不足导致低置信。 |
| `sim_*` | 相似度指标，越高表示越接近已有岗位。 |
| `score` | 评分，通常用于排序，不等于最终人工结论。 |

## 11. 阅读建议

如果你想从表格理解项目，推荐顺序是：

1. 先看 `data/processed/cross_year_2022_2026_final/data_quality_report.json`，理解全量归一化范围；
2. 再看 `outputs/full_2022_2026/skill_trends/skill_annual_metrics.csv`，理解技能年度统计；
3. 接着看 `outputs/full_2022_2026/job_heat/岗位热度汇总.csv`，理解岗位热度排序；
4. 再看 `outputs/full_2022_2026/new_job_discovery/目标窗口能力簇.csv`，理解技能如何形成能力簇；
5. 然后看 `候选新岗位发现结果表.csv` 和 `JD证据表.csv`，理解为什么候选被分类；
6. 最后看 `outputs/full_2022_2026/job_evolution/岗位能力年度画像.csv`，理解当前岗位能力画像。

不要一开始就看所有输出表。先看“输入如何被标准化”，再看“标准化数据如何生成指标”，黑箱感会少很多。
