# Acquisition-Only Multisource Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use `superpowers:executing-plans` to implement this plan task by task and `superpowers:test-driven-development` for every behavior change.

**Goal:** Turn `services/jd-source-hub` into an acquisition-only service that emits a stable 20-field JD contract from Greenhouse, Lever, Ashby, compliant BOSS public pages, and local uploads, while exposing GitHub and paper records as a separate trend-signal contract.

**Architecture:** Keep the existing adapter → fetcher → versioning → outbox pipeline. Adapters perform discovery, retrieval, and deterministic shallow field mapping only. Raw payloads remain in object storage; relational tables contain the 20 business fields, provenance, hashes, and version metadata. JD and trend-signal records have separate domain models, tables, APIs, exports, and Redis Streams so the downstream cleaning/parsing system can consume them without coupling.

**Tech Stack:** Python 3.12, FastAPI, Pydantic v2, SQLAlchemy async, Alembic, PostgreSQL/SQLite tests, Redis Streams, Celery, MinIO/local object storage, httpx, safe Scrapling fetcher, BeautifulSoup, openpyxl, feedparser, pytest, Ruff, mypy.

## Global Constraints

- Do not add semantic cleaning, entity extraction, skill extraction, deduplication across sources, currency conversion, or AI-based classification.
- Never bypass login, CAPTCHA, access controls, paywalls, robots policy, or anti-bot challenges. BOSS collection is restricted to public, authorized pages and must stop with an explicit warning on 401/403/challenge/login responses.
- Every network source keeps a timeout, source-level rate limit, concurrency limit, response-size cap, and optional credentials supplied only by environment variables.
- Store the exact raw response before mapping. Never place credentials, cookies, tokens, or full raw payloads in logs or events.
- All 20 JD fields are always present in API/export records; unavailable values are `null` rather than guessed.
- Write a failing offline test before each implementation change. Live tests stay opt-in.
- Preserve compatibility for existing operational, batch, source, raw-payload, health, and agent endpoints unless the approved contract explicitly supersedes an event.

---

### Task 1: Add the stable JD contract and deterministic shallow mapper

**Files:**

- Create: `services/jd-source-hub/app/domain/jd_record.py`
- Create: `services/jd-source-hub/app/services/lightweight_mapping.py`
- Modify: `services/jd-source-hub/app/domain/raw_jd.py`
- Modify: `services/jd-source-hub/app/adapters/common.py`
- Test: `services/jd-source-hub/tests/unit/test_jd_contract.py`

**Step 1: Write failing contract tests**

Cover these behaviors:

- English API keys are fixed as `job_keyword`, `company_name`, `job_title`, `work_city`, `work_district`, `salary_min_monthly`, `salary_max_monthly`, `job_description`, `education_required`, `experience_required`, `headcount`, `recruitment_type`, `primary_category`, `company_location`, `work_location`, `published_date`, `closing_date`, `published_year`, `closing_year`, and `source`.
- Chinese export aliases match the approved 20 column names and order exactly.
- Missing source values serialize as `null`.
- Date values derive their matching year only after strict date parsing.
- Salary conversion is mechanical: month unchanged, year ÷ 12, week × 52 ÷ 12, day × configured working days; hourly converts only when weekly hours are explicitly present. Currency is preserved in metadata and is never converted.
- `primary_category` accepts only 人工智能, 大数据, 智能系统, 物联网 from configured keyword lists; ambiguous/no-match input remains `null`, while all matched labels are retained in metadata.

Run:

```bash
cd services/jd-source-hub
UV_CACHE_DIR=/tmp/career-starmap-uv uv run pytest tests/unit/test_jd_contract.py -q
```

Expected: fail because the new modules do not exist.

**Step 2: Implement domain models**

Add:

- `JD_FIELDS_EN`, `JD_FIELDS_ZH`, and an ordered alias mapping.
- `JDBusinessFields` with exactly the 20 nullable business fields.
- `JDRecordMeta` containing record/version/source/raw URI/hash/fetch/warning metadata.
- `JDRecord` containing `fields` and `_meta`.
- `RawJDCandidate.business_fields`, `salary_currency`, `salary_interval`, `matched_categories`, and `field_mapping_warnings`, while preserving existing raw/shallow properties during migration.

**Step 3: Implement pure mapping helpers**

