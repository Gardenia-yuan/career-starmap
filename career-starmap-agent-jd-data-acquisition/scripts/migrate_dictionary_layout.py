#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把V0—V4 Pro候选字典复制到统一版本仓库并生成registry。

原始输出目录保留为运行审计证据；新目录是业务代码唯一应读取的canonical入口。
默认只预览，传入 ``--execute`` 才写文件。
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path
from typing import Any, Dict


ROOT = Path(__file__).resolve().parents[1]
TARGET_ROOT = ROOT / "data" / "dictionaries" / "versions"
REGISTRY_PATH = ROOT / "data" / "dictionaries" / "registry.json"
CANONICAL_NAMES = {
    "position": "position_dict.reviewed.json",
    "skill": "skill_dict.reviewed.json",
    "responsibility": "responsibility_dict.reviewed.json",
    "scenario": "scenario_dict.reviewed.json",
}
REVIEWED_NAMES = {
    "position": "position_dict.reviewed.json",
    "skill": "skill_dict.reviewed.json",
    "responsibility": "responsibility_dict.reviewed.json",
    "scenario": "scenario_dict.reviewed.json",
}


def reviewed(directory: Path) -> Dict[str, Path]:
    return {kind: directory / filename for kind, filename in REVIEWED_NAMES.items()}


VERSION_SOURCES: Dict[str, Dict[str, Any]] = {
    "v0_seed": {
        "status": "seed",
        "parent": None,
        "method": "legacy_seed_sources",
        "source_run": "archive/source_deliveries/legacy_2026",
        "approval_method": "legacy_delivery_baseline",
        "blind_test_status": "not_applicable",
        "sources": {
            "position": ROOT / "archive" / "source_deliveries" / "legacy_2026"
            / "dictionaries2026" / "position_dict.json",
            "skill": ROOT / "archive" / "source_deliveries" / "legacy_2026"
            / "dictionaries2026" / "skill_dict.json",
            "responsibility": ROOT / "data" / "dictionaries" / "sample_2022_2026"
            / "职责类别归一化字典_2022-2026小样本.json",
            "scenario": ROOT / "data" / "dictionaries" / "sample_2022_2026"
            / "应用场景归一化字典_2022-2026小样本.json",
        },
    },
    "v1_bootstrap": {
        "status": "historical",
        "parent": "v0_seed",
        "method": "bootstrap_iteration_01",
        "source_run": "outputs/dictionary_bootstrap_2022_2026/iteration_01",
        "approval_method": "flash_pro_reviewed_bootstrap",
        "blind_test_status": "not_applicable",
        "sources": reviewed(
            ROOT / "outputs" / "dictionary_bootstrap_2022_2026"
            / "iteration_01" / "reviewed_dictionaries"
        ),
    },
    "v2_bootstrap": {
        "status": "historical",
        "parent": "v1_bootstrap",
        "method": "bootstrap_iteration_02",
        "source_run": "outputs/dictionary_bootstrap_2022_2026/iteration_02",
        "approval_method": "flash_pro_reviewed_bootstrap",
        "blind_test_status": "not_applicable",
        "sources": reviewed(
            ROOT / "outputs" / "dictionary_bootstrap_2022_2026"
            / "iteration_02" / "reviewed_dictionaries"
        ),
    },
    "v3_frozen": {
        "status": "production_frozen",
        "parent": "v2_bootstrap",
        "method": "bootstrap_iteration_03_and_full_rerun",
        "source_run": "outputs/dictionary_bootstrap_2022_2026/iteration_03",
        "approval_method": "flash_pro_consensus_and_full_rerun",
        "blind_test_status": "current_production_before_future_300_blind_test",
        "sources": reviewed(
            ROOT / "outputs" / "dictionary_bootstrap_2022_2026"
            / "iteration_03" / "reviewed_dictionaries"
        ),
    },
    "v4_candidate": {
        "status": "candidate",
        "parent": "v3_frozen",
        "method": "deterministic_curated_improvement",
        "source_run": "outputs/dictionary_improvement_v4",
        "approval_method": "deterministic_rules_and_existing_development_labels",
        "blind_test_status": "pending_future_300",
        "sources": reviewed(
            ROOT / "outputs" / "dictionary_improvement_v4" / "reviewed_dictionaries"
        ),
    },
    "v4_pro_candidate": {
        "status": "candidate_waiting_blind_test",
        "parent": "v4_candidate",
        "method": "deepseek_v4_pro_automatic_update_on_legacy_development_sets",
        "source_run": "outputs/dictionary_improvement_v4/pro_auto_update",
        "approval_method": "deepseek_v4_pro_with_programmatic_safety_gates",
        "blind_test_status": "pending_future_300",
        "sources": reviewed(
            ROOT / "outputs" / "dictionary_improvement_v4"
            / "pro_auto_update" / "reviewed_dictionaries"
        ),
    },
}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def count(kind: str, path: Path) -> int:
    data = json.loads(path.read_text(encoding="utf-8"))
    if kind == "position":
        return len(data.get("position_standard", {}))
    if kind == "skill":
        return len(data.get("skills", {}))
    if kind == "responsibility":
        return len(data.get("responsibility_taxonomy", []))
    return len(data.get("scenario_dictionary", []))


