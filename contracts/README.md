# 跨模块数据契约

本目录只定义模块边界，不替换各分支内部的数据模型或核心算法。

- `normalized_jd.schema.json`：采集记录经过主线归一化后的统一封装；
- `job_definition.schema.json`：证据约束 RAG 的岗位定义；
- `graph_payload.schema.json`：图谱增量导入节点和关系；
- `resume_profile.schema.json`：不保留简历原文的结构化画像；`1.1` 起标记实际
  文档解析器及 `builtin/enhanced/fallback` 机器可读状态。

所有契约均带 `schema_version`。跨模块主键通过 `lineage` 同时保留，禁止用
展示名称覆盖 `raw_job_id`、`normalized_jd_id`、`evidence_id` 或
`graph_job_key`。
