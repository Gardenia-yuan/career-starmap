from __future__ import annotations

import hashlib
import json
import shutil
import zipfile
from datetime import datetime
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
EXPORT = ROOT / "github_export" / "Career-Starmap"
FINAL = ROOT / "outputs" / "competition_v3_2" / "final_external_delivery"
AUDITS = ROOT / "outputs" / "competition_v3_2" / "audits"


def read_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def safe_remove_tree(path: Path, parent: Path) -> None:
    resolved = path.resolve()
    resolved_parent = parent.resolve()
    if resolved == resolved_parent or resolved_parent not in resolved.parents:
        raise RuntimeError(f"refusing unsafe removal: {resolved}")
    if path.exists():
        shutil.rmtree(path)


def copy_file(relative: str, destination_root: Path = EXPORT) -> None:
    source = ROOT / relative
    destination = destination_root / relative
    destination.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(source, destination)


def copy_tree(relative: str) -> None:
    source = ROOT / relative
    destination = EXPORT / relative
    safe_remove_tree(destination, EXPORT)
    shutil.copytree(
        source,
        destination,
        ignore=shutil.ignore_patterns("*.inspect.ndjson", "__pycache__", "*.pyc"),
    )


def file_manifest(base: Path, excluded: set[str] | None = None) -> list[dict]:
    excluded = excluded or set()
    rows = []
    for path in sorted(p for p in base.rglob("*") if p.is_file()):
        relative = path.relative_to(base).as_posix()
        if relative in excluded or any(part in {".git", "__pycache__"} for part in path.parts):
            continue
        if path.name.endswith(".inspect.ndjson"):
            continue
        rows.append({"path": relative, "size": path.stat().st_size, "sha256": sha256(path)})
    return rows


def zip_tree(source: Path, output: Path, prefix: str | None = None) -> None:
    output.parent.mkdir(parents=True, exist_ok=True)
    if output.exists():
        output.unlink()
    with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for path in sorted(p for p in source.rglob("*") if p.is_file()):
            relative = path.relative_to(source).as_posix()
            if any(part in {".git", "__pycache__"} for part in path.parts):
                continue
            if path.name.endswith(".inspect.ndjson"):
                continue
            arcname = f"{prefix}/{relative}" if prefix else relative
            archive.write(path, arcname)


