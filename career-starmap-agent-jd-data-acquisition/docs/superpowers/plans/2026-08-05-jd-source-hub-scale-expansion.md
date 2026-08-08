# JD Source Hub Scale Expansion Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Expand JD Source Hub from four hard-coded ATS boards to a configurable, resumable and observable acquisition service that supports at least 100 boards, 10,000-row historical imports and the four agreed job families.

**Architecture:** Keep the existing FastAPI/Celery/PostgreSQL/Redis/MinIO adapter pipeline. Add validated YAML registries, a paged discovery coordinator, an embedded-listing path for Ashby, Redis-backed global throttling, streamed record iteration, explicit job presence state and a read-only acquisition statistics service.

**Tech Stack:** Python 3.12, Pydantic v2, PyYAML, FastAPI, SQLAlchemy 2 async, Alembic, Celery, redis-py asyncio, httpx, MinIO/S3, pytest, Ruff, mypy.

## Global Constraints

- JD Source Hub performs acquisition and deterministic shallow mapping only; it does not extract skills, normalize occupations or build graph semantics.
- Scope is AI Agent, RAG, Java and Python jobs in AI, big data, intelligent systems or IoT.
- China-market licensed uploads are primary; public Greenhouse, Lever and Ashby boards are supplementary.
- BOSS remains disabled without an authorized public URL or lawful export.
- No CAPTCHA, login, paywall, access-control or anti-detection bypass is permitted.
- Raw payloads go to object storage; versions and Outbox Events commit in one database transaction.
- Normal tests are offline. Database schema changes require an Alembic migration.
- Secrets, Authorization, Cookie, Token and storage state never enter logs, events or error reports.

**Execution order:** Tasks 1, 2, 5, 3, 4, 6, 7, 8. Task 5 precedes Tasks 3-4 because discovery and presence reconciliation consume the new persistence fields.

---

## Planned File Structure

- Create `app/config/job_families.py`: validated job-family configuration and deterministic matching.
- Create `configs/job_families.yaml`: versioned Chinese/English family and domain terms.
- Create `app/config/board_registry.py`: schema validation and conversion from boards to source definitions.
- Create `configs/jd_boards.yaml`: verified public ATS board registry.
- Modify `scripts/seed_sources.py`: upsert registry boards plus existing local/trend/BOSS sources.
- Create `app/services/discovery.py`: paged discovery, raw listing persistence and checkpoint protocol.
- Modify `app/adapters/lever.py`: official `skip`/`limit` page requests.
- Modify `app/adapters/ashby.py`: transform an embedded job from the one fetched board response.
- Modify `app/workers/tasks.py`: use discovery coordinator, embedded Ashby tasks and robust discovery failures.
- Create `app/services/distributed_limiter.py`: Redis shared host/source throttle.
- Modify `app/fetchers/http.py`: delegate throttling and parse `Retry-After` seconds/date safely.
- Modify `app/services/batch_finalizer.py`: idempotent finalization and presence reconciliation.
- Create `app/services/presence.py`: active/possibly-closed state transitions after complete runs.
- Modify `app/models/tables.py`: presence, job family, language and upload provenance fields.
- Create `migrations/versions/0003_scale_expansion.py`: migrate the new fields and indexes.
- Modify `app/adapters/file_import.py`: iterator-based parsing and stable row-aware identifiers.
- Modify `app/services/uploads.py`: chunked processing, provenance and operation counts.
- Modify `app/api/v1/uploads.py`: accept dataset metadata and expose an error-report endpoint.
- Create `app/services/acquisition_stats.py`: database-backed totals and grouped counts.
- Create `app/api/v1/stats.py`: `GET /api/v1/stats/acquisition`.
- Modify `app/main.py`, `.env.example`, `README.md`, `NEEDS_USER_INPUT.md`, and API docs.

### Task 1: Job-family vocabulary and multi-board registry

**Files:**
- Create: `services/jd-source-hub/app/config/__init__.py`
- Create: `services/jd-source-hub/app/config/job_families.py`
- Create: `services/jd-source-hub/app/config/board_registry.py`
- Create: `services/jd-source-hub/configs/job_families.yaml`
- Create: `services/jd-source-hub/configs/jd_boards.yaml`
- Test: `services/jd-source-hub/tests/unit/test_job_families.py`
- Test: `services/jd-source-hub/tests/unit/test_board_registry.py`