Implement pure functions for strict date/year derivation, decimal-safe salary normalization, configured category matching, whitespace-only normalization, and deterministic missing-field reporting. No NLP inference is allowed.

**Step 4: Extend `make_candidate`**

Accept a complete/partial business-field mapping, build the stable contract, and include it in identity/content hashes. Existing adapter calls must continue to work by filling company/title/location/description/source and leaving unknown fields null.

**Step 5: Run focused and regression tests**

```bash
UV_CACHE_DIR=/tmp/career-starmap-uv uv run pytest tests/unit/test_jd_contract.py tests/unit/test_adapters.py tests/unit/test_hash_validation.py -q
UV_CACHE_DIR=/tmp/career-starmap-uv uv run ruff check app/domain app/services/lightweight_mapping.py app/adapters/common.py tests/unit/test_jd_contract.py
```

Expected: pass.

**Step 6: Commit**

```bash
git add services/jd-source-hub/app/domain services/jd-source-hub/app/services/lightweight_mapping.py services/jd-source-hub/app/adapters/common.py services/jd-source-hub/tests/unit/test_jd_contract.py
git commit -m "feat: add stable JD acquisition contract"
```

---

### Task 2: Persist JD fields, signal records, upload status, and routed outbox events

**Files:**

- Modify: `services/jd-source-hub/app/models/tables.py`
- Modify: `services/jd-source-hub/app/services/versioning.py`
- Modify: `services/jd-source-hub/app/services/outbox.py`
- Modify: `services/jd-source-hub/app/core/config.py`
- Create: `services/jd-source-hub/migrations/versions/0002_acquisition_contracts.py`
- Modify: `services/jd-source-hub/tests/integration/test_versioning_outbox.py`
- Create: `services/jd-source-hub/tests/integration/test_acquisition_models.py`

**Step 1: Write failing persistence tests**

Verify:

- A candidate creates a `RawJobVersion` containing every JD business field plus provenance fields.
- A changed business field creates exactly one new version; unchanged content does not.
- JD persistence creates a schema `2.0` `jd.collected` event routed to `jd.collected.events` with identifiers and small metadata only.
- `DataSource.data_kind` distinguishes `jd` and `trend_signal`.
- `TrendSignal`, `TrendSignalVersion`, and `UploadBatch` can be created with required unique/index constraints.
- `OutboxEvent.stream_name` routes mixed pending events to their configured Redis Streams.

Run the new tests and confirm failure before implementation.

**Step 2: Extend SQLAlchemy models**

- Add the 20 JD columns and acquisition metadata columns to `RawJobVersion`; add searchable latest-value columns to `RawJob` where needed by query filters.
- Add `DataSource.data_kind` with default `jd`.
- Add `OutboxEvent.stream_name`.
- Add `TrendSignal`/`TrendSignalVersion` with source identity, title/summary/keywords/authors/dates/categories/popularity/raw URI/hashes/version timestamps.
- Add `UploadBatch` with filename, storage URI, status, total/accepted/rejected counts, bounded error JSON, and timestamps.
- Add indexes for source, category, city, publication year, latest timestamp, and signal type/date.

**Step 3: Add Alembic migration**

Write an explicit upgrade/downgrade migration for all new columns, tables, constraints, and indexes. Backfill existing JD rows with null business fields, source from the linked data source, and stream defaults without deleting old data.

**Step 4: Update versioning and outbox routing**

- Persist all candidate fields and metadata in the same transaction as the version and outbox event.
- Replace the internal `cleaning.requested` promise with the externally consumable `jd.collected` schema 2.0 event.
- Keep `raw_job.created`/`raw_job.updated` only if required by existing compatibility tests, routed to the legacy operational stream.
- Publish each outbox row to its own `stream_name`; create consumer groups for the JD and signal streams.

**Step 5: Run migration/persistence regression tests and commit**

```bash
UV_CACHE_DIR=/tmp/career-starmap-uv uv run pytest tests/integration/test_acquisition_models.py tests/integration/test_versioning_outbox.py -q
UV_CACHE_DIR=/tmp/career-starmap-uv uv run alembic upgrade head
UV_CACHE_DIR=/tmp/career-starmap-uv uv run ruff check app/models app/services/versioning.py app/services/outbox.py migrations tests/integration
git add services/jd-source-hub/app services/jd-source-hub/migrations services/jd-source-hub/tests/integration
git commit -m "feat: persist acquisition contracts and route events"
```

