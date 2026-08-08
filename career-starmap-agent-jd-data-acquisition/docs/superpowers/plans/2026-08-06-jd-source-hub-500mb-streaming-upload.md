# JD Source Hub 500 MiB Streaming Upload Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Accept CSV and JSONL uploads up to 500 MiB without loading the full file into API or worker memory, then import them asynchronously with resumable 500-row checkpoints.

**Architecture:** FastAPI performs a bounded chunk scan, hashes the spooled upload, streams it to object storage, creates a queued `UploadBatch`, and dispatches Celery. The worker holds a renewable Redis lease, materializes the object to a temporary path with bounded chunks, lazily parses records, and commits versions, Outbox Events, counters, and a row checkpoint together.

**Tech Stack:** Python 3.12, FastAPI `UploadFile`, SQLAlchemy 2 async, Alembic, Celery, redis-py asyncio, boto3 multipart transfer, MinIO/S3, pytest, Ruff, mypy.

## Global Constraints

- `.csv` and `.jsonl` have a hard limit of `524288000` bytes.
- `.xlsx`, `.json`, and `.zip` retain a `26214400` byte buffered limit.
- ZIP expanded content retains the existing `104857600` byte limit and archive safety checks.
- API and worker I/O chunks default to `8388608` bytes and never use an unbounded read for large formats.
- Job versions and Outbox Events remain in the same transaction.
- Each successful checkpoint covers at most `500` input records.
- Raw content remains in object storage; PostgreSQL stores metadata, shallow fields, versions, counters, and object URIs.
- Normal tests are offline and do not create a real 500 MiB repository fixture.
- Logs and errors never include row bodies, credentials, Authorization, Cookie, Token, or storage state.

---

## Planned File Structure

- Modify `app/core/config.py`: validated upload limits and stream chunk setting.
- Modify `app/models/tables.py`: resumable upload fields.
- Create `migrations/versions/0004_streaming_uploads.py`: schema upgrade/downgrade.
- Modify `app/storage/base.py`, `local.py`, `minio.py`: bounded file-object upload and path download.
- Modify `app/adapters/file_import.py`: lazy path-based CSV/JSONL iteration.
- Refactor `app/services/uploads.py`: stage raw uploads without parsing.
- Create `app/services/upload_importer.py`: checkpointed import orchestration.
- Create `app/services/redis_lease.py`: renewable owner-checked Redis lease.
- Modify `app/api/dependencies.py`, `app/api/v1/uploads.py`: dispatch, status, retry, bounded reads.
- Modify `app/workers/tasks.py`: reliable `import_upload` task.
- Modify `.env.example`, `README.md`, `NEEDS_USER_INPUT.md`, `docs/api.md`, `docs/testing.md`: operator and user guidance.

### Task 1: Configuration and migration contract

**Files:**
- Modify: `services/jd-source-hub/app/core/config.py`
- Modify: `services/jd-source-hub/app/models/tables.py`
- Create: `services/jd-source-hub/migrations/versions/0004_streaming_uploads.py`
- Modify: `services/jd-source-hub/tests/unit/test_migrations.py`
- Create: `services/jd-source-hub/tests/unit/test_large_upload_config.py`

**Interfaces:**
- Produces: `Settings.upload_max_bytes == 524288000`
- Produces: `Settings.upload_buffered_max_bytes == 26214400`
- Produces: `Settings.upload_stream_chunk_bytes == 8388608`
- Produces UploadBatch fields: `processed_count`, `file_size_bytes`, `queue_task_id`, `attempt_count`, `error_summary`

- [ ] **Step 1: Write failing configuration and model tests**

```python
def test_large_upload_defaults_are_bounded() -> None:
    settings = Settings(_env_file=None)
    assert settings.upload_max_bytes == 524_288_000
    assert settings.upload_buffered_max_bytes == 26_214_400
    assert settings.upload_stream_chunk_bytes == 8_388_608
    assert settings.upload_stream_chunk_bytes <= settings.upload_max_bytes

def test_upload_batch_has_resume_columns() -> None:
    assert {"processed_count", "file_size_bytes", "queue_task_id", "attempt_count", "error_summary"} <= set(UploadBatch.__table__.columns)
```

- [ ] **Step 2: Run the new tests and verify missing fields/defaults fail**
- [ ] **Step 3: Add positive integer constraints and a model validator rejecting stream chunks larger than the large-file limit**
- [ ] **Step 4: Add nullable/defaulted ORM fields and Alembic revision `0004` with exact upgrade and downgrade operations**
- [ ] **Step 5: Run configuration and migration tests, Ruff, and mypy for the changed modules**
- [ ] **Step 6: Commit `feat: define resumable 500 MiB upload limits`**

