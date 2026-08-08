# JD Source Hub 500 MiB 流式上传设计

**日期：** 2026-08-06
**状态：** 已获用户口头确认，等待书面复核
**作用范围：** `services/jd-source-hub`

## 1. 背景与目标

JD Source Hub 当前把整个上传文件读入 `bytes`，默认在 25 MiB 后返回 413。单纯把上限改为 500 MiB 会让 API 进程同时持有大文件、解析对象和数据库对象，容易造成内存耗尽，并且当前请求会一直等待全部岗位导入完成。

本次改造将单个 CSV 或 JSONL 的上传上限提高到 500 MiB（`524288000` 字节），同时把上传与导入拆成两个阶段：FastAPI 只负责有界分块接收、计算哈希、写入对象存储和创建批次；Celery worker 在后台从对象存储流式落地临时文件、逐行解析并分批提交。用户上传成功后立即获得 `upload_id`，再通过状态接口查询进度。

成功标准：

- 单个 `.csv` 或 `.jsonl` 文件最大可为 500 MiB；
- API 和 worker 不把整个大文件读入内存；
- 原始文件仍可追溯到 MinIO/S3 或本地对象存储 URI；
- 每 500 行提交岗位版本、Outbox Event、计数和检查点；
- worker 中断或任务重投后从已提交检查点恢复，不制造重复岗位或版本；
- 超限、存储失败、格式错误和 worker 失败都产生明确且不泄露原始敏感内容的状态；
- 现有 20 字段浅层映射、幂等规则、错误 CSV 和查询接口保持兼容。

## 2. 范围与非目标

本次大文件能力只保证 `.csv` 和 `.jsonl`。`.xlsx`、`.json` 和 `.zip` 继续使用原有有界内存解析路径，单文件上限保持 25 MiB；ZIP 解压后总大小继续保持 100 MiB，避免压缩炸弹。不会在本次实现浏览器断点续传、多段并行上传、前端上传进度条、Kaggle 自动下载或跨数据集语义去重。

JD Source Hub 继续只做采集和确定性浅层字段整理，不增加技能抽取、岗位标准化、知识图谱或大模型补全。

## 3. 配置

新增或调整服务级环境变量：

```dotenv
# CSV/JSONL 的硬上限：500 MiB
UPLOAD_MAX_BYTES=524288000
# XLSX/JSON/ZIP 的内存解析上限：25 MiB
UPLOAD_BUFFERED_MAX_BYTES=26214400
# API、对象存储和 worker 下载使用的块大小：8 MiB
UPLOAD_STREAM_CHUNK_BYTES=8388608
# 每次数据库提交的岗位行数
UPLOAD_CHUNK_SIZE=500
# ZIP 解压后上限，保持 100 MiB
UPLOAD_MAX_UNCOMPRESSED_BYTES=104857600
```

Pydantic Settings 校验这些值为正数，并要求流块大小不大于 CSV/JSONL 上限。仓库只提交示例值，不提交真实凭据。

## 4. 上传阶段

`POST /api/v1/uploads/jds` 保留现有 multipart 字段。处理过程如下：

1. 校验文件名和扩展名；
2. 根据扩展名选择 500 MiB 流式上限或 25 MiB 缓冲上限；
3. 以 8 MiB 为最大块调用 `UploadFile.read(size)`，同时累计字节数和 SHA256；
4. 超过对应上限时立即停止，关闭临时文件并返回 413；
5. 把 Starlette 已落盘的 spooled file 复位到开头，通过对象存储的文件流接口写入原始对象；同一 SHA256 已存在时复用已有 URI；
6. 在 PostgreSQL 创建状态为 `queued` 的 `UploadBatch`，提交后投递 `import_upload` Celery 任务；
7. 返回 202、`upload_id`、`queue_task_id` 和状态 URL。

对象键保持现有格式：

```text
raw-data/local_upload/YYYY/MM/DD/{upload_id}/{sha256}.{suffix}
```

上传阶段不解析岗位行。若对象存储失败，不创建可运行批次；若 Celery 投递失败，批次进入 `failed` 并保存安全错误摘要。错误中不包含文件内容、Token、Cookie 或对象存储凭据。

## 5. 对象存储接口

`ObjectStorage` 增加两个有界文件接口：

- `put_fileobj(key, fileobj, content_type) -> str`：从当前文件位置流式写入对象；
- `download_to_path(uri, destination, chunk_size) -> None`：把对象分块写到 worker 临时路径。

MinIO/S3 实现使用 boto3 的托管上传和流式响应体，并把 multipart 块大小固定为 8 MiB、并发限制为 1，防止 SDK 在后台并行缓存多个大块；本地实现使用固定块大小复制。原有 `put_bytes` 和 `get_bytes` 保留给小型在线响应及兼容调用。所有 URI 继续执行 bucket、路径穿越和外部对象校验。

## 6. 后台导入与检查点

