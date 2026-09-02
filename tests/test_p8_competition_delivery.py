from __future__ import annotations

import csv
import hashlib
import json
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]
FACTS = ROOT / "competition_fact_sheet.json"
ASSETS = ROOT / "competition_assets"
DELIVERY = ROOT / "outputs/p8_competition_delivery_v1"
EXPORT = ROOT / "github_export/Career-Starmap"
AIDD = "CAND_2023_D7080B349414"


def load(path: Path):
    return json.loads(path.read_text(encoding="utf-8"))


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_fact_sheet_is_the_consistent_current_truth_source():
    facts = load(FACTS)
    assert facts["aidd"]["stable_candidate_id"] == AIDD
    assert facts["aidd"]["rank"] == 38
    assert facts["aidd"]["discovery_score"] == 0.8079
    assert facts["aidd"]["independent_support"] == 40
    assert facts["aidd"]["company_support"] == 32
    assert facts["aidd"]["publication_status"] == "NOT_PUBLISHED"
    assert facts["duplicate_experiment"]["raw_units"] == 63417
    assert facts["duplicate_experiment"]["independent_units"] == 50342
    assert facts["duplicate_experiment"]["raw_candidates"] == 230
    assert facts["duplicate_experiment"]["dedup_candidates"] == 219
    assert facts["cluster_channels"] == {"louvain": 211, "emerging": 8, "emerging_high_value": 2}
    assert facts["validation"]["p8_input_combined_tests"] == 165


def test_current_readme_quickstart_and_handoff_exist_and_use_current_id():
    for name in ("README.md", "QUICKSTART.md", "HANDOFF.md"):
        text = (ROOT / name).read_text(encoding="utf-8")
        assert "P9_READY" not in text
        assert "AIDD 已成为正式" not in text
    assert AIDD in (ROOT / "README.md").read_text(encoding="utf-8")
    assert AIDD in (ROOT / "HANDOFF.md").read_text(encoding="utf-8")


def test_fourteen_figure_sets_have_svg_and_png_outputs():
    png = sorted((ASSETS / "figures").glob("*.png"))
    svg = sorted((ASSETS / "figures").glob("*.svg"))
    assert len(png) == len(svg) == 14
    assert {path.stem for path in png} == {path.stem for path in svg}
    assert all(path.stat().st_size > 20_000 for path in png)
    assert all("<svg" in path.read_text(encoding="utf-8")[:1000] for path in svg)


def test_case_materials_preserve_candidate_and_pending_boundaries():
    aidd = (ASSETS / "cases/aidd_case.md").read_text(encoding="utf-8")
    compiler = (ASSETS / "cases/compiler_case.md").read_text(encoding="utf-8")
    assert AIDD in aidd and "NOT_PUBLISHED" in aidd
    assert "rank / Discovery Score：38 / 0.8079" in aidd
    assert "编译器工程师" in compiler
    assert "formal dictionary / graph write 均为 0" in compiler
    facts = load(FACTS)
    assert all(row["review_outcome"] == "HUMAN_PENDING" for row in facts["ability_update_bundles"])


def test_experiment_f_claim_is_sample_level_not_accuracy():
    text = (ASSETS / "experiment_interpretation.md").read_text(encoding="utf-8")
    assert "n=9：9→1，减少8（88.89%）" in text
    assert "88.89%不是准确率、Precision、Recall或总体误报下降" in text
    facts = load(FACTS)["agent_value"]
    assert facts["sample_size"] == 9
    assert facts["skill_novelty_new_like"] == 9
    assert facts["final_new"] == 1


def test_ppt_video_and_defense_handoff_contracts_are_complete():
    required = [
        "handoff/ppt/ppt_storyline.md", "handoff/ppt/figure_index.md",
        "handoff/ppt/key_numbers.md", "handoff/ppt/slide_material_map.md",
        "handoff/ppt/claim_boundary.md", "handoff/video/video_demo_script.md",
        "handoff/video/video_shot_list.md", "handoff/video/demo_operation_steps.md",
        "handoff/video/voiceover_reference.md", "handoff/video/backup_demo_plan.md",
        "handoff/defense/ten_minute_story_reference.md",
        "handoff/defense/technical_q_and_a.md", "handoff/defense/risk_questions.md",
        "handoff/defense/claim_boundary.md",
    ]
    assert all((ROOT / path).is_file() for path in required)
    video = (ROOT / "handoff/video/video_demo_script.md").read_text(encoding="utf-8")
    assert "3–5分钟" in video and "60–90秒" in video
    qa = (ROOT / "handoff/defense/technical_q_and_a.md").read_text(encoding="utf-8")
    assert qa.count("## Q") >= 18


