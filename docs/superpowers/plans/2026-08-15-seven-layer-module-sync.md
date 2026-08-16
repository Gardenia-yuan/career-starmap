# Seven-Layer Module Sync Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Migrate the latest candidate-pipeline and resume/learning-path technology into the current seven-layer main architecture while preserving the unified FastAPI platform and fancy frontend.

**Architecture:** Treat commits `686350c` (`candidate-main-pipeline-v1`) and `c1ac0c4` (`feat/rag-module`) as pinned source references, not merge targets. Port algorithms into current `src/` package boundaries, translate their outputs through thin integration adapters, and keep existing versioned contracts, review gates, graph publishing, API routes, and the `8080` frontend authoritative.

**Tech Stack:** Python 3.12+, FastAPI, Pydantic v2, pytest, vanilla JavaScript, HTML/CSS, Playwright, optional NumPy/LLM/MinerU integrations.

## Global Constraints

- Preserve the current FastAPI entrypoint and port `8080`; do not restore the Streamlit runtime.
- Preserve all existing API paths and response semantics; new response fields must be optional and additive.
- Keep candidate jobs, skills, and ability changes behind evidence validation and human review.
- Do not import source-branch repository cleanup, archive deletion, duplicate-tree deletion, or unrelated competition packaging.
- Do not stage the user's existing uncommitted example JSON, uploads, dataset scripts, or dataset tests.
- Resume source text must remain request-scoped and must not be persisted to graph, run, or audit storage.
- Missing LLM, embedding, or MinerU services must retain a deterministic local fallback.
- Use `apply_patch` for file edits and use Impeccable plus browser testing for frontend changes.

---

### Task 1: Isolate the integration and establish module-specific baselines

**Files:**
- Reference: `docs/superpowers/specs/2026-08-15-seven-layer-module-sync-design.md`
- Reference: `pyproject.toml`
- Reference: `services/jd-source-hub/pyproject.toml`
- Reference: `services/rag-job-definition/pyproject.toml`
- Reference: `services/knowledge-graph/tests/`

**Interfaces:**
- Consumes: `main` at or after `686a8a2`, source refs `686350c` and `c1ac0c4`.
- Produces: isolated branch `integration/seven-layer-module-sync` with recorded baseline commands.

- [ ] **Step 1: Stop the preview server and create an isolated branch from current main**

Run environment detection first:

```bash
git rev-parse --git-dir
git rev-parse --git-common-dir
git branch --show-current
git status -sb
git check-ignore -q .worktrees
```

Create or reuse `.worktrees/seven-layer-module-sync`, ensuring the main checkout's unrelated changes remain untouched.

- [ ] **Step 2: Verify the focused root baseline**

Run:

```bash
.venv/bin/pytest tests/test_product_ui.py tests/test_platform_static.py tests/test_platform_api.py tests/test_platform_integration.py tests/test_closed_loop_system.py tests/test_jd_matcher.py tests/test_matching_evaluation.py tests/test_learning_planner.py tests/test_learning_api.py -q
```

Expected: the selected current-main tests pass.

- [ ] **Step 3: Verify module suites in isolated import contexts**

Run:

```bash
.venv/bin/pytest services/rag-job-definition/tests -q
services/jd-source-hub/.venv/bin/pytest services/jd-source-hub/tests -q
.venv/bin/pytest services/knowledge-graph/tests -q
```

Expected: each module reports its own baseline independently. Do not run nested service tests in the same Python process when both expose a top-level `app` package.

---

### Task 2: Port the evidence-governed candidate engine

**Files:**
- Create: `src/agent_governance/` from source ref `686350c`
- Create: `config/agent_governance_v1.json`
- Create: `config/phase5_5_semantic_baseline_v1.json`
- Create: `config/phase6_governance_rules_v2.json`
- Create: `tests/test_agent_governance_integration.py`
- Port and adapt: candidate tests named `test_phase5_semantic_enrichment.py`, `test_phase5_5_existing_role_semantic_baseline.py`, `test_phase6_frozen_governance.py`, `test_phase6_1_governance_recalibration.py`, `test_phase6_2_human_review_queue.py`, and `test_phase7_existing_position_dual_channel.py`

