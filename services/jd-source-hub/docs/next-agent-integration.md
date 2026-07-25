# CleaningTrustAgent 接入

实现 Redis Stream consumer group `cleaning-trust-group`，用 `outbox_event_id` 幂等；按 `raw_jd_id` 加载 RawJobVersion 和对象 URI，不解析来源页面结构。成功提交清洗结果后 XACK；失败进入自己的重试/死信。本仓库 Stub 必须在真实消费者上线前保持不 ACK。
