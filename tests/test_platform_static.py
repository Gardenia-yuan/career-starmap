from __future__ import annotations

import re
import subprocess
import unittest
from collections import Counter
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STATIC = ROOT / "src" / "platform" / "static"


class _IdCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.ids: list[str] = []
        self.elements: dict[str, tuple[str, dict[str, str | None]]] = {}

    def handle_starttag(
        self,
        tag: str,
        attrs: list[tuple[str, str | None]],
    ) -> None:
        attributes = dict(attrs)
        if attributes.get("id"):
            element_id = str(attributes["id"])
            self.ids.append(element_id)
            self.elements[element_id] = (tag, attributes)


class PlatformStaticContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.html = (STATIC / "index.html").read_text(encoding="utf-8")
        cls.script = (STATIC / "app.js").read_text(encoding="utf-8")
        cls.styles = (STATIC / "styles.css").read_text(encoding="utf-8")

    def test_javascript_id_references_exist_and_html_ids_are_unique(self) -> None:
        collector = _IdCollector()
        collector.feed(self.html)
        counts = Counter(collector.ids)
        duplicates = sorted(item_id for item_id, count in counts.items() if count > 1)
        referenced_ids = set(re.findall(r'q\("#([A-Za-z0-9_-]+)"', self.script))

        self.assertEqual(duplicates, [])
        self.assertEqual(sorted(referenced_ids - set(collector.ids)), [])

    def test_static_console_keeps_routes_privacy_and_accessibility_contracts(
        self,
    ) -> None:
        required_routes = {
            "/api/v1/platform/overview",
            "/api/v1/resumes/upload",
            "/api/v1/matches/diagnose",
            "/api/v1/learning-paths",
            "/api/v1/system/live-analysis",
            "/api/v1/graph/explore",
        }
        self.assertEqual(
            sorted(route for route in required_routes if route not in self.script),
            [],
        )
        admin_only_routes = {
            "/api/v1/trust/assess",
            "/api/v1/graph/preview/normalized-jds",
            "/api/v1/graph/preview/ability-changes",
            "/api/v1/reviews",
        }
        self.assertEqual(
            sorted(route for route in admin_only_routes if route in self.script),
            [],
        )
        self.assertNotIn("innerHTML", self.script)
        self.assertNotIn("localStorage", self.script)
        self.assertNotIn("sessionStorage", self.script)
        self.assertIn('role="tablist"', self.html)
        self.assertIn('aria-live="polite"', self.html)
        self.assertIn(":focus-visible", self.styles)
        self.assertIn("prefers-reduced-motion", self.styles)

    def test_discovery_displays_the_full_normalized_data_scope(self) -> None:
        collector = _IdCollector()
        collector.feed(self.html)

        self.assertIn("analysis-scope", collector.ids)
        self.assertIn('q("#analysis-scope")', self.script)
        self.assertIn("normalized_jd_count", self.script)

    def test_starmap_design_tokens_and_accessibility_guards_are_present(
        self,
    ) -> None:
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

    def test_navigation_and_busy_state_publish_visual_semantics(self) -> None:
        self.assertIn(
            'document.body.dataset.workspace = tab.id.replace("tab-", "")',
            self.script,
        )
        self.assertIn(
            'button.setAttribute("aria-busy", String(busy))',
            self.script,
        )
        self.assertIn("#panorama-graph", self.styles)
        self.assertIn("--graph-night:", self.styles)

    def test_graph_node_circle_uses_the_radius_derived_for_its_entity_type(
        self,
    ) -> None:
        """Catch undefined SVG radius variables before the browser renders a graph."""

        javascript = r"""
global.document = { addEventListener() {} };
global.__STARMAP_TEST_HOOK__ = {};
require('./src/platform/static/app.js');
const assert = require('node:assert/strict');
assert.deepEqual(
  global.__STARMAP_TEST_HOOK__.graphNodeCircleAttributes({ label: 'Position' }),
  { r: 32 }
);
assert.deepEqual(
  global.__STARMAP_TEST_HOOK__.graphNodeCircleAttributes({ label: 'Job' }),
  { r: 32 }
);
assert.deepEqual(
  global.__STARMAP_TEST_HOOK__.graphNodeCircleAttributes({ label: 'Skill' }),
  { r: 15 }
);
assert.deepEqual(
  global.__STARMAP_TEST_HOOK__.graphNodeCircleAttributes({ label: 'Framework' }),
  { r: 14 }
);
"""
        result = subprocess.run(
            ["node", "-e", javascript],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertEqual(result.returncode, 0, result.stderr)

    def test_evolution_role_filter_and_real_explorer_selection_are_behavioral(self) -> None:
        javascript = r"""
global.document = { addEventListener() {} };
global.__STARMAP_TEST_HOOK__ = {};
require('./src/platform/static/app.js');
const assert = require('node:assert/strict');
const hooks = global.__STARMAP_TEST_HOOK__;
const changes = [
  { standard_job_name: 'Java开发工程师', item_name: 'Spring', baseline_years: [2022, 2023, 2024, 2025], target_year: 2026 },
  { standard_job_name: 'Python开发工程师', item_name: 'FastAPI' },
  { standard_job_name: 'Python开发工程师', item_name: 'PyTorch' },
];
const summaries = [
  { standard_job_name: '算法工程师', baseline_years: [2024, 2025], target_year: 2026, analysis_status: '样本不足' },
];
assert.deepEqual(hooks.evolutionRoles(changes, summaries), ['算法工程师', 'Java开发工程师', 'Python开发工程师']);
assert.deepEqual(hooks.evolutionRoleOptions([], [
  { standard_job_id: 'job_a', standard_job_name: '算法工程师' },
  { standard_job_id: 'job_b', standard_job_name: '算法工程师' },
]), [
  { key: 'job_a', name: '算法工程师' },
  { key: 'job_b', name: '算法工程师' },
]);
assert.deepEqual(
  hooks.filterEvolutionChanges(changes, 'Python开发工程师').map((item) => item.item_name),
  ['FastAPI', 'PyTorch'],
);
assert.equal(hooks.filterEvolutionChanges(changes, '').length, 3);
assert.deepEqual(hooks.evolutionWindowForRole({ evolution: { changes, summaries } }, '算法工程师'), {
  historical: [2024, 2025], current: 2026,
});
assert.deepEqual(hooks.graphPointerDelta({ x: 200, y: 100 }, { x: 0, y: 0 }, 2), { x: 100, y: 50 });
const selected = hooks.selectExplorerGraph({
  graph_source: 'empty',
  published_graph: { nodes: [], relationships: [] },
  latest_preview_graph: { nodes: [{ label: 'Job', key: 'demo' }], relationships: [] },
});
assert.equal(selected.nodes.length, 0);
"""
        result = subprocess.run(
            ["node", "-e", javascript],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=False,
        )

        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertNotIn(".slice(0, 18)", self.script)
        self.assertIn('"data-from-key"', self.script)
        self.assertIn('"pointercancel"', self.script)
        self.assertIn("getScreenCTM().inverse()", self.script)

    def test_diagnosis_exposes_accessible_dependency_and_grouped_learning_views(
        self,
    ) -> None:
        for target in (
            'id="skill-dependency-graph"',
            'id="learning-groups"',
            'id="learning-timeline"',
            'id="learning-state"',
        ):
            self.assertIn(target, self.html)
        self.assertIn('aria-labelledby="dependency-graph-title dependency-graph-status"', self.html)
        self.assertIn('role="status" aria-live="polite"', self.html)
        self.assertIn('accept=".pdf,.docx,.txt,.md,.json"', self.html)
        self.assertIn('role: "img"', self.script)
        self.assertIn('aria-label', self.script)
        self.assertNotIn("innerHTML", self.script)

    def test_learning_workspace_has_complete_states_and_mobile_overflow_guards(
        self,
    ) -> None:
        for state in ('"loading"', '"empty"', '"error"', '"success"'):
            self.assertIn(state, self.script)
        self.assertIn("#skill-dependency-graph", self.styles)
        self.assertIn("#learning-groups", self.styles)
        self.assertIn("minmax(0, 1fr)", self.styles)

    def test_upload_input_keeps_native_keyboard_and_visible_focus_semantics(
        self,
    ) -> None:
        collector = _IdCollector()
        collector.feed(self.html)
        _, upload = collector.elements["resume-file"]
        self.assertNotIn("hidden", upload)
        self.assertIn("visually-hidden-input", upload.get("class") or "")
        self.assertIn(
            ".visually-hidden-input:focus-visible + .upload-field",
            self.styles,
        )

    def test_global_status_is_the_only_page_live_region(self) -> None:
        collector = _IdCollector()
        collector.feed(self.html)
        live_regions = sorted(
            element_id
            for element_id, (_, attributes) in collector.elements.items()
            if attributes.get("aria-live")
        )
        _, global_status = collector.elements["app-status"]

        self.assertEqual(live_regions, ["app-status"])
        self.assertEqual(global_status.get("role"), "status")
        self.assertEqual(global_status.get("aria-live"), "polite")

    def test_resource_links_keep_44px_target_without_mobile_overflow(self) -> None:
        self.assertRegex(
            self.styles,
            r"\.learning-resources a \{[^}]*min-height: 44px;"
            r"[^}]*min-width: 44px;[^}]*max-width: 100%;",
        )
        self.assertIn(
            ".learning-resources li { width: 100%;",
            self.styles,
        )

    def test_mobile_dependency_view_uses_readable_dom_fallback_and_resets_state(
        self,
    ) -> None:
        collector = _IdCollector()
        collector.feed(self.html)
        tag, dependency_list = collector.elements["dependency-list"]
        self.assertEqual(tag, "ol")
        self.assertEqual(dependency_list.get("role"), "list")
        self.assertIn("#skill-dependency-graph { display: none; }", self.styles)
        self.assertIn(".dependency-list { position: static;", self.styles)
        self.assertIn('item.classList.remove("complete")', self.script)
        self.assertIn("正在准备技能依赖关系。", self.script)
        self.assertIn("学习路径生成失败，请调整输入后重试", self.script)

    def test_dependency_graph_captions_use_a_centered_bounded_label_lane(
        self,
    ) -> None:
        self.assertIn("const width = 720;", self.script)
        self.assertIn("const dependencyCaptionLimit = 12;", self.script)
        self.assertIn("const rowGap = 112;", self.script)
        self.assertRegex(
            self.script,
            r'const caption = svgNode\("text", \{\s*class: "dependency-caption",'
            r'\s*x: 0,\s*y: 42,\s*"text-anchor": "middle",\s*\}\);',
        )
        self.assertIn("caption.textContent = truncateDependencyCaption(skill);", self.script)
        self.assertIn("title.textContent = label;", self.script)
        self.assertIn('dependencyItem.append(text("strong", skill));', self.script)
        self.assertIn("paint-order: stroke;", self.styles)


if __name__ == "__main__":
    unittest.main()