**Interfaces:**
- Produces: `JobFamilyCatalog.load(path: Path) -> JobFamilyCatalog`
- Produces: `JobFamilyCatalog.match(title: str | None, description: str | None) -> list[str]`
- Produces: `BoardRegistry.load(path: Path) -> BoardRegistry`
- Produces: `BoardDefinition.to_source_dict() -> dict[str, Any]`

- [ ] **Step 1: Write failing vocabulary tests**

```python
def test_agent_and_rag_can_both_match_without_forced_primary(catalog):
    assert catalog.match("AI Agent RAG Engineer", "vector retrieval") == ["ai_agent", "rag"]

def test_java_requires_an_agreed_domain(catalog):
    assert catalog.match("Java Engineer", "payment service") == []
    assert catalog.match("Java Engineer", "IoT intelligent device platform") == ["java"]
```

- [ ] **Step 2: Run `pytest tests/unit/test_job_families.py -q` and verify missing-module failure**
- [ ] **Step 3: Implement normalized boundary-aware matching and immutable YAML models**
- [ ] **Step 4: Run the vocabulary tests and verify they pass**
- [ ] **Step 5: Write failing registry tests for duplicate names, unknown ATS, unsafe board IDs, non-HTTPS generated URLs and 100 valid entries**
- [ ] **Step 6: Implement `BoardDefinition` and `BoardRegistry` with Pydantic validation**
- [ ] **Step 7: Run both unit files, Ruff and mypy for the new package**
- [ ] **Step 8: Commit `feat: add validated JD board and job family registries`**

### Task 2: Registry-driven source seeding

**Files:**
- Modify: `services/jd-source-hub/scripts/seed_sources.py`
- Modify: `services/jd-source-hub/tests/unit/test_source_catalog.py`
- Create: `services/jd-source-hub/tests/integration/test_board_seeding.py`

**Interfaces:**
- Consumes: `BoardRegistry.load()` and `BoardDefinition.to_source_dict()`
- Produces: `build_managed_sources(settings: Settings) -> list[dict[str, Any]]`
- Produces: `seed_sources(session: AsyncSession, sources: Sequence[dict[str, Any]]) -> None`

- [ ] **Step 1: Write a failing integration test that seeds two boards twice, updates one, disables one and preserves an unrelated user-created source**
- [ ] **Step 2: Run `pytest tests/integration/test_board_seeding.py -q` and verify import/function failure**
- [ ] **Step 3: Refactor module-level source construction into pure `build_managed_sources` plus async `seed_sources`**
- [ ] **Step 4: Keep local upload, BOSS and trend sources in code while loading all ATS boards from YAML**
- [ ] **Step 5: Run seeding tests and existing source-catalog tests**
- [ ] **Step 6: Commit `feat: seed configurable ATS boards`**

### Task 3: Resumable Lever paging and one-fetch Ashby discovery

**Files:**
- Create: `services/jd-source-hub/app/services/discovery.py`
- Modify: `services/jd-source-hub/app/adapters/lever.py`
- Modify: `services/jd-source-hub/app/adapters/ashby.py`
- Modify: `services/jd-source-hub/app/services/collection.py`
- Modify: `services/jd-source-hub/app/workers/tasks.py`
- Test: `services/jd-source-hub/tests/unit/test_paged_discovery.py`
- Test: `services/jd-source-hub/tests/unit/test_worker_runtime.py`

**Interfaces:**
- Produces: `DiscoveryResult(targets: list[DiscoveredTarget], complete: bool, raw_payload_uri: str | None)`
- Produces: `DiscoveryCoordinator.discover(session, source, adapter, fetcher, storage, batch_id) -> DiscoveryResult`
- Produces: `CollectionService.process_embedded_target(..., result: FetchResult, raw_payload_uri: str)`
- Lever checkpoint key: `listing_pagination`, cursor data `{"offset": int, "run_id": str}`
- Ashby task metadata: `{"embedded_record": dict, "listing_raw_payload_uri": str}`