def build_fact_sheet() -> dict:
    full = read_json(ROOT / "outputs/full_2022_2026_v3_1/full_run_manifest.json")
    stability = read_json(AUDITS / "V32_T06_candidate_stability.json")
    consensus = read_json(AUDITS / "V32_T07_cross_algorithm_consensus.json")
    responsibility = read_json(AUDITS / "V32_T29_responsibility_evidence.json")
    comparison = read_json(AUDITS / "V32_T35_community_backend_post_human_review.json")
    review = read_json(AUDITS / "V32_T34_community_task_review_ingestion.json")
    replay = read_json(AUDITS / "V32_T19_champion_challenger_replay.json")
    promotion = read_json(AUDITS / "V32_T20_promotion_proposal.json")
    final_review = read_json(AUDITS / "V32_T35_community_post_review_final_audit.json")
    t06 = full["stages"]["T06_prepare"]
    t07 = full["stages"]["T07_enrich"]
    t08 = full["stages"]["T08_temporal"]
    t09 = full["stages"]["T09_discovery"]

    facts = {
        "schema_version": "career_starmap_competition_fact_sheet_v3_2",
        "updated_at": "2026-08-17",
        "readiness_label": "JD_DISCOVERY_V3_2_FINAL_EXTERNAL_DELIVERY_READY",
        "scope": {
            "owned": [
                "JD数据治理", "新岗位发现", "社区算法比较", "候选稳定性与共识",
                "职责证据", "多智能体治理", "策略级自主进化", "本模块比赛交付",
            ],
            "excluded": [
                "简历解析", "人岗匹配", "学习路径", "交互前端", "整体部署", "视频录制", "全项目联调",
            ],
        },
        "data_snapshot": {
            "version": full["version"],
            "source_rows": t06["source_rows"],
            "valid_rows": t06["valid_rows"],
            "exact_deduplicated_rows": t06["output_rows"],
            "t15_mapped_rows": t07["counts"]["mapped_rows"],
            "t15_unmapped_rows": t07["counts"]["unmapped_rows"],
            "global_independent_units": t07["counts"]["global_independent_representatives"],
            "target_year": 2026,
            "target_cutoff": t08["configuration"]["business_cutoff"],
            "target_exact_deduplicated_rows": t08["counts"]["target_rows"],
            "target_duplicate_aware_units": t08["counts"]["duplicate_aware_units_by_year"]["2026"],
            "partial_year": True,
            "latest_duplicate_and_repost_controls_integrated": True,
            "old_full_output_retired": True,
        },
        "graph_and_candidates": {
            "nodes": t09["counts"]["graph_nodes"],
            "edges": t09["counts"]["graph_edges"],
            "candidate_count": t09["counts"]["candidates"],
            "deterministic_louvain": t09["counts"]["louvain_clusters"],
            "emerging": t09["counts"]["emerging_clusters"],
        },
        "candidate_stability": {
            "bootstrap_replicates": stability["method"]["replicates"],
            "distribution": stability["distribution"],
            "risk_only": True,
        },
        "cross_algorithm_consensus": consensus["summary"],
        "responsibility_evidence": responsibility["counts"],
        "community_human_review": {
            "unique_tasks": review["row_counts"]["unique_review_tasks"],
            "method_rank_mappings": review["row_counts"]["method_rank_mappings"],
            "valid_labels": len(review["human_fields"]),
            "frozen_evidence_drift_cells": len(review["exceptions"]["frozen_column_differences"]),
            "formula_errors": 0 if review["integrity_checks"]["no_formula_errors_reported"] else None,
            "direct_task_metrics": comparison["direct_task_metrics"],
            "decision": comparison["decision"],
            "default_backend": comparison["recommended_backend"],
            "challengers_passing_all_gates": comparison["eligible_challengers"],
            "semantic_convergence": {
                "all_three_methods": ["AI Agent工程师"],
                "leiden_additional": ["AI推理优化工程师"],
            },
            "claim_boundary": comparison["claim_boundary"],
        },
        "autonomous_evolution": {
            "feedback_case_count": replay["replay"]["sample_count"],
            "behavior_change_count": replay["behavior_change_count"],
            "accuracy_delta": replay["replay"]["accuracy_delta"],
            "major_error_rate_delta": replay["replay"]["major_error_rate_delta"],
            "evidence_violation_rate": replay["replay"]["challenger"]["evidence_violation_rate"],
            "partial_year_violation_rate": replay["replay"]["challenger"]["partial_year_violation_rate"],
            "promotion_decision": promotion["proposal"]["recommendation"],
            "automatic_promotion_allowed": promotion["proposal"]["automatic_promotion_allowed"],
            "requires_human_approval": promotion["proposal"]["requires_human_approval"],
            "active_champion_hash_unchanged": promotion["active_champion_hash_before"] == promotion["active_champion_hash_after"],
            "claim_boundary": replay["claim_boundary"],
        },
        "safety": {
            "external_api_calls": 0,
            "external_llm_calls": 0,
            "formal_position_dictionary_writes": 0,
            "formal_skill_dictionary_writes": 0,
            "formal_graph_writes": 0,
            "automatic_publication": False,
            "automatic_strategy_promotion": False,
        },
        "final_decision": {
            "community_backend": "NO_CLEAR_WINNER_KEEP_BASELINE",
            "readiness_before_external_packaging": final_review["readiness_label"],
            "current_delivery": "READY",
        },
        "claim_boundaries": [
            "164 denotes candidates, not confirmed new positions.",
            "55 cross-algorithm matches are supporting evidence, not 55 confirmed NEW roles.",
            "Governance yield is not new-position accuracy.",
            "2026 is partial through 2026-03-10.",
            "The 105-case evolution replay is descriptive on the same internal feedback cohort.",
            "No result authorizes automatic publication or formal dictionary/graph writes.",
        ],
        "evidence": {
            "full_run_manifest": "outputs/full_2022_2026_v3_1/full_run_manifest.json",
            "community_final_audit": "outputs/competition_v3_2/audits/V32_T35_community_post_review_final_audit.json",
            "final_external_delivery_audit": "outputs/competition_v3_2/audits/V32_T40_final_external_delivery_audit.json",
        },
    }
    write_json(ROOT / "competition_fact_sheet_v3_2.json", facts)
    return facts


