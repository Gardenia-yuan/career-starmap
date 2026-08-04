"""Honest, lightweight metadata for the competition demonstration console.

The overview is intentionally built from tracked manifests instead of running the
research pipelines on every page load.  It describes what can be demonstrated in
this checkout; it is not an accuracy report or a production-readiness probe.
"""

from __future__ import annotations

import json
import os
from collections.abc import Mapping
from pathlib import Path
from typing import Any

DEMO_RESUME = (
    "本科，4年人工智能应用开发经验。\n"
    "熟练掌握 Python 和 FastAPI，熟悉 Docker、SQL 与 Git。\n"
    "参与企业知识库项目，使用 RAG 和向量数据库完成检索增强服务。"
)

DEMO_TRUST_RECORDS = [
    {
        "title": "企业知识库智能应用工程师",
        "company": "星图科技",
        "provider": "公开招聘平台A",
        "published_at": "2026-07-18",
        "description": "负责 Python、RAG 与企业知识库服务开发。",
        "content_hash": "demo-evidence-a",
    },
    {
        "title": "RAG应用工程师",
        "company": "云帆智能",
        "provider": "公开招聘平台B",
        "published_at": "2026-07-20",
        "description": "建设检索增强应用，要求 Python 与向量数据库经验。",
        "content_hash": "demo-evidence-b",
    },
]

DEMO_NORMALIZED_JDS = [
    {
        "jd_id": "JD_DEMO_GRAPH_01",
        "year": 2026,
        "raw_job_title": "企业知识库研发工程师",
        "standard_job_id": "JOB_RAG_ENGINEER",
        "standard_job_name": "RAG工程师",
        "cleaned_description": "负责 Python、RAG 与向量数据库服务开发。",
        "company": "星图科技",
        "source_platform": "公开招聘平台A",
        "dictionary_version": "v3_frozen",
        "extraction_confidence": 0.91,
        "normalized_skills": [
            {"standard_name": "Python", "confidence": 0.94},
            {"standard_name": "RAG", "confidence": 0.91},
        ],
    }
]

DEMO_ABILITY_CHANGES = [
    {
        "change_id": "CHANGE_DEMO_01",
        "standard_job_id": "JOB_RAG_ENGINEER",
        "standard_job_name": "RAG工程师",
        "item_name": "向量数据库",
        "item_type": "技能",
        "change_type": "增强",
        "target_year": 2026,
        "baseline_years": [2023, 2024, 2025],
        "baseline_frequency": 0.34,
        "current_frequency": 0.57,
        "change_strength": 0.23,
        "confidence": 0.88,
        "partial_year": False,
        "review_status": "已批准",
        "representative_jd_ids": ["JD_DEMO_01", "JD_DEMO_02"],
    }
]

LAYERS = [
    {
        "index": 1,
        "name": "多源数据层",
        "implementation_status": "implemented",
        "verification_status": "component_and_closed_loop_verified",
        "summary": "采集服务、任务队列、版本留痕、来源契约与离线双来源演示输入均已接入闭环。",
    },
    {
        "index": 2,
        "name": "数据清洗与可信度评估层",
        "implementation_status": "implemented",
        "verification_status": "automated_tests",
        "summary": "跨年清洗、标准化、去重、多源可信度评分和持续采集消费者均已接入。",
    },
    {
        "index": 3,
        "name": "岗位与能力抽取层",
        "implementation_status": "implemented",
        "verification_status": "development_set_only",
        "summary": "岗位、技能、职责与场景抽取代码和版本化字典已整合；当前评估集不是独立盲测集。",
    },
    {
        "index": 4,
        "name": "新岗位发现与既有岗位能力更新层",
        "implementation_status": "implemented",
        "verification_status": "closed_loop_and_automated_tests",
        "summary": "发现、证据约束岗位定义、既有岗位变化与审核门禁已由七层闭环统一调度。",
    },
    {
        "index": 5,
        "name": "岗位能力知识图谱层",
        "implementation_status": "implemented",
        "verification_status": "local_publication_and_neo4j_adapter",
        "summary": "技能级图谱可交互预览；批准内容幂等写入本地图谱，full profile 同步写入 Neo4j。",
    },
    {
        "index": 6,
        "name": "简历解析与人岗匹配层",
        "implementation_status": "demo_ready",
        "verification_status": "automated_tests",
        "summary": "文本、TXT、PDF、DOCX 解析，隐私脱敏、证据约束匹配和 MinerU 可选适配已打通。",
    },
    {
        "index": 7,
        "name": "可视化展示与学习路径推荐层",
        "implementation_status": "demo_ready",
        "verification_status": "api_and_static_checks",
        "summary": "总览、诊断、证据图谱、人工审核和先修关系学习路径在统一页面展示。",
    },
]


def _read_json(path: Path) -> dict[str, Any] | None:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        return None
    return value if isinstance(value, dict) else None