def test_project_master_material_has_required_sections_and_claim_corrections():
    material = next((ROOT / "deliverables").glob("Career_Starmap_*.md"))
    text = material.read_text(encoding="utf-8")
    assert len(text.splitlines()) >= 500
    assert "项目完整材料包" in text
    assert "技能图、候选生成与五维评分算法" in text
    assert "代码、配置与文件角色总表" in text
    assert "数据、表格、模型缓存与成果资产逐项清单" in text
    assert "项目书、大型报告与论文写作材料组织指南" in text
    assert "88.89% 不是准确率" in text


@pytest.mark.delivery_artifact
def test_documentation_audit_has_no_unclassified_outdated_current_document():
    with (ROOT / "documentation_audit.csv").open(encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) >= 100
    current = {
        "README.md", "QUICKSTART.md", "HANDOFF.md", "docs/README.md",
        "docs/project_docs/current/README.md",
        "docs/project_docs/current/00_项目总览与当前状态.md",
        "docs/project_docs/current/13_2026全量运行现状与待重跑说明.md",
    }
    by_path = {row["file_path"]: row for row in rows}
    assert all(by_path[path]["current_status"] == "UP_TO_DATE" for path in current)
    assert not [row for row in rows if row["current_status"] in {"OUTDATED", "REMOVE_FROM_CURRENT_DOC_FLOW"}]


@pytest.mark.delivery_artifact
def test_github_export_contains_expected_handoff_without_prohibited_assets():
    required = [
        "README.md", "QUICKSTART.md", "HANDOFF.md", "competition_fact_sheet.json",
        "src/discovery/new_job_discovery.py", "scripts/run_github_smoke.py",
        "tests/test_p8_competition_evidence.py", "docs/project_docs/current/00_项目总览与当前状态.md",
        "docs/project_docs/current/14_代码配置与文件角色总表.md",
        "docs/project_docs/current/18_PPT答辩与可视化材料设计.md",
        "competition_assets/figure_index.md", "sample_data/synthetic_jd_sample.json",
        "github_friendly_manifest.json",
    ]
    assert all((EXPORT / path).is_file() for path in required)
    assert not list(EXPORT.rglob(".env"))
    assert not (EXPORT / "outputs").exists()
    assert not (EXPORT / "data/raw").exists()


@pytest.mark.delivery_artifact
def test_github_export_safety_audit_passes():
    manifest = load(DELIVERY / "P8_final_delivery_manifest.json")
    audit = manifest["github_export"]
    assert audit["status"] == "PASS"
    assert audit["secret_findings"] == []
    assert audit["restricted_data_findings"] == []
    assert audit["absolute_path_findings"] == []
    assert audit["large_file_findings"] == []


@pytest.mark.delivery_artifact
def test_final_manifest_preserves_frozen_assets_and_zero_write_cost_boundary():
    manifest = load(DELIVERY / "P8_final_delivery_manifest.json")
    assert manifest["status"] == "P8_COMPETITION_DELIVERY_READY"
    assert manifest["frozen_assets"]["count"] == 63
    assert manifest["frozen_assets"]["changes"] == {}
    assert manifest["frozen_assets"]["before"] == manifest["frozen_assets"]["after"]
    assert manifest["formal_writes"] == {"position_dictionary": 0, "skill_dictionary": 0, "formal_graph": 0}
    assert manifest["external_usage"] == {"api_calls": 0, "llm_calls": 0, "input_tokens": 0, "output_tokens": 0, "cost_cny": 0.0}
    assert manifest["restricted_evaluation_content_read"] is False


@pytest.mark.delivery_artifact
def test_final_manifest_core_hashes_are_reproducible():
    manifest = load(DELIVERY / "P8_final_delivery_manifest.json")
    for relative, expected in manifest["core_hashes"].items():
        assert sha256(ROOT / relative) == expected
