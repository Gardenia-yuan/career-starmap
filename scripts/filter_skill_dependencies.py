"""Filter skill dependency evidence according to learning-prerequisite rules.

Relations moved by this script are retained in the low-confidence audit file;
they are not silently discarded.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "data/learn_path_analysis/skill_dependencies_evidence.json"
LOW = ROOT / "data/learn_path_analysis/low_confidence_skill_dependency_evidence.json"

# Relations that describe implementation languages, platform/tool integration,
# vendor/ecosystem products, deployment co-occurrence, or protocol internals
# rather than a prerequisite for learning the dependent skill.
MOVE_IDS = {f"dep-{i:03d}" for i in [
    # language/superset or runtime/tooling relationships
    23, 36, 38, 39, 42, 44, 45, 52, 53, 54, 57, 64, 65, 71,
    76, 77, 78, 79, 82, 83, 85, 86, 111, 113, 116, 118, 125, 126,
    129, 130, 131, 132, 133, 136, 137, 138, 139, 140, 143, 144, 145,
    146, 148, 149, 150, 151, 153, 154, 155, 156, 157, 160, 161, 162,
    163, 164, 165, 166, 167, 168, 169, 170, 171, 172, 173, 175, 176, 179,
    180, 181, 182, 183, 184, 185, 186, 187, 188, 190, 195, 199, 200,
    201, 202, 204, 205, 206, 207, 210, 216, 217, 218, 220, 222, 233,
    279, 286, 290, 297, 306, 310, 311, 335, 336, 350, 351, 363, 376,
    379, 380, 382, 384, 385, 393, 394, 395, 396, 397, 404, 405, 436,
    464, 465, 468, 475, 476, 477, 478,
]}


def main() -> None:
    source = json.loads(SOURCE.read_text(encoding="utf-8"))
    relations = source.get("relations", [])
    moved = [r for r in relations if r.get("id") in MOVE_IDS]
    kept = [r for r in relations if r.get("id") not in MOVE_IDS]
    # Some historical relation IDs were intentionally skipped while evidence was
    # collected.  They are harmless in this explicit review list.
    unknown = MOVE_IDS - {r.get("id") for r in relations}
    if unknown:
        print(f"note: skipped historical IDs not present in source: {sorted(unknown)}")

    # Preserve prior audit entries and avoid duplicates when rerunning.
    prior = []
    if LOW.exists() and LOW.stat().st_size:
        prior_payload = json.loads(LOW.read_text(encoding="utf-8"))
        prior = prior_payload.get("relations", [])
    by_id = {r.get("id"): r for r in prior}
    by_id.update({r.get("id"): r for r in moved})
    audited = sorted(by_id.values(), key=lambda r: r.get("id", ""))

    source["relations"] = kept
    source["relation_count"] = len(kept)
    # Recompute coverage after filtering.  A skill is covered only when it
    # still participates in at least one retained learning relation.
    try:
        from rag.config import SKILL_PATTERNS
        known = set(SKILL_PATTERNS)
        covered = {x for r in kept for x in (r.get("prerequisite"), r.get("dependent")) if x in known}
        source["covered_skill_count"] = len(covered)
        source["uncovered_skills"] = sorted(known - covered)
    except Exception:
        # Keep existing coverage metadata if the optional config import fails.
        pass
    source["generated_at"] = str(date.today())
    SOURCE.write_text(json.dumps(source, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    low_payload = {
        "schema_version": source.get("schema_version", "1.0"),
        "generated_at": str(date.today()),
        "source_config": source.get("source_config", "rag/config.py"),
        "description": "按学习前置规则筛出的非合格依赖，保留用于审计，不参与学习路径拓扑。",
        "filter_rules": [
            "仅保留缺少B无法理解或完成A官方入门学习，或强烈推荐先学B的关系。",
            "移除语言/软件底层实现、可选集成组件、同生态工具和仅部署搭配关系。",
            "移除仅因协议承载、版本/产品继承而成立的底层关系。",
        ],
        "relation_count": len(audited),
        "relations": audited,
    }
    LOW.write_text(json.dumps(low_payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"kept={len(kept)}, moved_to_low_confidence={len(moved)}, audit_total={len(audited)}")


if __name__ == "__main__":
    main()