新增 Celery 任务 `import_upload(upload_id)`。任务启用 `acks_late` 和 worker 丢失后拒绝确认，获取 `upload:{id}` Redis 租约锁，防止同一批次并发导入；租约通过所有权 Token 校验并在任务存活期间周期续期，不会因为 500 MiB 导入超过固定 TTL 而失效。已完成批次直接幂等返回。进程被终止时续租停止、租约自然过期，Celery 重新投递同一任务后根据数据库检查点继续。

Worker 从对象存储下载到进程私有临时目录，并调用新的路径迭代接口：

- CSV：以 `utf-8-sig`、`newline=""` 打开，使用 `csv.DictReader` 逐行产生记录；
- JSONL：逐行解码和 `json.loads`，坏行产生行级错误；
- 旧格式：仍走原有小文件 bytes 解析器。

`UploadBatch` 通过 Alembic migration 增加：

- `processed_count`：最后已提交的输入记录数量；
- `file_size_bytes`：上传完成时确认的原始文件字节数；
- `queue_task_id`：最近一次 Celery 任务编号；
- `attempt_count`：后台导入尝试次数；
- `error_summary`：批次级安全错误摘要。

状态固定为 `queued`、`processing`、`completed` 或 `failed`。每处理 500 条输入记录，worker 在同一数据库事务中提交：

- 新增、更新或重复的岗位结果；
- 对应的不可变版本和 Outbox Event；
- accepted/rejected/created/updated/duplicate 计数；
- 有界行级错误；
- `processed_count` 检查点。

任务重启时从文件开头快速扫描并跳过 `processed_count` 条输入记录，然后继续处理。若 worker 在一次 500 行事务提交前退出，该块会重做；现有身份哈希和内容哈希保证重做不会新增重复版本。临时文件在成功、失败和取消路径都删除。

## 7. 重试、查询与兼容性

`GET /api/v1/uploads/{upload_id}` 增加：

- `processed_count`；
- `file_size_bytes`；
- `queue_task_id`；
- `attempt_count`；
- `error_summary`。

保留现有总数和操作计数。导入进行时 `total_count` 表示已经读取的输入记录数；完成时才是最终总行数。

新增 `POST /api/v1/uploads/{upload_id}/retry`，只允许重投 `failed` 批次；`queued`、`processing` 返回 409，`completed` 幂等返回完成状态。重试不重新上传原始文件。

同一个文件再次上传仍复用原始对象。因为接口从同步完成改为真正的异步 202，调用方必须根据状态 URL 等待 `completed`，不能再假设 POST 响应时所有 JD 已可查询。README 和 API 文档必须明确这一兼容性变化。

## 8. 安全与资源边界

- API 单次读取块不超过 8 MiB；
- worker 单次下载块不超过 8 MiB；
- CSV/JSONL 硬上限为 500 MiB；
- 其他格式保持 25 MiB；
- ZIP 解压保持 100 MiB、100 个文件、压缩比和目录深度限制；
- 每 500 行提交一次，避免单个超大事务；
- 临时目录空间不足时批次失败，不放宽限制自动重试；
- 不在日志、事件和错误报告中记录原始坏行、认证头、Token、Cookie 或 MinIO 密钥；
- Docker 文档提醒为 MinIO volume、PostgreSQL 和 worker 临时空间预留至少上传文件数倍的磁盘容量。

## 9. 测试与验收

普通测试完全离线，不创建真实 500 MiB 仓库文件。通过可配置的小阈值和能记录读取大小的假 UploadFile 验证：

1. API 从不调用无界 `read()`，每次读取不超过配置块大小；
2. CSV/JSONL 在阈值内进入 `queued` 并投递一次任务；
3. 超限文件返回 413，数据库无可运行批次，对象存储无完整对象；
4. XLSX/JSON/ZIP 仍受 25 MiB 缓冲上限限制；
5. 本地和 MinIO 存储实现均使用文件流而不是完整 bytes；
6. CSV/JSONL 路径迭代是惰性的，只消费请求的前几行；
7. 每 500 行提交计数和检查点；
8. 模拟 worker 在第二块失败，重试后从检查点完成且不制造新版本；
9. 并发重复任务被 Redis 锁串行化；
10. 长时间任务会续租 Redis 锁，非所有者不能续租或释放；
11. 10,000 行现有导入场景在异步任务下继续通过；
12. 状态、错误 CSV、重复文件和许可证追溯保持兼容；
13. migration 可从 `0003` 升级并可降级；
14. Ruff、格式检查、mypy 和全部非 live pytest 通过；
15. Docker Compose 启动后用生成的大型临时 CSV 做有限本地 smoke test，验证 API 快速返回、worker 完成和原始对象可读取。

## 10. 实施边界与顺序

实施顺序为：数据库状态字段与 migration → 对象存储文件接口 → API 有界接收与任务投递 → CSV/JSONL 路径迭代 → Celery 分块导入与恢复 → 重试/状态接口 → 配置和文档 → 全量验证。每个行为变更先写失败测试并确认预期失败，再写最小实现。