**Interfaces:**
- Consumes: normalized evidence rows, frozen candidate IDs, `src.common.deepseek_client` and the current review boundary.
- Produces: `GovernanceBundle`, `EvidenceRecord`, `ClaimEvidenceLink`, review queue records, and dual-channel ability-update bundles without formal writes.

- [ ] **Step 1: Port and adapt the governance tests before production code**

First copy the source assertions into the current `tests/` package while replacing hard-coded historical output paths with `tmp_path` fixtures. Retain assertions for evidence scoping, immutable candidates, no formal dictionary writes, stable IDs, generic governance thresholds, review validation, and dual-channel ability updates. Then create `tests/test_agent_governance_integration.py` with a minimal schema-boundary test:

```python
import pytest

from src.agent_governance.schemas import EvidenceRecord, EvidenceType


def test_evidence_record_requires_exactly_one_subject() -> None:
    with pytest.raises(ValueError, match="必须且只能设置"):
        EvidenceRecord(
            evidence_id="ev_a",
            candidate_id="candidate_a",
            change_id="change_a",
            jd_id="jd_a",
            evidence_type=EvidenceType.SKILL,
            evidence_text="Python",
            duplicate_cluster_id="cluster_a",
        )
```

- [ ] **Step 2: Run the complete governance test set and confirm the missing-package failures**

Run:

```bash
.venv/bin/pytest tests/test_agent_governance_integration.py tests/test_phase5_semantic_enrichment.py tests/test_phase5_5_existing_role_semantic_baseline.py tests/test_phase6_frozen_governance.py tests/test_phase6_1_governance_recalibration.py tests/test_phase6_2_human_review_queue.py tests/test_phase7_existing_position_dual_channel.py -q
```

Expected: FAIL because `src.agent_governance` is absent on current main.

- [ ] **Step 3: Port only the governance runtime and required configuration**

Use `git show 686350c:<path>` as the authoritative source and apply the files with `apply_patch`. Include `src/agent_governance/**`, `config/agent_governance_v1.json`, `config/phase5_5_semantic_baseline_v1.json`, and `config/phase6_governance_rules_v2.json`. Preserve these public exports:

```python
from .schemas import (
    ClaimEvidenceLink,
    EvidenceRecord,
    EvidenceScope,
    GovernanceBundle,
    SourceSupportVector,
)
```

Do not port deletions from commit `4357ff9` or documentation/competition asset rewrites from `c77806b` and `686350c`.

- [ ] **Step 4: Run the governance suite**

Run:

```bash
.venv/bin/pytest tests/test_agent_governance_integration.py tests/test_phase5_semantic_enrichment.py tests/test_phase5_5_existing_role_semantic_baseline.py tests/test_phase6_frozen_governance.py tests/test_phase6_1_governance_recalibration.py tests/test_phase6_2_human_review_queue.py tests/test_phase7_existing_position_dual_channel.py -q
```

Expected: PASS without network calls or formal graph/dictionary writes.

- [ ] **Step 5: Commit the governance engine**

```bash
git add src/agent_governance config/agent_governance_v1.json config/phase5_5_semantic_baseline_v1.json config/phase6_governance_rules_v2.json tests/test_agent_governance_integration.py tests/test_phase5_semantic_enrichment.py tests/test_phase5_5_existing_role_semantic_baseline.py tests/test_phase6_frozen_governance.py tests/test_phase6_1_governance_recalibration.py tests/test_phase6_2_human_review_queue.py tests/test_phase7_existing_position_dual_channel.py
git commit -m "feat: integrate evidence governed candidate engine"
```

---

### Task 3: Connect semantic discovery and ability evolution to current contracts

**Files:**
- Create: `src/discovery/phase5_semantic_enrichment.py`
- Create: `src/discovery/phase5_5_existing_role_semantic.py`
- Modify: `src/discovery/new_job_discovery.py`
- Modify: `src/analytics/job_ability_evolution.py`
- Create: `src/integration/candidate_pipeline_adapter.py`
- Modify: `src/platform/closed_loop.py`
- Test: `tests/test_candidate_pipeline_adapter.py`
- Test: `tests/test_closed_loop.py`

**Interfaces:**
- Consumes: normalized JD mappings and evidence IDs already used by `ClosedLoopService`.
- Produces: `CandidatePipelineAdapter.enrich_candidate(candidate, evidence_records) -> dict[str, Any]`, `CandidatePipelineAdapter.govern(candidate, evidence_records) -> dict[str, Any]`, and `CandidatePipelineAdapter.ability_updates(records) -> list[dict[str, Any]]`.

