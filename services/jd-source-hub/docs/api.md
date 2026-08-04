# API

统一前缀为 `/api/v1`，交互文档为 `/docs`。

## JD

- `GET /jds`：最新版本列表。
- `GET /jds/{record_id}`：单个版本详情。
- `GET /jds/export?format=jsonl|csv&field_style=en|zh`：导出。
- `GET /feeds/{greenhouse|lever|ashby|boss|local}/jds`：不可被 query 参数覆盖的来源通道。

列表筛选：`source`、`keyword`、`primary_category`、`city`、`published_year`、`include_history`、`offset`、`limit`。默认 `limit=50`，API 最大 200，单次导出最大 10000。

每条记录固定包含 20 个业务字段和 `_meta`。字段不存在时为 `null`。`_meta` 包含来源 ID/URL、版本、币种、薪资周期、原始对象 URI、哈希、缺失字段和采集警告。

## 上传

- `POST /uploads/jds`：multipart 字段名 `file`；支持 CSV、XLSX、JSON、JSONL 和只含这些格式的 ZIP。
- `GET /uploads/{upload_id}`：状态、总数、成功数、拒绝数和有界错误列表。

## 趋势信号

- `GET /signals/github`
- `GET /signals/papers`
- `GET /signals/{github|papers}/export?format=jsonl|csv`

GitHub 和论文记录不进入 `/jds`。

## 运行管理

保留 Sources、Batches、Tasks、Raw Jobs/Versions、Events、Dead Letters、Metrics、Agents，以及 `/health/live`、`/health/ready`。耗时 run/retry 返回 202；列表统一返回 `items/total/offset/limit`。
