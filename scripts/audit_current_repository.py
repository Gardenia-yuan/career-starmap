from __future__ import annotations

import csv
import json
import os
from collections import Counter
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
JSON_OUTPUT = ROOT / "repository_inventory.json"
CSV_OUTPUT = ROOT / "repository_file_roles.csv"

SKIP_ROOTS = {
    ".git", ".venv", ".cache", ".codex_work", "github_export", "tmp",
    "archive", "node_modules", "dist", "build",
}
RESTRICTED_TERMS = {"blind", "holdout", "盲测", "最终测试"}
CURRENT_OUTPUTS = {
    "discovery_phase0_to4_v3",
    "phase5_candidate_semantic_enrichment_v1",
    "phase5_5_existing_role_semantic_baseline_v1",
    "phase6_candidate_agent_governance_v1",
    "phase6_1_governance_rule_recalibration_v2",
    "phase6_2_human_review_queue_v1",
    "phase6_3_human_review_validation_v1",
    "phase6_3_reviewed_governance_v1",
    "phase7_existing_position_dual_channel_v1",
    "p8_competition_evidence_v1",
    "p8_competition_delivery_v1",
}
SUPPORTING_OUTPUTS = {
    "agent_governance_v1_3_acceptance",
    "competition_jd_acceptance_v1",
    "competition_showcase_v1",
    "p8_competition_experiment_work_v1",
    "dictionary_build_candidate_v1",
}
MAIN_SCRIPTS = {
    "run_discovery_phase0_to4.py",
    "run_phase5_candidate_semantic_enrichment.py",
    "run_phase5_5_existing_role_semantic_baseline.py",
    "run_phase6_1_governance_rule_recalibration.py",
    "run_phase6_2_human_review_queue.py",
    "run_phase6_3_human_review_validation.py",
    "run_phase7_existing_position_dual_channel.py",
    "run_p8_competition_evidence.py",
    "build_p8_competition_delivery.py",
    "run_github_smoke.py",
}


