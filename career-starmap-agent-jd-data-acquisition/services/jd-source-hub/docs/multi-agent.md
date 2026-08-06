# Multi-Agent

`SystemSupervisorAgent` 按 `agent_name` 路由。`DataAcquisitionAgent` 支持 collect_source、collect_sources、collect_all_enabled_sources、retry_failed_task、finalize_batch、publish_pending_events。其他三个 Stub 固定返回 `not_implemented` 且不消费/ACK 事件。