def update_compatibility_files(facts: dict) -> None:
    legacy_path = ROOT / "competition_fact_sheet.json"
    legacy = read_json(legacy_path)
    legacy["current_status"]["p8_base"] = "P8_COMPETITION_DELIVERY_READY"
    legacy["current_status"]["delivery_target"] = facts["readiness_label"]
    legacy["latest_competition_overlay"] = {
        "fact_source": "competition_fact_sheet_v3_2.json",
        "readiness_label": facts["readiness_label"],
        "candidate_count": facts["graph_and_candidates"]["candidate_count"],
        "community_decision": facts["community_human_review"]["decision"],
        "human_review_complete": True,
        "video_in_current_scope": False,
    }
    write_json(legacy_path, legacy)

    manifest_path = ROOT / "current_main_chain_manifest.json"
    manifest = read_json(manifest_path)
    manifest["schema_version"] = "career_starmap_current_main_chain_v2"
    manifest["updated_at"] = "2026-08-17"
    manifest["status"] = facts["readiness_label"]
    manifest["documentation_file_count"] = len(list((ROOT / "docs/project_docs/current").glob("*.md")))
    manifest["p8_base_status"] = "P8_COMPETITION_DELIVERY_READY"
    manifest["fact_source"] = "competition_fact_sheet_v3_2.json"
    manifest["long_form_writing_package"] = "deliverables/Career_Starmap_v3.2_个人负责模块最终交付说明.md"
    manifest["current_full_run"] = {
        "path": "outputs/full_2022_2026_v3_1",
        "duplicate_aware": True,
        "target_cutoff": "2026-03-10",
        "candidate_count": 164,
        "frozen": True,
    }
    manifest["current_delivery"] = {
        "handoff": "handoff/CURRENT_DELIVERY.md",
        "presentation": "handoff/ppt/Career_Starmap_v3.2_核心展示页终稿.pptx",
        "github_export": "github_export/Career-Starmap",
        "external_package_root": "outputs/competition_v3_2/final_external_delivery",
        "video_in_scope": False,
    }
    for script in [
        "scripts/finalize_competition_v3_2_community_post_review.py",
        "scripts/build_competition_v3_2_final_handoff.py",
        "scripts/audit_competition_v3_2_final_handoff.py",
    ]:
        if script not in manifest["current_scripts"]:
            manifest["current_scripts"].append(script)
    manifest["current_outputs"] = [
        "outputs/full_2022_2026_v3_1",
        "outputs/competition_v3_2",
    ]
    write_json(manifest_path, manifest)


def build_public_assets(facts: dict) -> None:
    asset_root = ROOT / "competition_assets" / "v3_2"
    asset_root.mkdir(parents=True, exist_ok=True)
    comparison = {
        "schema_version": "career_starmap_public_community_comparison_v3_2",
        "decision": facts["community_human_review"]["decision"],
        "default_backend": facts["community_human_review"]["default_backend"],
        "metrics": {
            method: {
                "n": values["n"],
                "new_count": values["new_count"],
                "new_precision_at_20": values["new_precision_at_20"],
                "binary_ndcg_at_20": values["binary_ndcg_at_20"],
                "actionable_governance_yield_at_20": values["actionable_governance_yield_at_20"],
            }
            for method, values in facts["community_human_review"]["direct_task_metrics"].items()
        },
        "semantic_convergence": facts["community_human_review"]["semantic_convergence"],
        "boundary": "Internal Top20 human review per method; descriptive competition evidence only.",
    }
    write_json(asset_root / "community_algorithm_comparison.json", comparison)
    (asset_root / "README.md").write_text(
        "# v3.2公开展示聚合资产\n\n"
        "仅包含安全聚合指标与展示预览，不包含原始JD、人工填写表、审核人或候选级敏感证据。\n",
        encoding="utf-8",
    )
    shutil.copy2(
        ROOT / "handoff/ppt/Career_Starmap_v3.2_核心展示页终稿_预览.png",
        asset_root / "core_slides_preview.png",
    )


