# 数据库

初始 migration 创建 agent_runs、data_sources、source_checkpoints、crawl_batches、crawl_tasks、raw_jobs、raw_job_versions、outbox_events、dead_letters、parser_diagnostics。时间均为 timezone-aware；JSON 字段在 PostgreSQL 使用 JSONB，在 SQLite 离线测试使用 JSON。核心唯一约束覆盖来源名、任务幂等键、identity hash、岗位版本号和内容 hash。