- [ ] **Step 1: Write a failing three-page Lever test where page two fails once and the retry resumes at its stored offset without duplicating page one**
- [ ] **Step 2: Run the test and verify the coordinator is absent**
- [ ] **Step 3: Implement page fetch, raw page persistence, target insertion boundary and checkpoint advancement after persistence**
- [ ] **Step 4: Write a failing Ashby test asserting one HTTP listing request and N embedded target transformations**
- [ ] **Step 5: Implement embedded Ashby transformation using the per-job JSON body and shared listing URI**
- [ ] **Step 6: Wrap discovery errors so the batch becomes `failed`, updates source health and never remains `running`**
- [ ] **Step 7: Run paged-discovery, adapter, worker and checkpoint tests**
- [ ] **Step 8: Commit `feat: add resumable ATS discovery`**

### Task 4: Shared throttling and idempotent batch completion

**Files:**
- Create: `services/jd-source-hub/app/services/distributed_limiter.py`
- Create: `services/jd-source-hub/app/services/presence.py`
- Modify: `services/jd-source-hub/app/fetchers/http.py`
- Modify: `services/jd-source-hub/app/workers/tasks.py`
- Modify: `services/jd-source-hub/app/services/batch_finalizer.py`
- Test: `services/jd-source-hub/tests/unit/test_distributed_limiter.py`
- Test: `services/jd-source-hub/tests/integration/test_batch_presence.py`

**Interfaces:**
- Produces: `DistributedRateLimiter.acquire(source_id: str, host: str, per_minute: int) -> Awaitable[None]`
- Produces: `PresenceService.record_seen(raw_job, batch_id) -> None`
- Produces: `PresenceService.reconcile(session, source_id, batch_id, missing_threshold) -> None`
- `HTTPFetcher(..., limiter: RateLimiter | None = None, source_id: str = "")`

- [ ] **Step 1: Write failing tests with a fake Redis clock proving two fetchers share one host/source allowance**
- [ ] **Step 2: Implement an atomic Redis Lua token/next-slot operation with a process-local fallback for tests and local mode**
- [ ] **Step 3: Extend HTTP tests for numeric and HTTP-date `Retry-After`, 401/403 non-retry, bounded 5xx retry and credential-free messages**
- [ ] **Step 4: Wire the limiter into worker HTTP fetchers**
- [ ] **Step 5: Write failing presence tests for active, missing count, possibly closed, reappeared and failed-source-no-close cases**
- [ ] **Step 6: Implement presence reconciliation only after a complete successful listing**
- [ ] **Step 7: Make finalization row-lock the batch, return unchanged for an already-terminal batch and reconcile once**
- [ ] **Step 8: Run limiter, fetcher, finalizer and presence tests**
- [ ] **Step 9: Commit `feat: coordinate acquisition limits and job presence`**

### Task 5: Persistence migration for scale metadata

**Files:**
- Modify: `services/jd-source-hub/app/models/tables.py`
- Create: `services/jd-source-hub/migrations/versions/0003_scale_expansion.py`
- Modify: `services/jd-source-hub/app/services/versioning.py`
- Modify: `services/jd-source-hub/tests/unit/test_migrations.py`
- Modify: `services/jd-source-hub/tests/integration/test_versioning_outbox.py`

**Interfaces:**
- `RawJob.availability_status: str` default `active`
- `RawJob.missing_run_count: int` default `0`
- `RawJob.last_seen_batch_id: str | None`
- `RawJobVersion.role_families: list[str]`
- `RawJobVersion.content_language: str | None`
- `UploadBatch.file_sha256: str`
- `UploadBatch.dataset_metadata: dict[str, Any]`
- `UploadBatch.created_count`, `updated_count`, `duplicate_count`: integers

- [ ] **Step 1: Add failing model and migration upgrade tests for all new columns and indexes**
- [ ] **Step 2: Create idempotent Alembic revision `0003` with downgrade coverage**
- [ ] **Step 3: Update version persistence to record `last_seen_batch_id`, reset presence, and save deterministic families/language**
- [ ] **Step 4: Verify duplicate persistence updates `last_seen_at` without creating a version or outbox event**
- [ ] **Step 5: Run migration and versioning test files**
- [ ] **Step 6: Commit `feat: persist acquisition scale metadata`**

### Task 6: Chunked 10,000-row uploads and provenance

**Files:**
- Modify: `services/jd-source-hub/app/adapters/file_import.py`
- Modify: `services/jd-source-hub/app/services/uploads.py`
- Modify: `services/jd-source-hub/app/api/v1/uploads.py`
- Modify: `services/jd-source-hub/tests/unit/test_file_import_rows.py`
- Modify: `services/jd-source-hub/tests/integration/test_upload_api.py`

