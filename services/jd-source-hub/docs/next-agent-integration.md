# 下游清洗解析模块接入

推荐消费 `jd.collected.events` 的 consumer group `jd-downstream-group`：

1. 以 `outbox_event_id` 做幂等检查。
2. 从事件取得 `record_id`。
3. 调用 `GET /api/v1/jds/{record_id}` 读取稳定 20 字段和 `_meta`。
4. 如需审计原文，按 `_meta.raw_payload_uri` 从授权对象存储读取。
5. 在下游数据库事务中保存清洗结果和幂等标记。
6. 事务成功后 XACK；失败则保留 pending 供重试/死信处理。

批量回填可用 `/api/v1/jds?offset=...&limit=200` 或 JSONL 导出。默认只返回最新版本；追踪岗位演化时加 `include_history=true`，按 `_meta.raw_job_id`、`version_number` 和时间排序。

GitHub/论文使用 `trend_signal.collected.events` 和 `/api/v1/signals/*`，不要送入 JD 清洗器。

本服务只提供采集结果，不承诺 company/job/skill 的语义标准化；下游应自行维护 schema 兼容和版本升级策略。