---

### Task 3: Add Ashby and enrich Greenhouse, Lever, and compliant BOSS mapping

**Files:**

- Create: `services/jd-source-hub/app/adapters/ashby.py`
- Modify: `services/jd-source-hub/app/adapters/greenhouse.py`
- Modify: `services/jd-source-hub/app/adapters/lever.py`
- Modify: `services/jd-source-hub/app/adapters/boss_public.py`
- Modify: `services/jd-source-hub/app/adapters/factory.py`
- Modify: `services/jd-source-hub/app/adapters/registry.py`
- Add fixtures under: `services/jd-source-hub/tests/fixtures/`
- Modify: `services/jd-source-hub/tests/unit/test_adapters.py`
- Modify: `services/jd-source-hub/tests/unit/test_scrapling_fetcher.py`

**Step 1: Write failing adapter fixture tests**

- Greenhouse maps available metadata into the 20-field contract.
- Lever maps workplace/location, commitment, dates, description, and optional salary fields.
- Ashby discovers from `https://api.ashbyhq.com/posting-api/job-board/{board}` with compensation enabled and maps location, employment type, dates, description, and compensation mechanically.
- BOSS maps only fields present in a supplied public HTML fixture and refuses CAPTCHA/login/401/403 fixtures.
- Every adapter stores the original response and leaves absent values null.

**Step 2: Implement Ashby public adapter**

Use the official public job posting API. Accept only a validated board identifier or an explicitly allowlisted URL; never accept an arbitrary fetch URL. Reuse HTTP timeout/rate/concurrency/size controls.

**Step 3: Enrich existing ATS adapters**

Pass explicit business fields to `make_candidate`; do not invent values. Keep source IDs and source URLs deterministic.

**Step 4: Keep BOSS collection compliant**

Use the existing safe Scrapling wrapper or normal browser fetcher with detectable identity and no stealth options. Keep robots checking and immediately stop on challenge/login/access-denied pages. Add bounded CSS/JSON-LD extraction only from public response content.

**Step 5: Register adapters, run tests, and commit**

```bash
UV_CACHE_DIR=/tmp/career-starmap-uv uv run pytest tests/unit/test_adapters.py tests/unit/test_scrapling_fetcher.py -q
UV_CACHE_DIR=/tmp/career-starmap-uv uv run ruff check app/adapters tests/unit/test_adapters.py tests/unit/test_scrapling_fetcher.py
git add services/jd-source-hub/app/adapters services/jd-source-hub/tests
git commit -m "feat: add Ashby and enrich public JD adapters"
```

---

### Task 4: Implement safe multi-record local upload

**Files:**

- Modify: `services/jd-source-hub/app/adapters/file_import.py`
- Create: `services/jd-source-hub/app/services/uploads.py`
- Create: `services/jd-source-hub/app/api/v1/uploads.py`
- Modify: `services/jd-source-hub/app/main.py`
- Create: `services/jd-source-hub/tests/unit/test_file_import_rows.py`
- Create: `services/jd-source-hub/tests/integration/test_upload_api.py`

**Step 1: Write failing parser and API tests**

Test CSV, XLSX, JSON array, JSONL, and ZIP containing only allowed formats. Verify all rows are imported, Chinese/English approved headers map deterministically, unknown columns remain only in the raw payload, invalid rows are counted, and unsafe paths/encrypted ZIPs/excessive file counts/uncompressed sizes/nesting are rejected.

Test `POST /api/v1/uploads/jds` and `GET /api/v1/uploads/{upload_id}` with a SQLite database and local storage. Ensure original upload bytes are stored once, each accepted row receives a stable source ID/version/event, and response errors are bounded.

**Step 2: Refactor file parser**

Expose a pure `parse_records(filename, bytes) -> list[dict]` path with format/size/ZIP guards. Keep legacy single-target behavior compatible by delegating to the multi-record parser.

**Step 3: Implement upload service and router**

- Accept one multipart file plus optional keyword/category hints.
- Create an `UploadBatch`, store the original payload, map each row, call the same versioning service, then finalize accepted/rejected counts.
- Use a configured local-upload `DataSource`; do not allow source spoofing from arbitrary row values.
- Return `202` with upload ID and status URL; status endpoint returns counts and bounded errors.