### Task 2: Bounded object-storage file operations

**Files:**
- Modify: `services/jd-source-hub/app/storage/base.py`
- Modify: `services/jd-source-hub/app/storage/local.py`
- Modify: `services/jd-source-hub/app/storage/minio.py`
- Create: `services/jd-source-hub/tests/unit/test_storage_streaming.py`

**Interfaces:**
- Produces: `ObjectStorage.put_fileobj(key: str, fileobj: BinaryIO, content_type: str, sha256: str) -> Awaitable[str]`
- Produces: `ObjectStorage.download_to_path(uri: str, destination: Path, chunk_size: int) -> Awaitable[None]`

- [ ] **Step 1: Write a failing local-storage round-trip test using a file object that rejects unbounded reads**

```python
@pytest.mark.asyncio
async def test_local_storage_streams_file_without_unbounded_read(tmp_path):
    source = BoundedReader(b"abcdef", max_read=2)
    storage = LocalObjectStorage(tmp_path / "objects")
    uri = await storage.put_fileobj("raw/jobs.csv", source, "text/csv", "digest")
    destination = tmp_path / "copy.csv"
    await storage.download_to_path(uri, destination, chunk_size=2)
    assert destination.read_bytes() == b"abcdef"
```

- [ ] **Step 2: Run the test and verify the abstract methods are absent**
- [ ] **Step 3: Implement local fixed-size copies and metadata sidecar generation**
- [ ] **Step 4: Write a failing MinIO fake-client test asserting 8 MiB multipart chunks, concurrency 1, and streamed response reads**
- [ ] **Step 5: Implement boto3 `upload_fileobj` with `TransferConfig` and bounded `get_object` response copying**
- [ ] **Step 6: Run storage tests plus existing payload retrieval tests**
- [ ] **Step 7: Commit `feat: stream large objects through storage backends`**

### Task 3: Lazy path-based CSV and JSONL parsing

**Files:**
- Modify: `services/jd-source-hub/app/adapters/file_import.py`
- Modify: `services/jd-source-hub/tests/unit/test_file_import_rows.py`

**Interfaces:**
- Produces: `FileImportAdapter.iter_records_path(name: str, path: Path, start_after: int = 0) -> Iterator[tuple[int, ImportValue]]`
- Preserves: `iter_records(name: str, body: bytes)` for buffered formats and compatibility.

- [ ] **Step 1: Write a failing lazy CSV test that consumes five records from a generated file and proves the sixth record has not been read**
- [ ] **Step 2: Write a failing resume test where `start_after=2` yields the third input record with its physical CSV row number**
- [ ] **Step 3: Run both tests and verify `iter_records_path` is missing**
- [ ] **Step 4: Implement `utf-8-sig` CSV and line-wise JSONL path iterators; delegate buffered formats only after enforcing the buffered limit**
- [ ] **Step 5: Refactor existing bytes CSV/JSONL paths to share row decoding without changing field mapping**
- [ ] **Step 6: Run all file-import tests, including malformed row isolation and the existing 10,000-line fixture**
- [ ] **Step 7: Commit `feat: parse staged JD files lazily`**

### Task 4: Bounded API staging and true asynchronous response

**Files:**
- Modify: `services/jd-source-hub/app/services/uploads.py`
- Modify: `services/jd-source-hub/app/api/dependencies.py`
- Modify: `services/jd-source-hub/app/api/v1/uploads.py`
- Modify: `services/jd-source-hub/tests/integration/test_upload_api.py`

**Interfaces:**
- Produces: `UploadService.stage_file(session, source, filename, fileobj, file_size_bytes, file_sha256, content_type, dataset_metadata) -> UploadBatch`
- Produces: `TaskDispatcher.import_upload(upload_id: str) -> str`
- Upload response: `{"upload_id", "status": "queued", "queue_task_id", "status_url"}`

- [ ] **Step 1: Change the integration fixture dispatcher to return `test-import-{upload_id}` and write a failing test asserting a CSV POST returns queued without creating RawJobVersion rows**
- [ ] **Step 2: Write a failing bounded-read test with a small configured limit; assert every `UploadFile.read` request has an explicit size no larger than the configured chunk**
- [ ] **Step 3: Write failing 413 tests for CSV large limit and buffered-format limit with no `UploadBatch` side effect**
- [ ] **Step 4: Run the focused API tests and verify they fail against synchronous `import_bytes`**
- [ ] **Step 5: Implement chunked size/SHA scanning, rewind, deduplicated raw-object staging, queued batch creation, post-commit dispatch, and safe dispatch failure state**
- [ ] **Step 6: Return queue metadata and persist `queue_task_id`; never parse a row inside the POST request**
- [ ] **Step 7: Run upload API, source API, storage, and packaging tests**
- [ ] **Step 8: Commit `feat: stage 500 MiB JD uploads asynchronously`**

