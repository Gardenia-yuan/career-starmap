# 部署

复制 `.env.example`，填入非默认生产密钥后运行 `docker compose up --build`。Compose 包含 API、Worker、Beat、PostgreSQL、Redis、MinIO 和 bucket init；API 运行 migration。生产必须额外配置 TLS、API 鉴权、备份、保留、资源限制和告警。

## 环境文件与优先级

`docker-compose.yml` 中 API 服务通过 `env_file` 依次加载本目录的 `.env.example` 和可选的 `.env`。worker 与 scheduler 继承同一配置；后一份 `.env` 覆盖示例值。仓库根目录的 `.env` 不会因此被整份注入容器，根目录的 `.env.example` 也不会自动参与加载。

Compose CLI 会在解析 `${变量:-默认值}` 时单独执行变量插值。应从 `services/jd-source-hub` 目录运行 Compose，或从仓库根目录执行 `docker compose --env-file services/jd-source-hub/.env -f services/jd-source-hub/docker-compose.yml up --build`，不要依赖当前工作目录的隐式查找。对于 API、worker 和 scheduler，Compose 文件里的 `environment` 最后覆盖 `env_file`；这三个服务目前只显式覆盖 `ENABLE_PUBLIC_SOURCES` 和 `ENABLE_TREND_SOURCES`。

服务级 `.env.example` 覆盖应用、PostgreSQL、Redis Streams、Celery worker/scheduler、MinIO/S3、Greenhouse/Lever 公共源、Ashby、GitHub、arXiv/OpenAlex、BOSS、live test 开关，以及请求/上传资源限制。scheduler 的 Beat 周期当前写在 `app/workers/celery_app.py` 中，并没有对应环境变量。

## 500 MiB 上传资源

`UPLOAD_MAX_BYTES=524288000` 只用于可流式处理的 CSV/JSONL；`UPLOAD_BUFFERED_MAX_BYTES=26214400` 限制 XLSX/JSON/ZIP；`UPLOAD_STREAM_CHUNK_BYTES=8388608` 限制每次应用层读写。API 暂存、MinIO/S3 对象和 worker 临时下载在导入期间可能同时占用空间，单次 500 MiB 上传建议至少预留 2 GiB。生产入口若还有 Nginx、Ingress、CDN 或负载均衡器，还必须把其请求体和超时限制同步调到不低于 500 MiB，否则请求会在到达本服务前被拒绝。