- [ ] **Step 1: Write failing adapter tests**

Create `tests/test_candidate_pipeline_adapter.py`:

```python
from src.integration.candidate_pipeline_adapter import CandidatePipelineAdapter


def test_adapter_keeps_generated_candidate_pending_until_review() -> None:
    adapter = CandidatePipelineAdapter()
    candidate = {"candidate_id": "candidate_a", "name": "智能体编排工程师"}
    evidence = [{"evidence_id": "ev_a", "company": "A", "text": "负责智能体编排"}]

    result = adapter.govern(candidate, evidence)

    assert result["candidate_id"] == "candidate_a"
    assert result["review_status"] in {"待人工审核", "pending"}
    assert result["evidence_ids"] == ["ev_a"]
    assert result.get("published") is not True


def test_adapter_emits_candidate_ability_changes() -> None:
    adapter = CandidatePipelineAdapter()
    changes = adapter.ability_updates([
        {"standard_job_name": "算法工程师", "item_name": "Agent", "change_type": "增强", "evidence_ids": ["ev_a"]}
    ])

    assert changes[0]["review_status"] in {"待人工审核", "pending"}
```

- [ ] **Step 2: Run the tests and confirm the adapter is missing**

Run:

```bash
.venv/bin/pytest tests/test_candidate_pipeline_adapter.py -q
```

Expected: FAIL with `ModuleNotFoundError` for `candidate_pipeline_adapter`.

- [ ] **Step 3: Port semantic algorithms and implement the thin adapter**

Port the two semantic modules from `686350c`, then implement the adapter with no storage side effects:

```python
class CandidatePipelineAdapter:
    def enrich_candidate(self, candidate, evidence_records) -> dict[str, Any]:
        evidence_ids = sorted({str(item["evidence_id"]) for item in evidence_records})
        return {**dict(candidate), "evidence_ids": evidence_ids}

    def govern(self, candidate, evidence_records) -> dict[str, Any]:
        enriched = self.enrich_candidate(candidate, evidence_records)
        return {
            **enriched,
            "review_status": "待人工审核",
            "published": False,
            "governance": {"mode": "evidence_scoped", "source_ref": "686350c"},
        }

    def ability_updates(self, records) -> list[dict[str, Any]]:
        return [
            {**dict(record), "review_status": "待人工审核", "published": False}
            for record in records
        ]
```

Use current `evidence_id`, `candidate_id`, `review_status`, and `change_type` names at the boundary. Always retain the source algorithm's decision trace under the additive `governance` field for audit.

- [ ] **Step 4: Wire the adapter into the closed loop**

Update `ClosedLoopService` so discovery output flows through enrichment and governance before review items and graph previews are built. Existing offline behavior must remain available when optional semantic/LLM configuration is absent.

- [ ] **Step 5: Run discovery, evolution, graph, and closed-loop tests**

Run:

```bash
.venv/bin/pytest tests/test_candidate_pipeline_adapter.py tests/test_new_job_discovery.py tests/test_job_dynamics.py tests/test_closed_loop_system.py tests/test_platform_integration.py -q
```

Expected: PASS; candidates and ability changes remain unpublished until review.

- [ ] **Step 6: Commit the candidate pipeline integration**

```bash
git add src/discovery src/analytics/job_ability_evolution.py src/integration/candidate_pipeline_adapter.py src/platform/closed_loop.py tests/test_candidate_pipeline_adapter.py tests/test_new_job_discovery.py tests/test_job_dynamics.py tests/test_closed_loop_system.py
git commit -m "feat: connect governed discovery and ability evolution"
```

---

### Task 4: Port resume JSON/Markdown input and source alignment

**Files:**
- Create: `src/resume/json_import.py`
- Create: `src/resume/source_alignment.py`
- Modify: `src/resume/parser.py`
- Modify: `src/platform/api.py`
- Modify: `src/platform/request_models.py`
- Test: `tests/test_resume_json_import.py`
- Test: `tests/test_resume_source_alignment.py`
- Test: `tests/test_resume_parser.py`