**Interfaces:**
- Produces: `FileImportAdapter.iter_records(name: str, body: bytes) -> Iterator[tuple[int, dict[str, Any]]]`
- Extends: `candidate_from_record(..., row_number: int, dataset_id: str)`
- Upload form fields: `dataset_name`, `source_url`, `license_name`, `downloaded_at`, `data_time_range`, `notes`
- Error report: `GET /api/v1/uploads/{upload_id}/errors` as UTF-8 CSV

- [ ] **Step 1: Write a failing lazy-iteration test that consumes only the first five records from a 10,000-line JSONL fixture**
- [ ] **Step 2: Replace list-returning CSV/JSONL/XLSX parsing with row-numbered iterators; keep JSON and ZIP bounded by existing byte/file limits**
- [ ] **Step 3: Write a failing integration test for 10,000 rows containing good, duplicate and bad rows plus dataset metadata**
- [ ] **Step 4: Process rows in 500-record flush chunks, cap inline errors, and count created/updated/duplicate/rejected separately**
- [ ] **Step 5: Include dataset ID and original row number in source metadata and stable fallback identifiers**
- [ ] **Step 6: Add and test the CSV error-report endpoint without exposing original row content**
- [ ] **Step 7: Run all upload and file-import tests**
- [ ] **Step 8: Commit `feat: support traceable bulk JD imports`**

### Task 7: Acquisition statistics API

**Files:**
- Create: `services/jd-source-hub/app/services/acquisition_stats.py`
- Create: `services/jd-source-hub/app/api/v1/stats.py`
- Modify: `services/jd-source-hub/app/main.py`
- Create: `services/jd-source-hub/tests/integration/test_acquisition_stats_api.py`

**Interfaces:**
- Produces: `AcquisitionStatsService.snapshot(session, now: datetime | None = None) -> dict[str, Any]`
- Endpoint: `GET /api/v1/stats/acquisition`
- Targets: `current_or_recent_jds=3000`, `historical_versions=10000`

- [ ] **Step 1: Write a failing API test with active, possibly-closed, recent imported, old imported and missing-date fixtures**
- [ ] **Step 2: Implement SQL totals for jobs, versions, companies, sources, ATS adapters, years and states**
- [ ] **Step 3: Aggregate multi-valued role families and language counts with explicitly documented overlapping totals**
- [ ] **Step 4: Return latest success time, recent batch operation counts and non-negative target gaps**
- [ ] **Step 5: Register the router and run API integration tests**
- [ ] **Step 6: Commit `feat: expose JD acquisition scale statistics`**

### Task 8: Configuration, documentation and final verification

**Files:**
- Modify: `services/jd-source-hub/.env.example`
- Modify: `services/jd-source-hub/README.md`
- Modify: `services/jd-source-hub/NEEDS_USER_INPUT.md`
- Modify: `services/jd-source-hub/docs/api.md`
- Modify: `services/jd-source-hub/docs/adapters.md`
- Modify: `services/jd-source-hub/docs/testing.md`
- Modify: `services/jd-source-hub/tests/unit/test_docker_packaging.py`

**Interfaces:**
- New settings: `JD_BOARD_REGISTRY_PATH`, `JOB_FAMILY_CATALOG_PATH`, `UPLOAD_CHUNK_SIZE`, `CURRENT_RECENT_DAYS`
- No Kaggle credential and no real secret enters the repository.

- [ ] **Step 1: Add failing packaging/config tests that require both YAML files in the Docker image and every new setting in `.env.example`**
- [ ] **Step 2: Wire settings defaults and Docker copy behavior**
- [ ] **Step 3: Document how to add a verified board, upload a licensed GitHub/Kaggle dataset, read errors and monitor progress**
- [ ] **Step 4: Run `ruff check .` and `ruff format --check .`**
- [ ] **Step 5: Run `mypy app`**
- [ ] **Step 6: Run `pytest -m "not live" -q` and record exact pass/skip counts**
- [ ] **Step 7: Run Alembic upgrade against a fresh database and upgrade an existing `0002` database to `0003`**
- [ ] **Step 8: Build Docker images and run readiness plus a small public ATS smoke test only if live access remains enabled**
- [ ] **Step 9: Confirm `git diff --check`, inspect the complete diff and verify no `.env`, keys or runtime data are staged**
- [ ] **Step 10: Commit `docs: explain scaled JD acquisition`**
