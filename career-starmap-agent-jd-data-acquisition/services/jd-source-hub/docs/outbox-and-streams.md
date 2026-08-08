# Outbox 与 Redis Streams

版本和 Outbox 行在同一个数据库事务写入。Publisher 按每条 `OutboxEvent.stream_name` 执行 XADD，成功后才标记 published；数据库更新失败时消息可能重复，因此消费者必须以 `outbox_event_id` 幂等。

| Stream | Consumer group 默认值 | Event | Schema |
|---|---|---|---|
| `jd.collected.events` | `jd-downstream-group` | `jd.collected` | `2.0` |
| `trend_signal.collected.events` | `trend-downstream-group` | `trend_signal.collected` | `1.0` |
| `jd.raw.events` | `cleaning-trust-group` | 旧操作兼容事件 | 旧协议 |

新下游应消费前两个 Stream。事件只携带 `record_id`、根记录 ID、来源、版本号、类型和时间，不携带原始页面、Token 或完整业务记录。消费者持久化成功后再 XACK。