**Interfaces:**
- Consumes: UTF-8/UTF-8-BOM JSON objects, Markdown text, PDF/DOCX/TXT bytes, current `ResumeProfile` schema.
- Produces: `parse_json_bytes(payload: bytes) -> dict[str, Any]`, `ResumeParser.parse_json(payload: Mapping[str, Any]) -> ResumeProfile`, and `evaluate_resume_source(profile, raw_text) -> dict[str, Any]`.

- [ ] **Step 1: Write failing JSON and source-alignment tests**

```python
from src.resume.json_import import parse_json_bytes
from src.resume.source_alignment import evaluate_resume_source


def test_json_import_accepts_utf8_bom_object() -> None:
    assert parse_json_bytes(b"\xef\xbb\xbf{\"skills\": [\"Python\"]}") == {"skills": ["Python"]}


def test_source_alignment_flags_unsupported_skill() -> None:
    report = evaluate_resume_source(
        {"skills": [{"name": "Python"}, {"name": "Kubernetes"}]},
        "技能：Python。",
    )
    assert report["skill_evidence"]["supported"] == 1
    assert report["skill_evidence"]["unsupported"] == 1
```

- [ ] **Step 2: Run the tests and confirm missing modules**

Run:

```bash
.venv/bin/pytest tests/test_resume_json_import.py tests/test_resume_source_alignment.py -q
```

Expected: FAIL because the new modules do not exist.

- [ ] **Step 3: Implement strict JSON import and source alignment**

Adapt `frontend/utils/json_import.py` and `scripts/evaluate_resume_source_alignment.py` from `c1ac0c4` into backend-safe modules. Reject empty input, non-object roots, malformed nested fields, reversed date ranges, and unsupported extracted skills. Do not include raw text in the returned profile.

- [ ] **Step 4: Extend the existing upload route without changing old behavior**

Accept `.json` in `/api/v1/resumes/upload`; dispatch JSON to `ResumeParser.parse_json`, Markdown/TXT to the current text path, and PDF/DOCX to the current extractors. Update request validation and the upload MIME/extension allowlist only.

- [ ] **Step 5: Run resume and API tests**

```bash
.venv/bin/pytest tests/test_resume_json_import.py tests/test_resume_source_alignment.py tests/test_resume_parser.py tests/test_platform_api.py -q
```

Expected: PASS, including the existing PDF/DOCX/TXT/Markdown cases.

- [ ] **Step 6: Commit resume input improvements**

```bash
git add src/resume/json_import.py src/resume/source_alignment.py src/resume/parser.py src/platform/api.py src/platform/request_models.py tests/test_resume_json_import.py tests/test_resume_source_alignment.py tests/test_resume_parser.py
git commit -m "feat: add traceable resume import and alignment"
```

---

### Task 5: Port dependency-aware skill clustering and richer learning paths

**Files:**
- Create: `src/recommendation/skill_dependency.py`
- Create: `src/recommendation/skill_clusterer.py`
- Modify: `src/recommendation/learning_path.py`
- Add or update: `data/learn_path_analysis/skill_dependencies_evidence.json`
- Add: `data/learn_path_analysis/skill_description_evidence.json`
- Update: `data/learn_path_analysis/learning_resources_evidence.json`
- Test: `tests/test_skill_dependency.py`
- Test: `tests/test_skill_clusterer.py`
- Test: `tests/test_learning_path_features.py`
- Test: `tests/test_learning_path.py`

**Interfaces:**
- Consumes: missing skills, mastered skills, dependency evidence, optional embeddings, skill descriptions, and learning resources.
- Produces: `SkillDependencyResolver.topological_route(targets, current_skills) -> list[str]`, `ConstrainedSkillClusterer.cluster(ordered_skills) -> list[list[str]]`, and additive `groups`, `dependency_edges`, `features`, and `resources` in `LearningPath.to_dict()` while preserving `steps`.

- [ ] **Step 1: Write dependency and clustering tests**

```python
from src.recommendation.skill_dependency import SkillDependencyResolver


def test_route_places_prerequisite_before_target(tmp_path) -> None:
    resolver = SkillDependencyResolver.from_relations([
        {"prerequisite": "Python", "dependent": "FastAPI"},
    ])
    assert resolver.topological_route(["FastAPI"], []) == ["Python", "FastAPI"]


def test_route_rejects_cycle() -> None:
    resolver = SkillDependencyResolver.from_relations([
        {"prerequisite": "A", "dependent": "B"},
        {"prerequisite": "B", "dependent": "A"},
    ])
    try:
        resolver.topological_route(["A"], [])
    except ValueError as exc:
        assert "Cyclic dependency" in str(exc)
    else:
        raise AssertionError("expected cycle validation error")
```

