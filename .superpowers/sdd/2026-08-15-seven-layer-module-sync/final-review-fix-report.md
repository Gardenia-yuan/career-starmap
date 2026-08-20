# Final whole-branch review fix report

Base: `6935c09`

## Outcome

All four Important findings were fixed one at a time with behavior-first RED/GREEN cycles. The 21 flagged governance files were normalized to one terminal newline. No global constraint was relaxed: the existing FastAPI routes/envelopes and review/evidence/publication gates remain in place, and no historical output tree or unrelated file was changed.

## Finding 1 — evidence scope validation

### RED

Command:

```bash
UV_CACHE_DIR=/private/tmp/career-starmap-uv-cache uv run pytest -q \
  tests/test_candidate_pipeline_adapter.py::test_candidate_evidence_ids_are_limited_to_discovery_records \
  tests/test_closed_loop_system.py::ClosedLoopServiceTests::test_discovery_governance_uses_actual_evidence_records
```

Result: exit 1, `2 failed`. The adapter returned `fabricated_ev`, and `ClosedLoopService` raised `ValueError: too many values to unpack (expected 2)` when the test supplied the desired candidate-specific actual-evidence map.

### Fix

- `CandidatePipelineAdapter` now derives candidate evidence IDs exclusively from supplied discovery evidence records, normalized and sorted.
- `_discover_new_jobs` retains the actual records returned by `evaluate_cluster`, keyed by candidate ID.
- `ClosedLoopService` passes those actual records to the adapter instead of manufacturing records from candidate assertions.
- Legacy blank/whitespace fixtures now place expected IDs in the trusted record collection.

### GREEN

The RED command passed: `2 passed, 1 warning`. The surrounding suites then passed: `31 passed, 1 warning` for `tests/test_candidate_pipeline_adapter.py tests/test_closed_loop_system.py`.

## Finding 2 — dependency evidence correctness

### RED

Command:

```bash
UV_CACHE_DIR=/private/tmp/career-starmap-uv-cache uv run pytest -q \
  tests/test_skill_dependency.py::test_default_routes_exclude_unrelated_association_skills \
  tests/test_skill_dependency.py::test_association_skills_remain_available_when_directly_requested
```

Result: exit 1, `4 failed, 4 passed`. LangChain, LangGraph, Milvus, and Apache Hudi routes all contained one or more of `NGS`, `SDK`, `SAS`, and `MNN`.

### Fix

- Removed five reversed/association-only relations: `SAS -> Machine Learning`, `NGS -> Python`, `SDK -> Python`, `MNN -> Deep Learning`, and `MNN -> C++`.
- Updated both runtime JSON and TOML representations, removing the matching evidence blocks.
- Updated JSON metadata to `236` relations and `219` covered skills, with the four now-uncovered association skills listed explicitly.
- Updated the pre-existing exact route fixtures to the corrected deterministic topology.
- Directly requested NGS/SDK/SAS/MNN targets remain available as single-step routes.

### GREEN

`tests/test_skill_dependency.py` passed: `12 passed`. A catalog consistency check confirmed `relation_count == len(relations) == 236`. The corrected full LearningPathService routes passed independently: `4 passed`.

## Finding 3 — governance CLI output safety

### RED

Command:

```bash
UV_CACHE_DIR=/private/tmp/career-starmap-uv-cache uv run pytest -q \
  tests/test_job_governance_plan.py::JobGovernancePlanTests::test_output_directory_rejects_repository_root \
  tests/test_job_governance_plan.py::JobGovernancePlanTests::test_output_directory_rejects_an_input_ancestor \
  tests/test_job_governance_plan.py::JobGovernancePlanTests::test_output_directory_rejects_non_empty_directory
```

Result: exit 1, `3 failed`; the production module had no `validate_output_dir` boundary.

### Fix

Before `mkdir` or `write_text`, the CLI now resolves and rejects:

- the repository root;
- an output path equal to or ancestral to any structured/discovery/dictionary/config input;
- an existing non-directory path;
- any non-empty output directory.

A missing directory or existing empty dedicated directory remains valid. The non-empty test also proves its existing file is preserved.

### GREEN

`tests/test_job_governance_plan.py` passed: `5 passed`.

## Finding 4 — remote publication retry and idempotency

### RED

Command:

```bash
UV_CACHE_DIR=/private/tmp/career-starmap-uv-cache uv run pytest -q \
  tests/test_closed_loop_system.py::ClosedLoopApiTests::test_configured_kg_success_is_not_imported_twice \
  tests/test_closed_loop_system.py::ClosedLoopApiTests::test_failed_remote_publication_retries_and_updates_same_audit \
  tests/test_closed_loop_system.py::ClosedLoopApiTests::test_concurrent_publication_requests_share_one_remote_import
```