def _demo_target(root: Path) -> dict[str, Any]:
    path = root / "examples" / "system_demo" / "target_role.json"
    value = _read_json(path)
    if (
        value
        and str(value.get("role_name") or value.get("job_name") or "").strip()
        and isinstance(value.get("required_skills"), list)
        and value["required_skills"]
    ):
        return value
    # The fallback keeps installed/Docker packages demonstrable even when the
    # repository-only example directory is not included in the image.
    return {
        "schema_version": "1.0",
        "role_name": "企业知识库智能应用工程师",
        "minimum_education": "本科",
        "minimum_experience_years": 3,
        "required_skills": [
            {
                "skill": "Python",
                "status": "已验证",
                "confidence": 0.94,
                "evidence_ids": ["JD_DEMO_01", "JD_DEMO_02"],
            },
            {
                "skill": "RAG",
                "status": "已验证",
                "confidence": 0.91,
                "evidence_ids": ["JD_DEMO_01", "JD_DEMO_02"],
            },
            {
                "skill": "LangChain",
                "status": "已验证",
                "confidence": 0.86,
                "evidence_ids": ["JD_DEMO_03"],
            },
            {
                "skill": "Kubernetes",
                "status": "待审核",
                "confidence": 0.45,
                "evidence_ids": ["JD_DEMO_04"],
            },
        ],
        "bonus_skills": [
            {
                "skill": "Docker",
                "status": "已验证",
                "confidence": 0.82,
                "evidence_ids": ["JD_DEMO_02"],
            }
        ],
        "core_responsibilities": [
            {
                "text": "构建企业知识库检索增强服务",
                "status": "已验证",
                "evidence_ids": ["JD_DEMO_01"],
            }
        ],
        "typical_scenarios": [
            {
                "text": "企业内部知识库问答",
                "status": "已验证",
                "evidence_ids": ["JD_DEMO_01"],
            }
        ],
        "generation_mode": "offline_demo",
        "validation_policy": "仅已验证能力进入正式匹配。",
        "evidence_summary": {
            "retrieved_jd_count": 4,
            "note": "演示数据不作为竞赛准确率证据。",
        },
    }


def _dictionary_summary(root: Path, dictionary_version: str) -> dict[str, Any]:
    registry = _read_json(root / "data" / "dictionaries" / "registry.json") or {}
    aliases = registry.get("aliases")
    if not isinstance(aliases, Mapping):
        aliases = {}
    resolved = str(aliases.get(dictionary_version) or dictionary_version)
    versions = registry.get("versions")
    if not isinstance(versions, Mapping):
        versions = {}
    metadata = versions.get(resolved)
    if not isinstance(metadata, Mapping):
        metadata = {}
    files = metadata.get("files")
    if not isinstance(files, Mapping):
        files = {}
    counts = {
        name: value.get("standard_count", 0)
        for name, value in files.items()
        if isinstance(value, dict)
    }
    return {
        "requested_version": dictionary_version,
        "resolved_version": resolved,
        "status": metadata.get("status", "unavailable"),
        "standard_counts": counts,
        "total_standard_entries": sum(
            int(count) for count in counts.values() if isinstance(count, int)
        ),
        "blind_test_status": metadata.get("blind_test_status", "unknown"),
    }


def _data_summary(root: Path) -> dict[str, Any]:
    development = (
        _read_json(root / "data" / "evaluation" / "development" / "manifest.json") or {}
    )
    raw_manifest = _read_json(root / "data" / "manifests" / "raw_sources.json") or {}
    datasets = raw_manifest.get("datasets")
    if not isinstance(datasets, list):
        datasets = []
    by_availability: dict[str, int] = {}
    for item in datasets:
        if isinstance(item, dict):
            availability = str(item.get("availability") or "unknown")
            by_availability[availability] = by_availability.get(availability, 0) + 1
    return {
        "development_rows": development.get("total_unique_target_rows"),
        "development_is_blind_test": bool(development.get("blind_test", False)),
        "dataset_availability": by_availability,
        "raw_data_committed": any(
            isinstance(item, dict)
            and item.get("dataset_id") == "main-cross-year-2022-2026"
            and item.get("availability") == "tracked"
            for item in datasets
        ),
    }


def build_platform_overview(
    root: Path,
    *,
    dictionary_version: str,
) -> dict[str, Any]:
    """Return a versioned demonstration catalog with explicit evidence boundaries."""

    return {
        "schema_version": "1.0",
        "project": "职海星图 Career StarMap",
        "data_scope": "bundled_demo",
        "is_accuracy_evidence": False,
        "positioning": (
            "七层已通过统一编排接成可重复闭环：数据、清洗可信度、能力抽取、"
            "新岗位与演化、图谱、简历匹配和学习路径可一次运行并进入人工审核发布。"
        ),
        "layers": [dict(layer) for layer in LAYERS],
        "workflows": [
            {
                "name": "简历解析 → 人岗诊断 → 学习路径",
                "status": "demo_ready",
            },
            {
                "name": "多源证据 → 可信度评分 → 图谱预览",
                "status": "demo_ready",
            },
            {
                "name": "多源数据 → 七层闭环 → 新旧岗位案例",
                "status": "closed_loop_ready",
            },
            {
                "name": "审核通过 → Neo4j 正式发布",
                "status": "local_publish_ready_neo4j_optional",
            },
        ],
        "dictionary": _dictionary_summary(root, dictionary_version),
        "data_availability": _data_summary(root),
        "demo_resume": DEMO_RESUME,
        "demo_target": _demo_target(root),
        "demo_trust_records": [dict(item) for item in DEMO_TRUST_RECORDS],
        "demo_normalized_jds": [dict(item) for item in DEMO_NORMALIZED_JDS],
        "demo_ability_changes": [dict(item) for item in DEMO_ABILITY_CHANGES],
        "knowledge_graph_dashboard_url": (
            os.getenv("CAREER_KG_DASHBOARD_URL", "").strip() or None
        ),
        "boundaries": [
            "内置示例仅用于功能演示，不是独立盲测或准确率证明。",
            "根平台健康信息表示代码和配置存在，不等同于外部服务已经就绪。",
            "未配置 full profile 时不会自动写入 Neo4j；批准内容仍会写入本地可审计图谱。",
            "主跨年原始数据未随 Git 仓库分发，知识图谱大文件可能仍是 Git LFS 指针。",
        ],
    }