**Step 4: Run tests and commit**

```bash
UV_CACHE_DIR=/tmp/career-starmap-uv uv run pytest tests/unit/test_file_import_rows.py tests/integration/test_upload_api.py -q
UV_CACHE_DIR=/tmp/career-starmap-uv uv run ruff check app/adapters/file_import.py app/services/uploads.py app/api/v1/uploads.py tests
git add services/jd-source-hub/app services/jd-source-hub/tests services/jd-source-hub/pyproject.toml services/jd-source-hub/uv.lock
git commit -m "feat: add safe multi-record JD uploads"
```

---

### Task 5: Implement GitHub, arXiv, and OpenAlex trend signals separately from JDs

**Files:**

- Create: `services/jd-source-hub/app/domain/trend_signal.py`
- Create: `services/jd-source-hub/app/adapters/trend_base.py`
- Create: `services/jd-source-hub/app/adapters/github_search.py`
- Create: `services/jd-source-hub/app/adapters/papers.py`
- Create: `services/jd-source-hub/app/services/trend_versioning.py`
- Modify: `services/jd-source-hub/app/workers/tasks.py`
- Create: `services/jd-source-hub/tests/unit/test_trend_adapters.py`
- Create: `services/jd-source-hub/tests/integration/test_trend_versioning.py`

**Step 1: Write failing fixture tests**

Cover GitHub repository/search response mapping, arXiv Atom mapping, OpenAlex JSON mapping, deterministic IDs/content hashes, optional popularity, raw storage URI, and a `trend_signal.collected` schema 1.0 event routed to `trend_signal.collected.events`.

**Step 2: Implement trend domain and adapters**

- `TrendSignalCandidate` contains signal type, title, summary, keywords, author/org, published/updated dates, configured category matches, popularity, source URL/name/record ID, raw URI, hashes, warnings, and fetched time.
- GitHub uses official REST Search with optional `GITHUB_TOKEN`; never log/auth-echo it and honor response rate-limit headers.
- arXiv uses the official Atom API with at least the configured polite delay between sequential calls.
- OpenAlex uses the official API with optional polite-pool identity from environment configuration.
- Search queries are generated only from configured four-theme keyword lists; results are signals, never JD records.

**Step 3: Add signal versioning and worker branch**

Route `DataSource.data_kind == trend_signal` through the trend adapter/versioning path while keeping normal JDs unchanged. Version and outbox writes share one transaction.

**Step 4: Run tests and commit**

```bash
UV_CACHE_DIR=/tmp/career-starmap-uv uv run pytest tests/unit/test_trend_adapters.py tests/integration/test_trend_versioning.py -q
UV_CACHE_DIR=/tmp/career-starmap-uv uv run ruff check app/domain app/adapters app/services app/workers tests
git add services/jd-source-hub/app services/jd-source-hub/tests
git commit -m "feat: collect GitHub and paper trend signals"
```

---

### Task 6: Expose unified/per-source JD feeds, signal feeds, history, and exports

**Files:**

- Create: `services/jd-source-hub/app/api/v1/serialization.py`
- Create: `services/jd-source-hub/app/api/v1/jds.py`
- Create: `services/jd-source-hub/app/api/v1/signals.py`
- Modify: `services/jd-source-hub/app/main.py`
- Create: `services/jd-source-hub/tests/integration/test_jd_feed_api.py`
- Create: `services/jd-source-hub/tests/integration/test_signal_feed_api.py`

**Step 1: Write failing API tests**

Verify:

- `GET /api/v1/jds` supports `source`, `keyword`, `primary_category`, `city`, `published_year`, `offset`, `limit`, and `include_history`; latest versions are default.
- `GET /api/v1/jds/{record_id}` exposes business fields and `_meta`.
- `/api/v1/feeds/{greenhouse|lever|ashby|boss|local}/jds` hard-filters source and cannot be overridden by query parameters.
- JD JSON defaults to English keys; `field_style=zh` returns approved Chinese keys.
- JD JSONL/CSV export uses the stable ordered contract; Chinese CSV includes a UTF-8 BOM.
- `/api/v1/signals/github` and `/api/v1/signals/papers` return only signal records and support JSONL/CSV export.
- Pagination bounds prevent unbounded database reads and response sizes.

