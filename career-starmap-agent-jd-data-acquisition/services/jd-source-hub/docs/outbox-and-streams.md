# Outbox 与 Redis Streams

Publisher 从 pending Outbox 行读取并向 `jd.raw.events` XADD，消息带 `outbox_event_id`。XADD 后才更新 published。数据库状态更新失败允许重复消息，因此下游必须以该 ID 去重。预留组为 `cleaning-trust-group`，Stub 不 ACK。