Port the two constrained-clustering assertions from `c1ac0c4:tests/test_skill_clusterer.py` unchanged except for the import path.

- [ ] **Step 2: Run tests and confirm missing dependency implementation**

```bash
.venv/bin/pytest tests/test_skill_dependency.py tests/test_skill_clusterer.py -q
```

Expected: FAIL because the new recommendation modules are absent.

- [ ] **Step 3: Port resolver, clusterer, and necessary evidence assets**

Adapt `c1ac0c4:app/services/skill_dependency.py` and `c1ac0c4:app/agents/skill_clusterer.py` to the `src.recommendation` namespace. Keep cycle rejection, transitive prerequisite expansion, deterministic order, cosine fallback, and DAG-preserving cluster merges.

- [ ] **Step 4: Extend `LearningPathService` additively**

Keep current `LearningPath.steps` and add optional serialized fields:

```python
groups: list[dict[str, Any]]
dependency_edges: list[dict[str, str]]
features: dict[str, dict[str, Any]]
resources: dict[str, list[dict[str, Any]]]
```

When embeddings are missing, group by current deterministic phase ordering. When descriptions/resources are missing, emit empty mappings rather than failing the path.

- [ ] **Step 5: Run recommendation and matching regressions**

```bash
.venv/bin/pytest tests/test_skill_dependency.py tests/test_skill_clusterer.py tests/test_learning_path_features.py tests/test_learning_planner.py tests/test_learning_api.py tests/test_jd_matcher.py tests/test_matching_evaluation.py -q
```

Expected: PASS; previous `steps` assertions remain valid and new groups respect prerequisites.

- [ ] **Step 6: Commit learning-path technology**

```bash
git add src/recommendation data/learn_path_analysis tests/test_skill_dependency.py tests/test_skill_clusterer.py tests/test_learning_path_features.py tests/test_learning_planner.py tests/test_learning_api.py tests/test_jd_matcher.py tests/test_matching_evaluation.py
git commit -m "feat: add dependency aware learning paths"
```

---

### Task 6: Expose new capabilities through the unified API and fancy frontend

**Files:**
- Modify: `src/platform/service.py`
- Modify: `src/platform/request_models.py`
- Modify: `src/platform/api.py`
- Modify: `src/platform/static/index.html`
- Modify: `src/platform/static/app.js`
- Modify: `src/platform/static/styles.css`
- Modify: `tests/test_platform_api.py`
- Modify: `tests/test_platform_static.py`
- Modify: `tests/test_product_ui.py`
- Create: `tests/test_seven_layer_sync.py`

**Interfaces:**
- Consumes: additive learning-path fields and governed candidate/ability results from Tasks 3–5.
- Produces: unchanged `/api/v1/matches/diagnose` and `/api/v1/learning-paths` routes with additive data, and an accessible dependency graph plus grouped learning stages in the existing diagnosis workspace.

- [ ] **Step 1: Add failing platform contract tests**

```python
def test_diagnosis_contains_dependency_aware_learning_path(client):
    response = client.post("/api/v1/matches/diagnose", json={
        "resume_profile": {"skills": ["Python"]},
        "target_role": {
            "role_name": "RAG 工程师",
            "required_skills": [{"skill": "RAG", "status": "已验证"}],
        },
    })
    assert response.status_code == 200
    path = response.json()["data"]["learning_path"]
    assert "steps" in path
    assert "groups" in path
    assert "dependency_edges" in path
```

Add static-contract assertions for `skill-dependency-graph`, `learning-groups`, accessible labels, and no new Streamlit entrypoint.

- [ ] **Step 2: Run contract tests and confirm new fields/elements are absent**

```bash
.venv/bin/pytest tests/test_platform_api.py tests/test_platform_static.py tests/test_product_ui.py tests/test_seven_layer_sync.py -q
```

Expected: FAIL on the new groups/dependency UI contract.

- [ ] **Step 3: Wire services and request models**

Instantiate dependency/catalog services once in `PlatformService`. Keep route names and old fields unchanged. Map dependency cycle errors to `422`, unavailable optional services to explicit `503`, and malformed imports to `400`/`422` without returning stack traces.