**Step 2: Implement serializers and query routers**

Build one serializer per contract and share it across list/detail/export routes. Query `RawJob` joined to the selected `RawJobVersion`; when history is requested, return version records without performing cross-source deduplication.

**Step 3: Register routers, run tests, and commit**

```bash
UV_CACHE_DIR=/tmp/career-starmap-uv uv run pytest tests/integration/test_jd_feed_api.py tests/integration/test_signal_feed_api.py tests/integration/test_api.py -q
UV_CACHE_DIR=/tmp/career-starmap-uv uv run ruff check app/api app/main.py tests/integration
git add services/jd-source-hub/app/api services/jd-source-hub/app/main.py services/jd-source-hub/tests/integration
git commit -m "feat: expose JD and trend signal feeds"
```

---

### Task 7: Configure all approved channels, document setup, and verify the whole service

**Files:**

- Modify: `services/jd-source-hub/app/core/config.py`
- Modify: `services/jd-source-hub/scripts/seed_sources.py`
- Modify: `services/jd-source-hub/configs/source_catalog.yaml`
- Modify: `services/jd-source-hub/.env.example`
- Modify: `services/jd-source-hub/README.md`
- Modify: `services/jd-source-hub/NEEDS_USER_INPUT.md`
- Modify: `services/jd-source-hub/docs/api.md`
- Modify: `services/jd-source-hub/docs/adapters.md`
- Modify: `services/jd-source-hub/docs/outbox-and-streams.md`
- Modify: `services/jd-source-hub/docs/compliance.md`
- Modify: `services/jd-source-hub/docs/next-agent-integration.md`
- Modify/create relevant source-catalog and configuration tests.

**Step 1: Write failing configuration tests**

Require the source catalog and seed data to include Greenhouse, Lever, Ashby, BOSS public, local upload, GitHub, arXiv, and OpenAlex with correct `data_kind`, enabled/disabled safety defaults, and no embedded secret.

**Step 2: Add configuration and dependency support**

- Add `openpyxl` for XLSX input and refresh `uv.lock`.
- Add optional `GITHUB_TOKEN`, OpenAlex identity, theme keyword configuration, salary working-day defaults, stream names, upload limits, and public BOSS allowlists to `.env.example`/settings.
- Seed public ATS demo boards that are genuinely public; enable BOSS only after the user supplies an authorized public URL/allowlist. Local upload is enabled without credentials. GitHub/arXiv/OpenAlex can be enabled with safe public quotas, while optional credentials improve permitted capacity.

**Step 3: Document beginner setup and downstream integration**

Document exact copy/paste commands for environment setup, Docker services, migrations, seeding, API start, worker start, API docs, uploads, per-source queries, exports, and stopping. In `NEEDS_USER_INPUT.md`, separate required values from optional values and explain how to obtain each without exposing secrets. Explain that GitHub/papers are trend signals, BOSS is public/compliant only, and collection does no data cleaning.

**Step 4: Run complete verification**

```bash
cd services/jd-source-hub
UV_CACHE_DIR=/tmp/career-starmap-uv uv sync --all-extras
UV_CACHE_DIR=/tmp/career-starmap-uv uv run ruff check .
UV_CACHE_DIR=/tmp/career-starmap-uv uv run ruff format --check .
UV_CACHE_DIR=/tmp/career-starmap-uv uv run mypy app
UV_CACHE_DIR=/tmp/career-starmap-uv uv run pytest -m "not live" -q
UV_CACHE_DIR=/tmp/career-starmap-uv uv run alembic upgrade head
```

Expected: all commands exit 0. If Docker is available, also run the documented local smoke test against PostgreSQL, Redis, and MinIO without contacting live job sites.

**Step 5: Review scope and finish the branch**

- Confirm `git diff --check` has no whitespace errors.
- Confirm no secret or user-generated runtime artifact is staged.
- Confirm all approved sources and only the approved acquisition behavior are present.
- Use `superpowers:verification-before-completion`, then `superpowers:finishing-a-development-branch` to present the verified branch outcome.

**Step 6: Commit documentation/configuration**

```bash
git add services/jd-source-hub
git commit -m "docs: configure and explain multisource acquisition"
```
