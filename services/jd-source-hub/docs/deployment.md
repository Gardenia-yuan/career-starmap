# 部署

复制 `.env.example`，填入非默认生产密钥后运行 `docker compose up --build`。Compose 包含 API、Worker、Beat、PostgreSQL、Redis、MinIO 和 bucket init；API 运行 migration。生产必须额外配置 TLS、API 鉴权、备份、保留、资源限制和告警。