Result: exit 1, `3 failed`. A successful repeat made two remote calls; failure then success left the local row `failed`; concurrent requests both called the remote and raced into the SQLite unique constraint.

### Fix

- `GraphPublicationStore.reserve` uses `BEGIN IMMEDIATE` to create or update the unique review/version audit before remote I/O.
- New configured attempts are recorded as `pending`; already imported attempts are no-ops; failed or previously unconfigured rows reserve a new attempt on the same publication ID.
- `complete_remote` atomically records `imported` or `failed` on that row.
- `attempt_count` and `updated_at` are additive audit fields; initialization migrates the previous table shape in place.
- Concurrent followers observe `pending` and wait for the owner result rather than issuing another import.
- `writes_performed` is true only for the reservation owner/local creator or an actual retry, and false for successful repeats/followers.
- The controlled HTTP tests use a real HTTPX async client with `MockTransport`, isolating only the external KG boundary.

### GREEN

The RED command passed: `3 passed, 1 warning`. The surrounding closed-loop/showcase/platform API suites passed: `33 passed, 1 warning`. A manual old-schema initialization check printed `legacy graph publication schema migration: ok`.

## Mechanical cleanup

Removed the extra EOF blank line from exactly these 21 files:

```text
src/agent_governance/ability_schemas.py
src/agent_governance/agents/executor.py
src/agent_governance/evidence/claim_evidence_validator.py
src/agent_governance/evidence/source_independence.py
src/agent_governance/evolution/__init__.py
src/agent_governance/evolution/challenger.py
src/agent_governance/evolution/diagnosis.py
src/agent_governance/evolution/promotion.py
src/agent_governance/evolution/reliability.py
src/agent_governance/experiments/__init__.py
src/agent_governance/graph/mock_workflow.py
src/agent_governance/orchestration/__init__.py
src/agent_governance/orchestration/artifacts.py
src/agent_governance/orchestration/readiness.py
src/agent_governance/orchestration/schemas.py
src/agent_governance/tools/__init__.py
src/agent_governance/tools/cache.py
src/agent_governance/tools/candidate_tools.py
src/agent_governance/tools/evidence_tools.py
src/agent_governance/tools/position_tools.py
src/agent_governance/tools/source_tools.py
```

## Final verification

Focused bundle:

```bash
.venv/bin/pytest \
  tests/test_candidate_pipeline_adapter.py \
  tests/test_closed_loop_system.py \
  tests/test_skill_dependency.py \
  tests/test_job_governance_plan.py \
  tests/test_learning_path_features.py -q
```

Result: `59 passed, 1 warning in 1.10s`.

Root:

```bash
.venv/bin/pytest tests -q
```

Result: `438 passed, 3 deselected, 1 warning in 5.02s`.

JD Source Hub, from `services/jd-source-hub`:

```bash
.venv/bin/pytest tests -q
```

Result: `133 passed, 2 skipped in 4.08s`.

RAG job definition, from `services/rag-job-definition`:

```bash
PYTHONPATH=. ../../.venv/bin/pytest tests -q
```

Result: `15 passed in 1.89s`.

Knowledge graph, from `services/knowledge-graph`:

```bash
PYTHONPATH=. ../../.venv/bin/pytest tests -q
```

Result: `74 passed, 1 warning in 8.49s`.

Hygiene:

```bash
node --check src/platform/static/app.js
git diff --check
git diff --check 7f3d3b2..HEAD
```

All exited 0 with no output. The committed-range check was run after the implementation and generated-bytecode cleanup commits; `git status --short` was also empty.

## Files changed

- Evidence/provenance: `src/integration/candidate_pipeline_adapter.py`, `src/platform/closed_loop.py`, and their tests.
- Dependency relevance: `data/learn_path_analysis/skill_dependencies_evidence.json`, `data/skills_dependency.toml`, `tests/test_skill_dependency.py`, `tests/test_learning_path_features.py`.
- CLI safety: `src/discovery/job_governance_main.py`, `tests/test_job_governance_plan.py`.
- Publication semantics: `src/platform/graph_store.py`, `src/platform/api.py`, `tests/test_closed_loop_system.py`.
- Mechanical cleanup: the 21 files listed above.

## Concerns

No blocking concern. Verification retains the pre-existing FastAPI/Starlette `httpx` deprecation warning, and the JD Source Hub suite retains its two expected skips. No test accessed a real external service.