- [ ] **Step 4: Extend the diagnosis workspace**

Use the existing visual tokens and graph language. Add one SVG/DOM dependency canvas and grouped learning sections; render only response data. Keep keyboard focus, `aria-live`, 44px controls, reduced-motion support, and 390px no-overflow behavior.

- [ ] **Step 5: Run Impeccable and frontend checks**

Run the Impeccable detector once for this implementation after all frontend edits, fix findings in one batch, then run:

```bash
node --check src/platform/static/app.js
git diff --check
.venv/bin/pytest tests/test_platform_api.py tests/test_platform_static.py tests/test_product_ui.py tests/test_seven_layer_sync.py -q
```

Expected: all commands exit `0`.

- [ ] **Step 6: Commit platform and UI integration**

```bash
git add src/platform tests/test_platform_api.py tests/test_platform_static.py tests/test_product_ui.py tests/test_seven_layer_sync.py
git commit -m "feat: surface synced modules in unified platform"
```

---

### Task 7: Verify all seven layers, update documentation, merge, and push main

**Files:**
- Modify: `README.md`
- Modify: `docs/architecture/INTEGRATED_SYSTEM.md`
- Modify: `docs/deployment.md` when new optional data/config paths require it
- Modify: `pyproject.toml` root pytest collection boundaries

**Interfaces:**
- Consumes: all previous task outputs.
- Produces: reproducible seven-layer verification, updated architecture docs, and a pushed `main` without unrelated working-tree changes.

- [ ] **Step 1: Run focused seven-layer verification**

```bash
.venv/bin/pytest tests/test_agent_governance_integration.py tests/test_candidate_pipeline_adapter.py tests/test_resume_json_import.py tests/test_resume_source_alignment.py tests/test_skill_dependency.py tests/test_skill_clusterer.py tests/test_learning_path_features.py tests/test_seven_layer_sync.py tests/test_platform_api.py tests/test_platform_integration.py -q
node --check src/platform/static/app.js
git diff --check
```

Expected: all selected tests and checks pass.

- [ ] **Step 2: Run root and service suites with isolated imports**

Before running the suites, extend `[tool.pytest.ini_options]` in `pyproject.toml` so an unqualified root `pytest` cannot collect nested projects with competing `app` packages:

```toml
testpaths = ["tests"]
norecursedirs = [
  ".git",
  ".venv",
  ".worktrees",
  "career-starmap-agent-jd-data-acquisition",
  "services",
]
```

```bash
.venv/bin/pytest tests -q
services/jd-source-hub/.venv/bin/pytest services/jd-source-hub/tests -q
.venv/bin/pytest services/rag-job-definition/tests -q
.venv/bin/pytest services/knowledge-graph/tests -q
```

Expected: all suites pass. The root process collects only `tests/`; each service process collects only its own suite. Do not delete modules to make collection green.

- [ ] **Step 3: Run real browser verification**

Start `src.platform.api:app` on `127.0.0.1:8080`, then use the in-app Browser when available or Playwright with system Chrome as fallback. Verify desktop `1586×992` and mobile `390×844`: resume import, diagnosis, dependency graph, grouped path, navigation, no console errors, and no horizontal overflow.

- [ ] **Step 4: Update documentation with actual verified behavior**

Document only commands and capabilities observed in Step 1–3. Update the seven-layer table, optional dependency behavior, and the provenance of the two synced source refs. Do not claim external service readiness from code presence alone.

- [ ] **Step 5: Commit verification documentation**

```bash
git add README.md docs/architecture/INTEGRATED_SYSTEM.md docs/deployment.md pyproject.toml
git commit -m "docs: record seven-layer module integration"
```

Stage `pyproject.toml` only if test isolation or a required runtime dependency changed.

- [ ] **Step 6: Refresh remote main and integrate without force**

```bash
git fetch origin
git log --oneline --left-right main...origin/main
```

If `origin/main` moved, integrate it into the isolated branch and repeat Steps 1–3. Then fast-forward local `main` to the integration branch, preserving unrelated uncommitted files in the main checkout.

- [ ] **Step 7: Push main and verify the remote ref**

```bash
git push origin main
git fetch origin main
git rev-parse main
git rev-parse origin/main
```

Expected: both hashes are identical. Never use `--force`.
