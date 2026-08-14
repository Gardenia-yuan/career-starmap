# Career StarMap Brand Visual Polish Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Turn the existing four-workspace product UI into a distinctive hybrid star-map intelligence console without changing its workflows or API contracts.

**Architecture:** Preserve the current semantic HTML, DOM IDs, vanilla JavaScript render functions, and FastAPI static hosting. Add a small presentation contract to the HTML, rebuild the visual layer around reusable CSS tokens and restrained star-map motifs, and make only presentation-state changes in JavaScript where they improve navigation or busy-state semantics.

**Tech Stack:** FastAPI, semantic HTML, modern CSS, vanilla JavaScript, pytest, Impeccable detector.

## Global Constraints

- Preserve the four workspaces: 新岗位发现, 岗位演化, 能力图谱, 职业诊断.
- Preserve every existing API route, workflow target ID, and backend algorithm.
- Keep `uvicorn src.platform.api:app` as the single-service launch path; add no Node build step or frontend framework.
- Use a deep navy control surface and graph stage with light, readable content surfaces.
- Do not use broad purple-blue gradients, glassmorphism, nested card grids, bounce animation, or invented metrics.
- Keep touch targets at least 44px and honor `prefers-reduced-motion: reduce`.
- Do not modify unrelated user files already present in the dirty worktree.

---

### Task 1: Lock the star-map presentation contract

**Files:**
- Modify: `tests/test_product_ui.py`
- Modify: `src/platform/static/index.html`

**Interfaces:**
- Consumes: current FastAPI `/` response and the existing IDs used by `src/platform/static/app.js`.
- Produces: `data-visual-system="starmap-console"`, workspace eyebrow labels, a navigation sequence label, and the unchanged workflow IDs.

- [ ] **Step 1: Write the failing presentation-contract test**

Add this test to `tests/test_product_ui.py`:

```python
def test_dashboard_exposes_starmap_visual_language_without_changing_workflows() -> None:
    html = TestClient(app).get("/").text

    assert 'data-visual-system="starmap-console"' in html
    assert 'class="workspace-kicker"' in html
    assert 'class="nav-sequence"' in html
    for target in (
        'id="run-analysis"',
        'id="discovery-result"',
        'id="evolution-result"',
        'id="panorama-graph"',
        'id="diagnosis-form"',
    ):
        assert target in html
```

- [ ] **Step 2: Run the focused test and verify it fails**

Run: `.venv/bin/pytest tests/test_product_ui.py::test_dashboard_exposes_starmap_visual_language_without_changing_workflows -q`

Expected: FAIL because the three visual-language hooks are absent.

- [ ] **Step 3: Add the minimal semantic hooks**

In `src/platform/static/index.html`:

```html
<body data-visual-system="starmap-console">
```

Add a non-interactive sequence marker inside `.product-sidebar`:

```html
<p class="nav-sequence" aria-hidden="true">OBSERVATION MODULES · 04</p>
```

Add one short kicker before each workspace `h1`, using the existing business truth:

```html
<p class="workspace-kicker">01 · MARKET SIGNAL SCAN</p>
```

Use `02 · ABILITY TRAJECTORY`, `03 · KNOWLEDGE CONSTELLATION`, and `04 · CAREER NAVIGATION` for the remaining panels.

- [ ] **Step 4: Run the focused and existing product UI tests**

Run: `.venv/bin/pytest tests/test_product_ui.py tests/test_platform_static.py -q`

Expected: PASS.

- [ ] **Step 5: Commit the presentation contract**

```bash
git add tests/test_product_ui.py src/platform/static/index.html
git commit -m "feat: add starmap presentation contract"
```

### Task 2: Build the branded shell and high-readability content system

**Files:**
- Modify: `tests/test_platform_static.py`
- Modify: `src/platform/static/styles.css`

**Interfaces:**
- Consumes: the semantic hooks from Task 1 and all existing class names.
- Produces: reusable tokens `--nav-deep`, `--nav-raised`, `--page-mist`, `--signal-blue`, `--signal-cyan`, `--grid-line`, `--font-sans`, and `--font-data`; shell, typography, control, list, definition, empty, and evolution styles.

- [ ] **Step 1: Write the failing design-system contract test**

Extend `PlatformStaticContractTests`:

```python
def test_starmap_design_tokens_and_accessibility_guards_are_present(self) -> None:
    for token in (
        "--nav-deep:",
        "--signal-cyan:",
        "--font-data:",
        "--grid-line:",
    ):
        self.assertIn(token, self.styles)
    self.assertIn("body::before", self.styles)
    self.assertIn("min-height: 44px", self.styles)
    self.assertIn("prefers-reduced-motion: reduce", self.styles)
    self.assertNotIn("font-family: Inter", self.styles)
```

- [ ] **Step 2: Run the focused test and verify it fails**

Run: `.venv/bin/pytest tests/test_platform_static.py::PlatformStaticContractTests::test_starmap_design_tokens_and_accessibility_guards_are_present -q`

Expected: FAIL because the new tokens and background layer do not exist and Inter is still the primary font.

- [ ] **Step 3: Replace the root token layer and global primitives**

Refactor `:root`, `body`, focus, buttons, inputs, and typography in `styles.css`. Use a Chinese-first font stack and a data stack such as:

```css
:root {
  --nav-deep: #071426;
  --nav-raised: #10233d;
  --page-mist: #f1f5f8;
  --signal-blue: #1d67f2;
  --signal-cyan: #22c7b8;
  --grid-line: rgba(31, 75, 121, 0.09);
  --font-sans: "PingFang SC", "Hiragino Sans GB", "Microsoft YaHei", system-ui, sans-serif;
  --font-data: "SFMono-Regular", "Cascadia Code", "Roboto Mono", monospace;
}
```