def safe_relative(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


def restricted_metadata_only(relative: str) -> bool:
    lowered = relative.casefold()
    return relative.startswith("data/evaluation/") or any(term in lowered for term in RESTRICTED_TERMS)


def classify(relative: str) -> tuple[str, str, str]:
    parts = relative.split("/")
    name = parts[-1]
    if relative.startswith("docs/project_docs/current/"):
        return "CURRENT", "DOCUMENTATION", "当前项目知识库"
    if relative.startswith("docs/project_docs/archive/") or relative.startswith("archive/"):
        return "HISTORICAL", "ARCHIVE", "历史追溯或可恢复归档"
    if restricted_metadata_only(relative):
        return "RESTRICTED", "EVALUATION", "仅登记元数据；禁止发现链读取和公开"
    if relative.startswith("data/raw/"):
        return "CURRENT_LOCAL", "RAW_DATA", "本地原始 JD 输入；不公开"
    if relative.startswith("data/dictionaries/versions/main_pipeline_candidate_v2/"):
        return "CURRENT", "DICTIONARY", "当前 v2 结构化主链字典"
    if relative.startswith("data/dictionaries/"):
        return "SUPPORTING", "DICTIONARY_LINEAGE", "字典版本血缘、样本或历史版本"
    if relative.startswith("data/samples/"):
        return "SUPPORTING", "SAMPLE_DATA", "开发和字段理解样本"
    if relative.startswith("outputs/") and len(parts) > 1:
        output = parts[1]
        if output in CURRENT_OUTPUTS:
            status = "FROZEN" if output == "p8_competition_evidence_v1" else "CURRENT"
            return status, "PIPELINE_OUTPUT", f"当前阶段产物：{output}"
        if output in SUPPORTING_OUTPUTS:
            return "SUPPORTING", "EVIDENCE_OUTPUT", "当前比赛证据链引用的支撑产物"
        return "HISTORICAL", "HISTORICAL_OUTPUT", "旧口径、消融或历史运行"
    if relative.startswith("scripts/"):
        if name in MAIN_SCRIPTS:
            return "CURRENT", "MAIN_ENTRY", "当前 P0—P8 阶段入口"
        return "SUPPORTING", "REPLAY_OR_TOOL", "实验重放、审计或辅助运行入口"
    if relative.startswith(("src/discovery/", "src/agent_governance/", "src/competition/")):
        return "CURRENT", "CORE_SOURCE", "发现、治理或比赛证据核心实现"
    if relative.startswith(("src/acquisition/", "src/analytics/", "src/common/", "src/pipeline/", "src/preprocessing/")):
        status = "COMPATIBILITY" if "restored_skill_v33" in relative else "CURRENT_DEPENDENCY"
        return status, "SOURCE_DEPENDENCY", "结构化、公共、分析或兼容依赖"
    if relative.startswith("config/"):
        return "CURRENT_OR_SUPPORTING", "CONFIG", "主链、实验、成本或安全配置"
    if relative.startswith("tests/"):
        return "CURRENT_OR_SUPPORTING", "TEST", "当前主链、证据链或历史兼容回归"
    if relative.startswith("competition_assets/"):
        return "CURRENT", "COMPETITION_ASSET", "P8 图表、案例和解释"
    if relative.startswith("handoff/"):
        return "CURRENT", "TEAM_HANDOFF", "PPT、视频或答辩交接"
    if relative.startswith("deliverables/"):
        return "CURRENT", "WRITING_DELIVERABLE", "大型写作材料或交付说明"
    if relative.startswith("career-starmap-agent-jd-data-acquisition/"):
        return "OPTIONAL", "OPTIONAL_SERVICE", "可选多来源 JD 输入服务"
    if relative.startswith("tools/"):
        return "CURRENT_DEPENDENCY", "MAINTENANCE_TOOL", "字典和数据维护工具"
    if name.endswith(".md"):
        return "CURRENT_OR_SUPPORTING", "DOCUMENTATION", "根导航、规范或当前说明"
    return "CURRENT_OR_SUPPORTING", "PROJECT_FILE", "项目配置、清单或工程文件"


def collect() -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for current_root, dirnames, filenames in os.walk(ROOT):
        dirnames[:] = sorted(
            name for name in dirnames
            if name not in SKIP_ROOTS
            and name != "__pycache__"
            and not name.startswith(".pytest")
        )
        base = Path(current_root)
        for filename in sorted(filenames):
            path = base / filename
            relative = safe_relative(path)
            status, role, reason = classify(relative)
            rows.append(
                {
                    "path": relative,
                    "status": status,
                    "role": role,
                    "reason": reason,
                    "size_bytes": path.stat().st_size,
                    "extension": path.suffix.lower() or "[none]",
                    "content_scanned": not restricted_metadata_only(relative),
                }
            )
    rows.sort(key=lambda row: row["path"])
    return rows


def main() -> int:
    rows = collect()
    status_counts = Counter(row["status"] for row in rows)
    role_counts = Counter(row["role"] for row in rows)
    area_counts = Counter(row["path"].split("/", 1)[0] for row in rows)
    payload = {
        "schema_version": "career_starmap_repository_inventory_v1",
        "updated_at": "2026-08-12",
        "scope": "active project files excluding archives, git, virtual environments, generated GitHub export, dependency bundles and temp",
        "restricted_policy": "data/evaluation and restricted-name paths are metadata-only",
        "file_count": len(rows),
        "status_counts": dict(sorted(status_counts.items())),
        "role_counts": dict(sorted(role_counts.items())),
        "area_counts": dict(sorted(area_counts.items())),
        "files": rows,
    }
    JSON_OUTPUT.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    with CSV_OUTPUT.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]))
        writer.writeheader()
        writer.writerows(rows)
    print(json.dumps({key: payload[key] for key in ("file_count", "status_counts", "area_counts")}, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