def sync_export() -> None:
    safe_remove_tree(EXPORT / "handoff", EXPORT)
    for relative in [
        "README.md", "QUICKSTART.md", "HANDOFF.md", "competition_fact_sheet.json",
        "competition_fact_sheet_v3_2.json", "current_main_chain_manifest.json",
        "requirements-experiments.txt",
    ]:
        copy_file(relative)
    for relative in ["docs/project_docs/current", "competition_assets/v3_2", "src/agent_governance"]:
        copy_tree(relative)

    safe_remove_tree(EXPORT / "deliverables", EXPORT)
    for relative in [
        "deliverables/README.md",
        "deliverables/Career_Starmap_v3.2_个人负责模块最终交付说明.md",
    ]:
        copy_file(relative)

    for relative in [
        "handoff/README.md", "handoff/CURRENT_DELIVERY.md",
        "handoff/ppt/v3_2_key_numbers.md", "handoff/ppt/v3_2_core_slides_final.md",
        "handoff/ppt/Career_Starmap_v3.2_核心展示页终稿.pptx",
        "handoff/ppt/Career_Starmap_v3.2_核心展示页终稿_预览.png",
        "handoff/defense/v3_2_final_q_and_a.md", "handoff/defense/claim_boundary.md",
        "docs/project_docs/plans/Career_Starmap_v3.2_Competition_最终详细TODO.md",
        "docs/project_docs/plans/Career_Starmap_v3.2_Competition_执行结果与实验结论.md",
        "src/discovery/community_backends.py",
        "tests/test_agent_governance_evolution.py",
        "tests/test_competition_v3_2_community_backends.py",
    ]:
        copy_file(relative)

    excluded_v3_2_scripts = {
        "audit_competition_v3_2_community_post_review_package.py",
        "audit_competition_v3_2_final_handoff.py",
        "finalize_competition_v3_2_community_post_review.py",
    }
    safe_v3_2_scripts = [
        path for path in sorted((ROOT / "scripts").glob("*competition_v3_2*.py"))
        if path.name not in excluded_v3_2_scripts
    ]
    safe_v3_2_scripts.append(ROOT / "scripts/reproduce_competition_v3_2_clean_demo.py")
    for source in safe_v3_2_scripts:
        destination = EXPORT / "scripts" / source.name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)

    for source in sorted((ROOT / "config").glob("competition_v3_2*.json")) + [
        ROOT / "config/experiments_2026_v3_protocol.json",
        ROOT / "config/full_2022_2026_v3_1.json",
    ]:
        destination = EXPORT / "config" / source.name
        destination.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, destination)

    video = EXPORT / "handoff/video"
    safe_remove_tree(video, EXPORT)
    inspect = EXPORT / "handoff/ppt/Career_Starmap_v3.2_核心展示页终稿.pptx.inspect.ndjson"
    if inspect.exists():
        inspect.unlink()

    test_text = '''from __future__ import annotations

import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def test_v3_2_current_delivery_contract():
    facts = json.loads((ROOT / "competition_fact_sheet_v3_2.json").read_text(encoding="utf-8"))
    assert facts["readiness_label"] == "JD_DISCOVERY_V3_2_FINAL_EXTERNAL_DELIVERY_READY"
    assert facts["graph_and_candidates"]["candidate_count"] == 164
    assert facts["community_human_review"]["decision"] == "NO_CLEAR_WINNER_KEEP_BASELINE"
    assert facts["autonomous_evolution"]["promotion_decision"] == "KEEP_CHAMPION"


def test_v3_2_public_scope_is_safe():
    assert not (ROOT / "outputs").exists()
    assert not (ROOT / "data/raw").exists()
    assert not (ROOT / "handoff/video").exists()
    assert not list(ROOT.rglob("*.inspect.ndjson"))
    assert (ROOT / "handoff/ppt/Career_Starmap_v3.2_核心展示页终稿.pptx").is_file()
'''
    test_path = EXPORT / "tests/test_v3_2_delivery.py"
    test_path.parent.mkdir(parents=True, exist_ok=True)
    test_path.write_text(test_text, encoding="utf-8")

    public_test = EXPORT / "tests/test_public_package.py"
    if public_test.exists():
        text = public_test.read_text(encoding="utf-8")
        text = text.replace('"handoff/video/video_demo_script.md",', '"handoff/CURRENT_DELIVERY.md",')
        text = text.replace('"handoff/ppt/ppt_storyline.md",', '"handoff/ppt/v3_2_core_slides_final.md",')
        text = text.replace('"handoff/defense/technical_q_and_a.md",', '"handoff/defense/v3_2_final_q_and_a.md",')
        public_test.write_text(text, encoding="utf-8")

    for cache_dir in sorted(EXPORT.rglob("__pycache__"), reverse=True):
        if cache_dir.is_dir():
            safe_remove_tree(cache_dir, EXPORT)
    safe_remove_tree(EXPORT / ".pytest_cache", EXPORT)

    manifest = {
        "schema_version": "career_starmap_github_friendly_manifest_v3_2",
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "root": "Career-Starmap",
        "scope": "source, synthetic samples, aggregate competition facts, documentation and presentation; no raw/full outputs",
        "files": file_manifest(EXPORT, {"github_friendly_manifest.json"}),
    }
    write_json(EXPORT / "github_friendly_manifest.json", manifest)