def build_registry(execute: bool) -> Dict[str, Any]:
    registry: Dict[str, Any] = {
        "schema_version": "2.0",
        "updated_at": "2026-07-23",
        "canonical_root": "data/dictionaries/versions",
        "aliases": {
            "seed": "v0_seed",
            "production": "v3_frozen",
            "formal": "v3_frozen",
            "v4_base": "v4_candidate",
            "candidate": "v4_pro_candidate",
        },
        "versions": {},
        "policy": {
            "production": "只有完成盲测和全量重跑的版本才能指向production",
            "candidate": "候选版允许开发评估，不得与production全量结果混用",
            "source_outputs": "outputs中的原字典保留为审计证据，不再作为业务代码默认入口",
        },
    }
    for version, spec in VERSION_SOURCES.items():
        target_dir = TARGET_ROOT / version
        files: Dict[str, Any] = {}
        if execute and target_dir.exists():
            # 清除本迁移脚本早期预览版使用的四个旧canonical文件名。
            for legacy_name in ("position.json", "skill.json", "responsibility.json", "scenario.json"):
                legacy_path = (target_dir / legacy_name).resolve()
                if legacy_path.parent != target_dir.resolve():
                    raise RuntimeError(f"拒绝清理意外路径：{legacy_path}")
                if legacy_path.exists():
                    legacy_path.unlink()
        for kind, source in spec["sources"].items():
            if not source.exists():
                raise FileNotFoundError(f"{version} 缺少 {kind} 来源：{source}")
            target = target_dir / CANONICAL_NAMES[kind]
            if execute:
                target_dir.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
            inspected = target if execute else source
            files[kind] = {
                "path": str(target.relative_to(ROOT)).replace("\\", "/"),
                "sha256": sha256(inspected),
                "standard_count": count(kind, inspected),
                "source_snapshot": str(source.relative_to(ROOT)).replace("\\", "/"),
            }
        registry["versions"][version] = {
            "status": spec["status"],
            "parent": spec["parent"],
            "method": spec["method"],
            "canonicalized_at": "2026-07-23",
            "source_run": spec["source_run"],
            "approval_method": spec["approval_method"],
            "blind_test_status": spec["blind_test_status"],
            "extractor_compatibility": "reviewed_dictionary_schema_v1",
            "files": files,
        }
        if execute:
            (target_dir / "manifest.json").write_text(
                json.dumps(registry["versions"][version], ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
    if execute:
        REGISTRY_PATH.parent.mkdir(parents=True, exist_ok=True)
        REGISTRY_PATH.write_text(
            json.dumps(registry, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
    return registry


def main() -> None:
    parser = argparse.ArgumentParser(description="建立统一V0—V4字典版本仓库")
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    registry = build_registry(args.execute)
    print(json.dumps({
        "execute": args.execute,
        "registry": str(REGISTRY_PATH),
        "versions": {
            version: {
                kind: item["standard_count"]
                for kind, item in entry["files"].items()
            }
            for version, entry in registry["versions"].items()
        },
        "production": registry["aliases"]["production"],
        "candidate": registry["aliases"]["candidate"],
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