Add a fixed, pointer-transparent, low-contrast coordinate grid through `body::before`; add 44px minimum control heights and visible focus rings.

- [ ] **Step 4: Recompose the shell and primary content surfaces**

Use the new tokens to style `.product-sidebar`, `.brand`, `.workspace-nav`, `.nav-item`, `.product-header`, `.workspace-heading`, `.discovery-layout`, `.candidate-row`, `.definition-*`, `.empty-state`, `.evolution-*`, form controls, chips, and evidence bands. Reuse borders and whitespace instead of introducing nested cards.

- [ ] **Step 5: Run the static and product contracts**

Run: `.venv/bin/pytest tests/test_platform_static.py tests/test_product_ui.py -q`

Expected: PASS.

- [ ] **Step 6: Commit the branded shell**

```bash
git add tests/test_platform_static.py src/platform/static/styles.css
git commit -m "feat: brand the starmap product shell"
```

### Task 3: Make the graph and career path the visual peaks

**Files:**
- Modify: `src/platform/static/styles.css`
- Modify: `src/platform/static/app.js`
- Modify: `tests/test_platform_static.py`

**Interfaces:**
- Consumes: `renderGraph(graph)`, `activateTab(tab, focus)`, `setBusy(button, busy, label)`, graph node classes, and diagnosis state classes.
- Produces: a dark observatory graph stage; accessible current-workspace state on `<body>`; explicit busy semantics on buttons; responsive trajectory styling.

- [ ] **Step 1: Write failing behavior assertions**

Add to `tests/test_platform_static.py`:

```python
def test_navigation_and_busy_state_publish_visual_semantics(self) -> None:
    self.assertIn('document.body.dataset.workspace = tab.id.replace("tab-", "")', self.script)
    self.assertIn('button.setAttribute("aria-busy", String(busy))', self.script)
    self.assertIn("#panorama-graph", self.styles)
    self.assertIn("--graph-night:", self.styles)
```

- [ ] **Step 2: Run the focused test and verify it fails**

Run: `.venv/bin/pytest tests/test_platform_static.py::PlatformStaticContractTests::test_navigation_and_busy_state_publish_visual_semantics -q`

Expected: FAIL because workspace and busy semantics are not published and `--graph-night` is absent.

- [ ] **Step 3: Add presentation state without changing data flow**

Update existing functions in `app.js`:

```javascript
function setBusy(button, busy, label) {
  button.setAttribute("aria-busy", String(busy));
  // retain the existing label caching and disabled behavior
}

function activateTab(tab, focus = false) {
  document.body.dataset.workspace = tab.id.replace("tab-", "");
  // retain existing tab selection, title, focus, and mobile-nav behavior
}
```

Set the initial body workspace during setup by using the already selected tab.

- [ ] **Step 4: Style the graph observatory and career trajectory**

Add `--graph-night` and related graph ink/line tokens. Restyle `.graph-toolbar`, `.graph-stage`, `#panorama-graph`, SVG links/nodes/labels, `.graph-inspector`, `.diagnosis-steps`, `.diagnosis-form`, `.result-*`, and `.learning-timeline`. Keep node type and candidate relationship colors semantically distinct.

- [ ] **Step 5: Run UI contracts**

Run: `.venv/bin/pytest tests/test_platform_static.py tests/test_product_ui.py -q`

Expected: PASS.

- [ ] **Step 6: Commit graph and career polish**

```bash
git add src/platform/static/styles.css src/platform/static/app.js tests/test_platform_static.py
git commit -m "feat: elevate graph and career journeys"
```

### Task 4: Responsive hardening, Impeccable scan, and regression verification

**Files:**
- Modify: `src/platform/static/styles.css`
- Modify: `README.md` only if the visible navigation or startup instructions became inaccurate.

**Interfaces:**
- Consumes: the completed branded UI and existing pytest suites.
- Produces: desktop, intermediate, and 390px-safe CSS; a clean Impeccable detector result or documented narrow exceptions; final regression evidence.

- [ ] **Step 1: Add explicit intermediate and mobile constraints**

Update the existing `1050px` and `760px` media queries so the sidebar, discovery columns, graph toolbar, graph inspector, career steps, forms, score grids, and long labels cannot overflow. Add `overflow-wrap: anywhere` to user/data text surfaces and ensure the mobile overlay uses a non-interactive backdrop while closed.

- [ ] **Step 2: Verify responsive and accessibility contracts**

Run: `.venv/bin/pytest tests/test_product_ui.py tests/test_platform_static.py -q`

Expected: PASS.

- [ ] **Step 3: Run the Impeccable detector exactly once**

Run:

```bash
node .agents/skills/impeccable/scripts/detect.mjs --json \
  src/platform/static/index.html \
  src/platform/static/styles.css \
  src/platform/static/app.js
```

Expected: JSON output with no unresolved high-confidence design defects. Fix real findings in one bounded batch without rerunning the detector.

- [ ] **Step 4: Run focused and broader platform regressions**

Run:

```bash
.venv/bin/pytest \
  tests/test_product_ui.py \
  tests/test_platform_static.py \
  tests/test_platform_api.py \
  tests/test_platform_integration.py -q
```

Expected: PASS.

- [ ] **Step 5: Inspect the final diff**

Run:

```bash
git diff --check
git diff --stat
git status --short
```

Confirm that only the planned UI, tests, docs, and project-local Impeccable installation are new or changed by this task; do not stage unrelated pre-existing changes.

- [ ] **Step 6: Commit final hardening**

```bash
git add src/platform/static/styles.css README.md
git commit -m "fix: harden responsive starmap interface"
```

Omit `README.md` from `git add` if no documentation change is required. If Task 4 changes no tracked file after verification, do not create an empty commit.