def build_external_packages() -> None:
    safe_remove_tree(FINAL, ROOT / "outputs/competition_v3_2")
    competition = FINAL / "competition_upload"
    competition.mkdir(parents=True, exist_ok=True)
    selected = {
        "competition_fact_sheet_v3_2.json": ROOT / "competition_fact_sheet_v3_2.json",
        "CURRENT_DELIVERY.md": ROOT / "handoff/CURRENT_DELIVERY.md",
        "Career_Starmap_v3.2_个人负责模块最终交付说明.md": ROOT / "deliverables/Career_Starmap_v3.2_个人负责模块最终交付说明.md",
        "Career_Starmap_v3.2_核心展示页终稿.pptx": ROOT / "handoff/ppt/Career_Starmap_v3.2_核心展示页终稿.pptx",
        "Career_Starmap_v3.2_核心展示页终稿_预览.png": ROOT / "handoff/ppt/Career_Starmap_v3.2_核心展示页终稿_预览.png",
        "v3_2_key_numbers.md": ROOT / "handoff/ppt/v3_2_key_numbers.md",
        "v3_2_final_q_and_a.md": ROOT / "handoff/defense/v3_2_final_q_and_a.md",
        "community_algorithm_comparison.json": ROOT / "competition_assets/v3_2/community_algorithm_comparison.json",
        "V32_T35_community_post_review_final_audit.json": AUDITS / "V32_T35_community_post_review_final_audit.json",
    }
    for name, source in selected.items():
        shutil.copy2(source, competition / name)
    manifest = {
        "schema_version": "career_starmap_competition_upload_manifest_v3_2",
        "scope_exclusions": ["raw JD", "full structured JD", "filled review workbook", "reviewer identity", "video"],
        "files": file_manifest(competition, {"manifest.json"}),
    }
    write_json(competition / "manifest.json", manifest)

    github_zip = FINAL / "Career_Starmap_v3.2_GitHub上传包.zip"
    competition_zip = FINAL / "Career_Starmap_v3.2_比赛展示与交接包.zip"
    zip_tree(EXPORT, github_zip, "Career-Starmap")
    zip_tree(competition, competition_zip, "Career_Starmap_v3.2_比赛展示与交接包")
    write_json(
        FINAL / "delivery_manifest.json",
        {
            "schema_version": "career_starmap_final_external_delivery_manifest_v3_2",
            "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
            "packages": [
                {"path": github_zip.name, "size": github_zip.stat().st_size, "sha256": sha256(github_zip)},
                {"path": competition_zip.name, "size": competition_zip.stat().st_size, "sha256": sha256(competition_zip)},
            ],
            "video_in_scope": False,
            "contains_raw_jd": False,
            "contains_filled_human_review_workbooks": False,
        },
    )


def main() -> None:
    facts = build_fact_sheet()
    update_compatibility_files(facts)
    build_public_assets(facts)
    sync_export()
    build_external_packages()
    print(json.dumps({
        "status": "PASS",
        "fact_sheet": "competition_fact_sheet_v3_2.json",
        "github_export": str(EXPORT.relative_to(ROOT)),
        "external_delivery": str(FINAL.relative_to(ROOT)),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
