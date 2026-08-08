# Career StarMap Product UI Redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Replace the competition-demo information architecture with a production-style four-workspace career intelligence interface.

**Architecture:** Keep the existing FastAPI static hosting and API contracts. Recompose the current HTML into an app shell, reuse and adapt the JavaScript data/rendering functions around four product workspaces, and replace the visual layer with a restrained responsive design system.

**Tech Stack:** FastAPI, semantic HTML, modern CSS, vanilla JavaScript, pytest, Browser/IAB.

## Global Constraints

- The four primary workspaces are 新岗位发现, 岗位演化, 能力图谱, 职业诊断.
- 简历解析, 人岗匹配, 差距分析 and 学习路径 share one continuous workspace.
- No project overview, seven-layer introduction, evidence boundary, review queue, or pipeline administration appears in the primary product UI.
- Existing API contracts and backend algorithms remain unchanged.
- The app remains launchable with `uvicorn src.platform.api:app` and requires no Node build step.

---

### Task 1: Product shell and workspace contract

**Files:**
- Modify: `src/platform/static/index.html`
- Create: `tests/platform/test_product_ui.py`

**Interfaces:**
- Consumes: existing static route `/` and existing DOM-driven JavaScript.
- Produces: panels `panel-discovery`, `panel-evolution`, `panel-graph`, `panel-career` and their tab controls.

- [ ] Write a failing FastAPI response test that requests `/`, asserts the four workspace labels are present, and asserts `项目概况`, `七层闭环`, `人工审核`, and `数据管道` are absent.
- [ ] Run `.venv/bin/pytest tests/platform/test_product_ui.py -q` and verify it fails because the old navigation is returned.
- [ ] Replace the document structure with the app shell and four complete workspace regions while retaining DOM targets required by real workflows.
- [ ] Run the focused test and verify it passes.

### Task 2: Workspace behavior and shared analysis state

**Files:**
- Modify: `src/platform/static/app.js`
- Modify: `tests/platform/test_product_ui.py`

**Interfaces:**
- Consumes: existing API routes and new workspace DOM contract.
- Produces: navigation, analysis trigger, discovery rendering, evolution rendering, graph filtering, and the combined career diagnosis interaction.

- [ ] Extend the failing response contract test to require the analysis trigger, discovery/evolution/graph result targets, diagnosis form, and path result target.
- [ ] Run the focused test and verify the missing targets fail.
- [ ] Refactor initialization and render paths so one closed-loop result hydrates the three market workspaces, while diagnosis renders profile, match, gaps, and path in the career workspace.
- [ ] Add guarded DOM access only where an optional legacy/admin target is intentionally absent.
- [ ] Run the focused UI contract test and relevant platform tests.

### Task 3: Production visual system and responsive layout

**Files:**
- Modify: `src/platform/static/styles.css`
- Modify: `tests/platform/test_product_ui.py`

**Interfaces:**
- Consumes: the accepted visual concept and product shell class names.
- Produces: desktop app shell and mobile navigation/layout at 390px width.

- [ ] Add a failing contract assertion for the responsive viewport and app-shell landmarks.
- [ ] Run the focused test and verify the missing product-shell contract fails.
- [ ] Implement extracted color, typography, spacing, navigation, table/list, timeline, graph, form, result, focus, loading, and responsive styles.
- [ ] Run the focused contract test and the complete platform test suite.

### Task 4: Documentation and rendered verification

**Files:**
- Modify: `README.md`

**Interfaces:**
- Consumes: verified application behavior and OpenAPI routes.
- Produces: current startup, interface, and usage instructions.

- [ ] Update README navigation and usage descriptions to match the four workspaces without changing API truth.
- [ ] Start the platform on `127.0.0.1:8080` and verify the default workspace, analysis flow, graph filters, and career diagnosis.
- [ ] Verify a desktop viewport and a 390px mobile viewport, including console health and screenshots.
- [ ] Compare the final screenshots against the accepted concept and resolve visible mismatches.
- [ ] Run the full relevant pytest suite and record exact results for handoff.

