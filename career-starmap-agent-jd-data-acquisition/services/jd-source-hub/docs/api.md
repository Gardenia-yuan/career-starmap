# API

API 前缀 `/api/v1`。包含 Agents（4）、Sources（9）、Batches/Tasks（7）、Raw Jobs/Versions（6）、Events（3）、Dead Letters（4）、Metrics（1），以及 `/health/live`、`/health/ready`。耗时 run/test/retry/reprocess 返回 202 queued；列表统一返回 items/total/offset/limit。
