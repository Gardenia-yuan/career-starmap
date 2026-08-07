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

- `POST /uploads/jds`：multipart 字段名 `file`；流式暂存后返回 `202`。CSV/JSONL 上限 500 MiB；XLSX/JSON/ZIP 上限 25 MiB；ZIP 解压总量上限 100 MiB。
- `GET /uploads/{upload_id}`：状态、已处理行数、尝试次数、任务 ID、总数、成功数、拒绝数和有界错误列表。
- `POST /uploads/{upload_id}/retry`：失败任务从最后一个已提交的 500 行检查点重新入队；排队或处理中返回 `409`，已完成任务幂等返回终态。
- `GET /uploads/{upload_id}/errors`：不含原始坏行内容的 UTF-8 CSV 错误报告。

上传可同时提交 `dataset_name`、`source_url`、`license_name`、`downloaded_at`、`data_time_range` 和 `notes`。状态会区分 `created_count`、`updated_count`、`duplicate_count` 和 `rejected_count`，并返回文件 SHA-256 和来源元数据。文件通过 8 MiB 有界读暂存到对象存储；worker 使用 Redis 可续期租约防止同一上传并发执行，分块事务保证进程中断后不会重复已提交数据。

## 采集规模

- `GET /stats/acquisition`：不同 JD、历史版本、当前/近期 JD、企业、启用来源及按来源、ATS、岗位族、语言、年份、状态的聚合统计。

岗位族是多值字段，因此各岗位族数量之和可以大于 JD 总数。“当前/近期”指在线来源最近完整采集中仍活跃的岗位，以及发布日期位于 `CURRENT_RECENT_DAYS` 窗口内的本地导入岗位；无发布日期的导入记录不计入该目标。

## 趋势信号

- `GET /signals/github`
- `GET /signals/papers`
- `GET /signals/{github|papers}/export?format=jsonl|csv`

GitHub 和论文记录不进入 `/jds`。

## 运行管理

保留 Sources、Batches、Tasks、Raw Jobs/Versions、Events、Dead Letters、Metrics、Agents，以及 `/health/live`、`/health/ready`。耗时 run/retry 返回 202；列表统一返回 `items/total/offset/limit`。
