from fastapi.testclient import TestClient

from src.platform.api import app


def test_dashboard_exposes_only_product_workspaces() -> None:
    response = TestClient(app).get("/")

    assert response.status_code == 200
    html = response.text
    for label in ("新岗位发现", "岗位演化", "能力图谱", "职业诊断"):
        assert label in html
    for legacy_label in ("项目概况", "七层闭环", "证据与图谱", "人工审核", "数据管道"):
        assert legacy_label not in html


def test_dashboard_keeps_real_workflow_targets() -> None:
    html = TestClient(app).get("/").text

    required_targets = (
        'id="analysis-scope"',
        'id="discovery-result"',
        'id="evolution-result"',
        'id="panorama-graph"',
        'id="diagnosis-form"',
        'id="profile-result"',
        'id="match-result"',
        'id="gap-result"',
        'id="learning-result"',
        'id="learning-groups"',
        'id="skill-dependency-graph"',
    )
    for target in required_targets:
        assert target in html
    assert 'id="run-analysis"' not in html


def test_dashboard_has_responsive_product_shell_landmarks() -> None:
    html = TestClient(app).get("/").text

    assert 'class="product-shell"' in html
    assert 'class="product-sidebar"' in html
    assert 'class="workspace-main"' in html
    assert '<meta name="viewport" content="width=device-width, initial-scale=1">' in html


def test_dashboard_exposes_starmap_visual_language_without_changing_workflows() -> None:
    html = TestClient(app).get("/").text

    assert 'data-visual-system="starmap-console"' in html
    assert 'class="brand-orbit"' in html
    for target in (
        'id="analysis-scope"',
        'id="discovery-result"',
        'id="evolution-result"',
        'id="panorama-graph"',
        'id="diagnosis-form"',
    ):
        assert target in html
    assert 'id="run-analysis"' not in html


def test_dashboard_favicon_does_not_create_a_console_404() -> None:
    response = TestClient(app).get("/favicon.ico")

    assert response.status_code == 204


def test_dashboard_exposes_json_resume_and_accessible_learning_states() -> None:
    html = TestClient(app).get("/").text

    assert "PDF、DOCX、TXT、Markdown 或 JSON" in html
    assert 'accept=".pdf,.docx,.txt,.md,.json"' in html
    assert 'class="visually-hidden-input"' in html
    assert 'id="resume-file" type="file"' in html
    assert 'accept=".pdf,.docx,.txt,.md,.json" hidden' not in html
    assert 'id="learning-state"' in html
    assert 'aria-live="polite"' in html


def test_dashboard_exposes_mobile_dependency_fallback() -> None:
    html = TestClient(app).get("/").text

    assert 'id="dependency-list"' in html


def test_dashboard_keeps_only_useful_discovery_evolution_and_graph_controls() -> None:
    html = TestClient(app).get("/").text

    assert 'id="discovery-year"' not in html
    assert 'id="evolution-role"' in html
    assert "全部岗位" not in html
    assert '<option value="" disabled>正在载入岗位…</option>' in html
    for removed_target in (
        'id="graph-filter-panel"',
        'id="graph-filter-toggle"',
        'id="graph-weight"',
        'id="relation-type-filters"',
        'id="path-start"',
        'id="path-end"',
        'id="find-path"',
        'id="clear-path"',
    ):
        assert removed_target not in html
    assert 'class="layout-switcher"' not in html
    assert 'id="panorama-search"' in html
    assert 'id="graph-fit"' in html
    assert 'id="panorama-inspector"' in html
