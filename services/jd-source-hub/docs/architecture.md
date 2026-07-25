# 架构

FastAPI、Celery 只负责入口与任务投递；确定性业务编排位于 Agent 和 Service。Adapter 理解来源，Fetcher 负责 I/O，Storage 先保存 bytes，Validator 只做采集校验，Versioning 在同一事务写不可变版本与 Outbox。LangGraph 只表达四个领域 Agent 的高层路由。
