"""Connect persisted Source Hub candidates to the existing JD normalizer.

This module is intentionally a thin integration layer. It reuses the project's
position, skill, responsibility and scenario matching methods unchanged.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

from src.common.dictionary_paths import dictionary_paths
from src.preprocessing.prepare_2026_full_data import (
    PositionMatcher,
    load_json,
    short_patterns,
    text,
)
from src.preprocessing.prepare_cross_year_data import (
    SkillMatcher,
    clean_description,
    normalize_record,
    record_hash,
)

from .source_hub_adapter import candidate_to_normalization_envelope

INDUSTRY_PATTERNS: dict[str, tuple[str, ...]] = {
    "人工智能": (
        r"人工智能",
        r"机器学习",
        r"深度学习",
        r"大模型",
        r"生成式\s*AI",
        r"(?<![A-Za-z0-9])(?:AI|AIGC|LLM|RAG|NLP)(?![A-Za-z0-9])",
        r"计算机视觉",
        r"知识图谱",
        r"智能体",
        r"强化学习",
    ),
    "大数据": (
        r"大数据",
        r"数据工程",
        r"数据仓库",
        r"湖仓",
        r"数据平台",
        r"数据治理",
        r"实时计算",
        r"(?<![A-Za-z0-9])(?:Spark|Flink|Kafka|Hadoop|Iceberg|ClickHouse)(?![A-Za-z0-9])",
    ),
    "智能系统": (
        r"智能系统",
        r"机器人",
        r"自动驾驶",
        r"具身智能",
        r"智能制造",
        r"工业互联网",
        r"嵌入式智能",
        r"智能控制",
        r"(?<![A-Za-z0-9])ROS(?:2)?(?![A-Za-z0-9])",
    ),
    "物联网": (
        r"物联网",
        r"边缘计算",
        r"边缘\s*AI",
        r"传感器网络",
        r"嵌入式",
        r"(?<![A-Za-z0-9])(?:IoT|IIoT|MQTT|KubeEdge|FreeRTOS|OpenHarmony)(?![A-Za-z0-9])",
    ),
}

_COMPILED_PATTERNS = {
    domain: tuple(re.compile(pattern, re.IGNORECASE) for pattern in patterns)
    for domain, patterns in INDUSTRY_PATTERNS.items()
}


def classify_industry_scope(title: str, description: str) -> dict[str, Any]:
    """Return deterministic domain matches and their literal evidence."""

    source = f"{title}\n{description}"
    evidence: dict[str, list[str]] = {}
    for domain, patterns in _COMPILED_PATTERNS.items():
        hits: list[str] = []
        for pattern in patterns:
            match = pattern.search(source)
            if match:
                hits.append(match.group(0))
        if hits:
            evidence[domain] = list(dict.fromkeys(hits))
    return {
        "accepted": bool(evidence),
        "domains": list(evidence),
        "evidence": evidence,
        "policy_version": "ai-bigdata-smart-iot-v1",
    }


class SourceHubCleaningBridge:
    """Normalize Source Hub candidates with production dictionaries."""

    def __init__(self, dictionary_version: str = "production") -> None:
        paths = dictionary_paths(dictionary_version)
        self.dictionary_version = dictionary_version
        self.position_data = load_json(paths["position"])
        skill_data = load_json(paths["skill"])
        responsibility_data = load_json(paths["responsibility"])
        scenario_data = load_json(paths["scenario"])
        self.position_matcher = PositionMatcher(self.position_data)
        self.skill_matcher = SkillMatcher(skill_data)
        self.responsibilities = [
            short_patterns(item, "responsibility_id")
            for item in responsibility_data.get("responsibility_taxonomy", [])
        ]
        self.scenarios = [
            short_patterns(item, "scenario_id")
            for item in scenario_data.get("scenario_dictionary", [])
        ]

    def normalize_candidate(
        self,
        candidate: Mapping[str, Any],
        persisted: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        envelope = candidate_to_normalization_envelope(candidate, persisted)
        row = envelope.source_row
        scope = classify_industry_scope(
            text(row.get("招聘岗位")), clean_description(row.get("职位描述"))
        )
        if not scope["accepted"]:
            raise ValueError(
                "candidate is outside AI, big data, smart systems and IoT scope"
            )
        digest = record_hash(
            envelope.year,
            text(row.get("企业名称")),
            text(row.get("招聘岗位")),
            clean_description(row.get("职位描述")),
        )
        normalized = normalize_record(
            row,
            envelope.year,
            self.position_matcher,
            self.position_data,
            self.skill_matcher,
            self.responsibilities,
            self.scenarios,
            digest,
        )
        normalized["dictionary_version"] = self.dictionary_version
        normalized["industry_scope"] = scope
        normalized["source_url"] = str(candidate.get("source_url") or "") or None
        normalized["source_job_id"] = candidate.get("source_job_id")
        normalized["raw_payload_uri"] = candidate.get("raw_payload_uri")
        normalized["lineage"] = envelope.lineage.attach_normalized(normalized).to_dict()
        return normalized

    def normalize_batch(
        self,
        records: Sequence[Mapping[str, Any]],
    ) -> dict[str, Any]:
        normalized: list[dict[str, Any]] = []
        rejected: list[dict[str, Any]] = []
        seen: set[str] = set()
        reasons: Counter[str] = Counter()
        for index, item in enumerate(records):
            candidate = item.get("candidate", item)
            persisted = item.get("persisted") if "candidate" in item else None
            if not isinstance(candidate, Mapping):
                reason = "candidate must be an object"
                reasons[reason] += 1
                rejected.append({"index": index, "reason": reason})
                continue
            try:
                record = self.normalize_candidate(candidate, persisted)
            except (TypeError, ValueError) as exc:
                reason = str(exc)
                reasons[reason] += 1
                rejected.append(
                    {
                        "index": index,
                        "source_url": str(candidate.get("source_url") or "") or None,
                        "reason": reason,
                    }
                )
                continue
            digest = record["source_record_hash"]
            if digest in seen:
                reason = "exact duplicate within request"
                reasons[reason] += 1
                rejected.append({"index": index, "reason": reason})
                continue
            seen.add(digest)
            normalized.append(record)
        return {
            "schema_version": "1.0",
            "dictionary_version": self.dictionary_version,
            "input_count": len(records),
            "accepted_count": len(normalized),
            "rejected_count": len(rejected),
            "review_required_count": sum(
                bool(record.get("review_priority")) for record in normalized
            ),
            "rejection_reasons": dict(reasons),
            "records": normalized,
            "rejected": rejected,
        }