### Task 5: Renewable lease and checkpointed importer

**Files:**
- Create: `services/jd-source-hub/app/services/redis_lease.py`
- Create: `services/jd-source-hub/app/services/upload_importer.py`
- Modify: `services/jd-source-hub/app/workers/tasks.py`
- Create: `services/jd-source-hub/tests/unit/test_redis_lease.py`
- Create: `services/jd-source-hub/tests/integration/test_upload_importer.py`
- Modify: `services/jd-source-hub/tests/unit/test_worker_runtime.py`

**Interfaces:**
- Produces: `RedisLease(redis, namespace, ttl_seconds).acquire(resource_id)` async context manager with owner-checked renew/release.
- Produces: `UploadImporter.import_path(session_factory, upload_id: str, path: Path) -> Awaitable[dict[str, int | str]]`
- Produces Celery task: `import_upload(upload_id: str)` with `acks_late=True`, `reject_on_worker_lost=True`.

- [ ] **Step 1: Write failing lease tests proving renewal extends only the owner's key and release cannot delete a replacement owner's lock**
- [ ] **Step 2: Run lease tests and verify the component is missing**
- [ ] **Step 3: Implement the renewable Lua-backed lease with a cancellation-safe renewal task**
- [ ] **Step 4: Write a failing importer integration test for 1,201 rows that observes commits/checkpoints at 500, 1,000, and completion**
- [ ] **Step 5: Write a failing recovery test: stop after the first committed chunk, rerun from `processed_count`, and assert final versions/outbox counts contain no duplicates**
- [ ] **Step 6: Implement chunk transactions, bounded errors, persistent counters, terminal states, and temporary-file cleanup ownership**
- [ ] **Step 7: Wire the Celery task to Redis lease, object-storage download, importer, safe failure state, and late acknowledgement**
- [ ] **Step 8: Run importer, lease, worker, versioning, and outbox tests**
- [ ] **Step 9: Commit `feat: resume checkpointed JD upload imports`**

### Task 6: Retry/status API and user documentation

**Files:**
- Modify: `services/jd-source-hub/app/api/v1/uploads.py`
- Modify: `services/jd-source-hub/tests/integration/test_upload_api.py`
- Modify: `services/jd-source-hub/.env.example`
- Modify: `services/jd-source-hub/README.md`
- Modify: `services/jd-source-hub/NEEDS_USER_INPUT.md`
- Modify: `services/jd-source-hub/docs/api.md`
- Modify: `services/jd-source-hub/docs/testing.md`

**Interfaces:**
- Extends `GET /api/v1/uploads/{upload_id}` with `processed_count`, `file_size_bytes`, `queue_task_id`, `attempt_count`, `error_summary`.
- Produces `POST /api/v1/uploads/{upload_id}/retry` for failed batches.

- [ ] **Step 1: Write failing status tests for queued, processing, completed, and failed batches**
- [ ] **Step 2: Write failing retry tests: failed dispatches once; queued/processing return 409; completed returns its terminal state without dispatch**
- [ ] **Step 3: Implement status fields and retry transitions with a row lock and post-commit dispatch**
- [ ] **Step 4: Update `.env.example` to 500 MiB and document format-specific limits, asynchronous polling, disk requirements, MinIO location, and retry usage**
- [ ] **Step 5: Run all upload API and documentation packaging tests**
- [ ] **Step 6: Commit `docs: explain 500 MiB asynchronous JD uploads`**

### Task 7: Final verification and local smoke test

**Files:**
- Modify only if verification exposes a defect.

- [ ] **Step 1: Run `uv run ruff check .` and `uv run ruff format --check .`**
- [ ] **Step 2: Run `uv run mypy app`**
- [ ] **Step 3: Run `uv run pytest -m "not live" -q` and record exact counts**
- [ ] **Step 4: Upgrade a fresh SQLite database to head and an existing `0003` database to `0004`**
- [ ] **Step 5: Build the final Docker images and restart API/worker/scheduler without deleting volumes**
- [ ] **Step 6: Generate a temporary CSV larger than the former 25 MiB limit, upload it through localhost, poll to `completed`, and verify file URI, row counts, JD counts, and bounded container memory behavior**
- [ ] **Step 7: Run `git diff --check`, inspect staged paths, and verify `.env`, temporary CSV, runtime volumes, credentials, and local override files are excluded**
- [ ] **Step 8: Commit any verification-only corrections, then hand off the branch without pushing unless requested**
