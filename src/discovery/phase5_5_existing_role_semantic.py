"""Phase 5.5 historical existing-role semantic baseline enrichment.

This module is deliberately additive.  It reads frozen discovery/Phase 5
artifacts, recalls action-oriented raw spans, performs local BGE diversity
sampling, validates evidence-bound semantic extraction, and builds comparable
role profiles.  It never mutates a dictionary, candidate, or governance result.
"""

from __future__ import annotations

import copy
import hashlib
import json
import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Mapping, Sequence

import numpy as np


SCHEMA_VERSION = "phase5_5_semantic_boundary_v1"
PROMPT_VERSION = "phase5_5_shared_semantic_extractor_v2_bounded"
EMBEDDING_MODEL = "BAAI/bge-small-zh-v1.5"

ACTION_TERMS = (
    "负责", "参与", "设计", "研发", "开发", "优化", "搭建", "实现", "推进",
    "建设", "研究", "分析", "交付", "产出", "支持", "制定", "构建", "训练",
    "部署", "维护", "评估", "测试", "预测", "识别", "解决", "管理", "主导",
)
STRONG_ACTION_TERMS = (
    "负责", "参与", "设计", "研发", "开发", "优化", "搭建", "实现", "推进",
    "建设", "交付", "产出", "制定", "构建", "训练", "部署", "维护", "主导",
)
REQUIREMENT_MARKERS = (
    "任职要求", "资格要求", "岗位要求", "职位要求", "任职资格", "应聘要求",
    "基本要求", "任职条件", "职位资格",
)
REQUIREMENT_ONLY_TERMS = (
    "熟悉", "掌握", "精通", "优先", "学历", "经验", "专业要求", "具备",
    "本科", "硕士", "博士", "年以上", "能力要求",
)
RESPONSIBILITY_MARKERS = (
    "岗位职责", "工作职责", "职责描述", "工作内容", "职位描述", "岗位描述",
)
OUTPUT_TERMS = (
    "模型", "算法", "平台", "系统", "工具", "服务", "接口", "方案", "报告",
    "结果", "产品", "模块", "软件", "代码", "引擎", "框架", "数据集", "预测",
    "推荐", "识别", "交付", "产出", "候选", "化合物", "分子", "流程",
)


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def normalized_text(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def normalized_key(value: Any) -> str:
    return re.sub(r"[^0-9a-z\u4e00-\u9fff+#.]", "", normalized_text(value).casefold())


def duplicate_unit_key(record: Mapping[str, Any], index: int) -> str:
    year = int(record.get("year") or 0)
    for field_name in ("duplicate_cluster_id", "content_hash"):
        value = str(record.get(field_name) or "").strip()
        if value:
            return f"{year}:{field_name}:{value}"
    return f"{year}:jd_id:{record.get('jd_id') or f'row_{index}'}"


def collapse_duplicate_units(records: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """Reproduce Phase 4 global duplicate-aware representative selection."""
    grouped: dict[str, list[tuple[int, Mapping[str, Any]]]] = defaultdict(list)
    for index, record in enumerate(records):
        grouped[duplicate_unit_key(record, index)].append((index, record))
    units: list[dict[str, Any]] = []
    for unit_id, members in sorted(grouped.items()):
        members.sort(key=lambda item: (
            str(item[1].get("source_version_id") or ""),
            str(item[1].get("jd_id") or ""),
            item[0],
        ))
        representative = copy.deepcopy(dict(members[0][1]))
        representative["discovery_unit_id"] = unit_id
        representative["duplicate_member_count"] = len(members)
        representative["duplicate_member_jd_ids"] = sorted({
            str(item[1].get("jd_id")) for item in members if item[1].get("jd_id")
        })
        representative["duplicate_member_companies"] = sorted({
            str(item[1].get("company") or "").strip()
            for item in members if str(item[1].get("company") or "").strip()
        })
        units.append(representative)
    return units


def recover_historical_role_units(
    discovery_input: Path,
    *,
    target_year: int,
    standard_job_id: str,
    standard_job_name: str,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Read only pre-target records and return globally deduplicated role units."""
    historical: list[dict[str, Any]] = []
    role_raw: list[dict[str, Any]] = []
    with discovery_input.open("r", encoding="utf-8") as handle:
        for index, line in enumerate(handle):
            if not line.strip():
                continue
            row = json.loads(line)
            year = int(row.get("year") or 0)
            if year >= target_year:
                continue
            historical.append(row)
            if (
                str(row.get("standard_job_id")) == standard_job_id
                and str(row.get("standard_job_name")) == standard_job_name
                and not bool(row.get("job_is_pending"))
            ):
                role_raw.append(row)
    all_units = collapse_duplicate_units(historical)
    role_units = [
        row for row in all_units
        if str(row.get("standard_job_id")) == standard_job_id
        and str(row.get("standard_job_name")) == standard_job_name
        and not bool(row.get("job_is_pending"))
    ]
    role_cluster_keys = {duplicate_unit_key(row, index) for index, row in enumerate(role_raw)}
    statistics = {
        "target_year": target_year,
        "years_used": sorted({int(row.get("year") or 0) for row in historical}),
        "standard_job_id": standard_job_id,
        "standard_job_name": standard_job_name,
        "raw_jd_count": len(role_raw),
        "role_labeled_duplicate_unit_count": len(role_cluster_keys),
        "independent_jd_count": len(role_units),
        "company_count": len({str(row.get("company") or "") for row in role_units if row.get("company")}),
        "duplicate_cluster_count": len({str(row.get("discovery_unit_id")) for row in role_units}),
        "duplicate_rows_removed_from_role_raw": len(role_raw) - len(role_units),
        "source_count": len({str(row.get("source_name") or "") for row in role_raw if row.get("source_name")}),
        "source_distribution": dict(sorted(Counter(
            str(row.get("source_name") or "UNKNOWN") for row in role_raw
        ).items())),
        "global_historical_raw_count": len(historical),
        "global_historical_independent_count": len(all_units),
        "duplicate_policy": "global pre-target duplicate collapse, then exact standard_job_id + standard_job_name filter",
    }
    return role_units, statistics


def recover_contemporary_role_units(
    discovery_input: Path,
    *,
    year: int,
    standard_job_id: str,
    standard_job_name: str,
    excluded_jd_ids: set[str],
    excluded_duplicate_cluster_ids: set[str],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Recover an exact-year non-candidate role control with global dedupe."""
    year_rows: list[dict[str, Any]] = []
    raw_role: list[dict[str, Any]] = []
    with discovery_input.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            if int(row.get("year") or 0) != year:
                continue
            year_rows.append(row)
            if (
                str(row.get("standard_job_id")) == standard_job_id
                and str(row.get("standard_job_name")) == standard_job_name
                and not bool(row.get("job_is_pending"))
            ):
                raw_role.append(row)
    global_units = collapse_duplicate_units(year_rows)
    exact_role_units = [
        row for row in global_units
        if str(row.get("standard_job_id")) == standard_job_id
        and str(row.get("standard_job_name")) == standard_job_name
        and not bool(row.get("job_is_pending"))
    ]
    retained = [
        row for row in exact_role_units
        if str(row.get("jd_id") or "") not in excluded_jd_ids
        and str(row.get("duplicate_cluster_id") or "") not in excluded_duplicate_cluster_ids
    ]
    return retained, {
        "year": year,
        "standard_job_id": standard_job_id,
        "standard_job_name": standard_job_name,
        "raw_role_jd_count": len(raw_role),
        "global_duplicate_aware_role_unit_count": len(exact_role_units),
        "excluded_candidate_jd_count": len({str(row.get("jd_id")) for row in exact_role_units} & excluded_jd_ids),
        "excluded_candidate_duplicate_cluster_count": len({str(row.get("duplicate_cluster_id")) for row in exact_role_units} & excluded_duplicate_cluster_ids),
        "retained_control_unit_count": len(retained),
        "retained_company_count": len({str(row.get("company") or "") for row in retained if row.get("company")}),
        "candidate_similarity_used_for_sampling": False,
    }


def hydrate_raw_jd_text(structured_input: Path, units: Sequence[Mapping[str, Any]]) -> list[dict[str, Any]]:
    wanted = {str(row.get("jd_id")) for row in units}
    found: dict[str, dict[str, Any]] = {}
    with structured_input.open("r", encoding="utf-8") as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            jd_id = str(row.get("jd_id") or "")
            if jd_id in wanted:
                found[jd_id] = row
                if len(found) == len(wanted):
                    break
    missing = sorted(wanted - set(found))
    if missing:
        raise RuntimeError(f"MISSING_RAW_JD_TEXT:{len(missing)}")
    hydrated = []
    for unit in units:
        source = found[str(unit.get("jd_id"))]
        merged = copy.deepcopy(dict(unit))
        for key in ("jd_text", "raw_job_title", "company", "company_name", "normalized_skills", "unique_skill_ids", "content_hash"):
            if source.get(key) is not None:
                merged[key] = copy.deepcopy(source[key])
        hydrated.append(merged)
    return hydrated


def _section_for_offset(text: str, offset: int) -> str:
    prefix = text[:offset]
    markers: list[tuple[int, str]] = []
    for marker in RESPONSIBILITY_MARKERS:
        pos = prefix.rfind(marker)
        if pos >= 0:
            markers.append((pos, "RESPONSIBILITY"))
    for marker in REQUIREMENT_MARKERS:
        pos = prefix.rfind(marker)
        if pos >= 0:
            markers.append((pos, "REQUIREMENT"))
    return max(markers, default=(-1, "UNKNOWN"))[1]


def recall_action_spans(jd: Mapping[str, Any], *, max_spans: int = 14) -> list[dict[str, Any]]:
    """Recall raw action spans without converting requirement skills to duties."""
    text = str(jd.get("jd_text") or "")
    jd_id = str(jd.get("jd_id") or "")
    spans: list[dict[str, Any]] = []
    seen: set[str] = set()
    sentence_re = re.compile(r"[^\n。；;！？!?]+(?:[。；;！？!?]|$)")
    for match in sentence_re.finditer(text):
        raw = match.group(0).strip()
        if not raw:
            continue
        section = _section_for_offset(text, match.start())
        has_action = any(term in raw for term in ACTION_TERMS)
        has_strong_action = any(term in raw for term in STRONG_ACTION_TERMS)
        requirement_only = (
            section == "REQUIREMENT"
            or any(marker in raw for marker in REQUIREMENT_MARKERS)
            or (any(term in raw for term in REQUIREMENT_ONLY_TERMS) and not has_strong_action)
        )
        if not has_action or requirement_only:
            continue
        clean = re.sub(r"^(?:岗位职责|工作职责|职责描述|工作内容|职位描述)\s*[:：]?", "", raw).strip()
        key = normalized_key(clean)
        if len(key) < 4 or key in seen:
            continue
        seen.add(key)
        span_id = f"P55_{sha256_text(jd_id)[:10].upper()}_{len(spans)+1:02d}"
        spans.append({
            "evidence_id": span_id,
            "jd_id": jd_id,
            "raw_span": clean,
            "start": match.start(),
            "end": match.end(),
            "section": section,
            "content_hash": sha256_text(clean),
        })
        if len(spans) >= max_spans:
            break
    return spans


def attach_recalled_spans(units: Sequence[Mapping[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    total = 0
    for unit in units:
        row = copy.deepcopy(dict(unit))
        row["recalled_spans"] = recall_action_spans(row)
        total += len(row["recalled_spans"])
        if row["recalled_spans"]:
            rows.append(row)
    return rows, {
        "eligible_jd_count": len(rows),
        "jd_without_action_span_count": len(units) - len(rows),
        "responsibility_output_candidate_span_count": total,
    }


class LocalBGEEmbedder:
    def __init__(self, cache_root: Path, model_name: str = EMBEDDING_MODEL) -> None:
        from fastembed import TextEmbedding

        self.model_name = model_name
        self.cache_root = cache_root
        self.cache_root.mkdir(parents=True, exist_ok=True)
        workspace_root = Path(__file__).resolve().parents[2]
        self.model = TextEmbedding(
            model_name=model_name,
            cache_dir=str(workspace_root / ".cache" / "fastembed"),
            lazy_load=True,
        )

    def encode(self, texts: Sequence[str], namespace: str) -> tuple[np.ndarray, bool, str]:
        fingerprint = sha256_text(canonical_json({"model": self.model_name, "texts": list(texts)}))
        path = self.cache_root / f"{namespace}_{fingerprint}.npy"
        if path.exists():
            return np.load(path), True, fingerprint
        matrix = np.asarray(list(self.model.embed(list(texts))), dtype=np.float32)
        lengths = np.linalg.norm(matrix, axis=1, keepdims=True)
        lengths[lengths == 0] = 1.0
        matrix = matrix / lengths
        np.save(path, matrix)
        return matrix, False, fingerprint


def _skill_names(row: Mapping[str, Any]) -> list[str]:
    return sorted({
        str(item.get("standard_name") or item.get("skill_name") or "")
        for item in row.get("normalized_skills") or []
        if str(item.get("standard_name") or item.get("skill_name") or "")
    })


def sampling_document(row: Mapping[str, Any]) -> str:
    spans = "\n".join(str(item.get("raw_span") or "") for item in row.get("recalled_spans") or [])
    return "\n".join([
        f"岗位标题：{row.get('raw_job_title') or ''}",
        f"职责文本：{spans}",
        f"技能组合：{'、'.join(_skill_names(row))}",
    ])


def _jaccard_distance(left: set[str], right: set[str]) -> float:
    union = left | right
    return 0.0 if not union else 1.0 - len(left & right) / len(union)


def diversity_sample(
    rows: Sequence[Mapping[str, Any]],
    embeddings: np.ndarray,
    *,
    sample_size: int = 40,
) -> list[dict[str, Any]]:
    """Candidate-agnostic deterministic composite k-center sampling."""
    if len(rows) != int(embeddings.shape[0]):
        raise ValueError("ROW_EMBEDDING_COUNT_MISMATCH")
    if len(rows) < sample_size:
        raise ValueError("INSUFFICIENT_ELIGIBLE_JDS")
    order = sorted(range(len(rows)), key=lambda index: str(rows[index].get("jd_id")))
    centroid = embeddings.mean(axis=0)
    centroid /= max(float(np.linalg.norm(centroid)), 1e-12)
    first = min(order, key=lambda index: (-float(embeddings[index] @ centroid), str(rows[index].get("jd_id"))))
    selected = [first]
    selected_companies = {str(rows[first].get("company") or "")}
    selected_titles = {normalized_key(rows[first].get("raw_job_title"))}
    selected_skills = [set(_skill_names(rows[first]))]
    reasons: dict[int, dict[str, Any]] = {
        first: {"step": 1, "reason": "global embedding medoid; deterministic neutral starting point", "composite_score": None}
    }
    while len(selected) < sample_size:
        best_index = -1
        best_tuple: tuple[float, str] | None = None
        best_detail: dict[str, Any] = {}
        for index in order:
            if index in selected:
                continue
            max_similarity = max(float(embeddings[index] @ embeddings[chosen]) for chosen in selected)
            semantic_novelty = 1.0 - max_similarity
            company = str(rows[index].get("company") or "")
            title = normalized_key(rows[index].get("raw_job_title"))
            skills = set(_skill_names(rows[index]))
            skill_novelty = min((_jaccard_distance(skills, value) for value in selected_skills), default=1.0)
            company_bonus = 1.0 if company and company not in selected_companies else 0.0
            title_bonus = 1.0 if title and title not in selected_titles else 0.0
            score = 0.70 * semantic_novelty + 0.12 * company_bonus + 0.08 * title_bonus + 0.10 * skill_novelty
            candidate_tuple = (round(score, 12), str(rows[index].get("jd_id")))
            if best_tuple is None or candidate_tuple[0] > best_tuple[0] or (
                candidate_tuple[0] == best_tuple[0] and candidate_tuple[1] < best_tuple[1]
            ):
                best_tuple = candidate_tuple
                best_index = index
                best_detail = {
                    "semantic_novelty": round(semantic_novelty, 6),
                    "new_company": bool(company_bonus),
                    "new_raw_title": bool(title_bonus),
                    "skill_combination_novelty": round(skill_novelty, 6),
                    "composite_score": round(score, 6),
                }
        selected.append(best_index)
        row = rows[best_index]
        selected_companies.add(str(row.get("company") or ""))
        selected_titles.add(normalized_key(row.get("raw_job_title")))
        selected_skills.append(set(_skill_names(row)))
        reasons[best_index] = {
            "step": len(selected),
            "reason": "max composite distance from already selected representatives",
            **best_detail,
        }
    result: list[dict[str, Any]] = []
    selected_matrix = embeddings[selected]
    assignments = np.argmax(embeddings @ selected_matrix.T, axis=1)
    cluster_sizes = Counter(int(value) for value in assignments)
    for position, index in enumerate(selected):
        row = copy.deepcopy(dict(rows[index]))
        row["sampling_reason"] = {
            **reasons[index],
            "represented_semantic_cluster_size": int(cluster_sizes[position]),
            "duplicate_unit_unique": True,
            "candidate_similarity_used": False,
        }
        result.append(row)
    return result


def shared_system_prompt() -> str:
    return """你是岗位语义证据抽取器。只依据输入的原始职责候选片段抽取，不得使用常识补全。
候选岗位与既有岗位必须使用完全相同的规则。技能要求不得转成职责；没有原文支持的交付物、业务目标或业务产出必须为空。
每个非空字段必须引用输入 evidence_id。只输出一个 JSON 对象，键为 responsibility_closures 和 business_outputs。
同一工作链应合并表达；每个 JD 最多输出 4 个 responsibility_closures 和 4 个 business_outputs，优先保留证据最完整者。
responsibility_closures 每项严格包含：closure_id；object{text,evidence_ids}；core_actions[{action,evidence_ids}]；responsibility_goal{text,evidence_ids}；ownership_or_decision{text,evidence_ids}；deliverable{text,evidence_ids}；business_goal{text,evidence_ids}；confidence；missing_fields。
business_outputs 每项严格包含：output_id；technical_artifact；domain_deliverable；downstream_user；business_or_research_result；evidence_ids；confidence；missing_fields。
UNKNOWN 用空字符串表达并写入 missing_fields。不得从“负责虚拟筛选”推断“交付候选药物”。"""


def semantic_task(row: Mapping[str, Any], *, subject_type: str, model: str) -> dict[str, Any]:
    spans = [{
        "evidence_id": item["evidence_id"],
        "raw_span": item["raw_span"],
    } for item in row.get("recalled_spans") or []]
    span_hash = sha256_text(canonical_json(spans))
    return {
        "task_id": f"P55_{subject_type}_{row.get('jd_id')}",
        "subject_type": subject_type,
        "schema_version": SCHEMA_VERSION,
        "prompt_version": PROMPT_VERSION,
        "model": model,
        "jd_id": row.get("jd_id"),
        "raw_job_title": row.get("raw_job_title"),
        "jd_content_hash": row.get("content_hash") or sha256_text(str(row.get("jd_text") or "")),
        "evidence_span_hash": span_hash,
        "evidence_spans": spans,
    }


def semantic_cache_key(task: Mapping[str, Any]) -> str:
    required = {
        "model": task.get("model"),
        "prompt_version": task.get("prompt_version"),
        "schema_version": task.get("schema_version"),
        "jd_content_hash": task.get("jd_content_hash"),
        "evidence_span_hash": task.get("evidence_span_hash"),
    }
    if not all(required.values()):
        raise ValueError("INCOMPLETE_SEMANTIC_CACHE_KEY")
    return sha256_text(canonical_json(required))


class ImmutableJsonlCache:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.rows: dict[str, dict[str, Any]] = {}
        if path.exists():
            with path.open("r", encoding="utf-8") as handle:
                for line in handle:
                    if not line.strip():
                        continue
                    row = json.loads(line)
                    key = str(row.get("cache_key") or "")
                    if key:
                        self.rows[key] = row

    def get(self, key: str) -> dict[str, Any] | None:
        row = self.rows.get(key)
        return copy.deepcopy(row) if row else None

    def append(self, row: Mapping[str, Any]) -> None:
        value = copy.deepcopy(dict(row))
        key = str(value.get("cache_key") or "")
        if not key:
            raise ValueError("CACHE_KEY_REQUIRED")
        existing = self.rows.get(key)
        if existing is not None:
            if canonical_json(existing) != canonical_json(value):
                raise RuntimeError("IMMUTABLE_CACHE_CONFLICT")
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(canonical_json(value) + "\n")
        self.rows[key] = value


def _evidence_ids(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return list(dict.fromkeys(str(item) for item in value if str(item)))


def _field(value: Any, valid_ids: set[str]) -> dict[str, Any]:
    if not isinstance(value, Mapping):
        return {"text": "", "evidence_ids": []}
    text = normalized_text(value.get("text"))
    if text.upper() == "UNKNOWN":
        text = ""
    evidence = [item for item in _evidence_ids(value.get("evidence_ids")) if item in valid_ids]
    if text and not evidence:
        return {"text": "", "evidence_ids": []}
    return {"text": text, "evidence_ids": evidence}


def _span_texts(ids: Sequence[str], spans: Mapping[str, str]) -> str:
    return "\n".join(spans[item] for item in ids if item in spans)


def _explicit_output_supported(output: Mapping[str, Any], spans: Mapping[str, str]) -> bool:
    evidence = _evidence_ids(output.get("evidence_ids"))
    raw = _span_texts(evidence, spans)
    if not raw or not any(term in raw for term in OUTPUT_TERMS):
        return False
    domain = normalized_text(output.get("domain_deliverable"))
    if any(term in domain for term in ("候选药物", "候选分子", "先导化合物")):
        return any(term in raw for term in ("候选药物", "候选分子", "先导化合物", "活性化合物确认"))
    return True


def validate_semantic_result(task: Mapping[str, Any], result: Mapping[str, Any]) -> dict[str, Any]:
    span_map = {str(item["evidence_id"]): str(item["raw_span"]) for item in task.get("evidence_spans") or []}
    valid_ids = set(span_map)
    closures: list[dict[str, Any]] = []
    dropped = 0
    for index, raw in enumerate(result.get("responsibility_closures") or []):
        if not isinstance(raw, Mapping):
            dropped += 1
            continue
        closure = {
            "closure_id": str(raw.get("closure_id") or f"CLS_{sha256_text(str(task.get('jd_id')) + str(index))[:12].upper()}"),
            "object": _field(raw.get("object"), valid_ids),
            "core_actions": [],
            "responsibility_goal": _field(raw.get("responsibility_goal"), valid_ids),
            "ownership_or_decision": _field(raw.get("ownership_or_decision"), valid_ids),
            "deliverable": _field(raw.get("deliverable"), valid_ids),
            "business_goal": _field(raw.get("business_goal"), valid_ids),
            "confidence": str(raw.get("confidence") or "UNKNOWN"),
            "missing_fields": [],
            "jd_id": task.get("jd_id"),
        }
        for action in raw.get("core_actions") or []:
            if not isinstance(action, Mapping):
                continue
            text = normalized_text(action.get("action"))
            evidence = [item for item in _evidence_ids(action.get("evidence_ids")) if item in valid_ids]
            if text and text.upper() != "UNKNOWN" and evidence:
                closure["core_actions"].append({"action": text, "evidence_ids": evidence})
        for name in ("object", "responsibility_goal", "ownership_or_decision", "deliverable", "business_goal"):
            if not closure[name]["text"]:
                closure["missing_fields"].append(name)
        if not closure["core_actions"]:
            closure["missing_fields"].append("core_actions")
        evidence = []
        for name in ("object", "responsibility_goal", "ownership_or_decision", "deliverable", "business_goal"):
            evidence.extend(closure[name]["evidence_ids"])
        for action in closure["core_actions"]:
            evidence.extend(action["evidence_ids"])
        closure["evidence_ids"] = list(dict.fromkeys(evidence))
        if not closure["evidence_ids"] or not (closure["object"]["text"] or closure["core_actions"]):
            dropped += 1
            continue
        closures.append(closure)
    outputs: list[dict[str, Any]] = []
    for index, raw in enumerate(result.get("business_outputs") or []):
        if not isinstance(raw, Mapping):
            dropped += 1
            continue
        field_evidence: list[str] = []
        output_text: dict[str, str] = {}
        for name in ("technical_artifact", "domain_deliverable", "downstream_user", "business_or_research_result"):
            value = raw.get(name)
            if isinstance(value, Mapping):
                output_text[name] = normalized_text(value.get("text"))
                field_evidence.extend(_evidence_ids(value.get("evidence_ids")))
            else:
                output_text[name] = normalized_text(value)
        output = {
            "output_id": str(raw.get("output_id") or f"OUT_{sha256_text(str(task.get('jd_id')) + str(index))[:12].upper()}"),
            **output_text,
            "evidence_ids": [item for item in list(dict.fromkeys([*_evidence_ids(raw.get("evidence_ids")), *field_evidence])) if item in valid_ids],
            "confidence": str(raw.get("confidence") or "UNKNOWN"),
            "missing_fields": [],
            "jd_id": task.get("jd_id"),
        }
        for name in ("technical_artifact", "domain_deliverable", "downstream_user", "business_or_research_result"):
            if output[name].upper() == "UNKNOWN":
                output[name] = ""
            if not output[name]:
                output["missing_fields"].append(name)
        if not output["evidence_ids"] or not any(output[name] for name in (
            "technical_artifact", "domain_deliverable", "business_or_research_result"
        )) or not _explicit_output_supported(output, span_map):
            dropped += 1
            continue
        outputs.append(output)
    return {
        "schema_version": SCHEMA_VERSION,
        "jd_id": task.get("jd_id"),
        "responsibility_closures": closures,
        "business_outputs": outputs,
        "validation": {
            "valid_evidence_ids": sorted(valid_ids),
            "dropped_or_unsupported_item_count": dropped,
            "all_claims_evidence_bound": all(item.get("evidence_ids") for item in [*closures, *outputs]),
        },
    }


DOMAIN_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("drug_biology", ("药物", "制药", "新药", "分子", "化合物", "蛋白", "生物", "靶点", "基因", "组学", "医疗", "疾病", "诊疗", "化学", "admet", "cadd", "aidd", "医药")),
    ("recommendation", ("推荐", "排序", "召回", "ctr")),
    ("vision", ("图像", "视觉", "目标检测", "识别", "视频")),
    ("nlp", ("自然语言", "文本", "语音", "对话", "大语言模型", "大模型")),
    ("finance_risk", ("金融", "风控", "信贷", "量化", "反欺诈")),
    ("search", ("搜索", "检索")),
    ("robotics_control", ("机器人", "控制", "自动驾驶", "轨迹")),
    ("industrial", ("工业", "制造", "设备", "工艺", "产线")),
    ("data", ("数据", "特征", "指标")),
)
ACTION_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("develop_build", ("开发", "研发", "构建", "搭建", "实现", "工程化", "编写")),
    ("train_optimize", ("训练", "优化", "调优", "迭代", "提升", "改进")),
    ("design_plan", ("设计", "规划", "制定", "方案")),
    ("analyze_predict", ("分析", "预测", "评估", "筛选", "模拟", "挖掘")),
    ("support_delivery", ("支持", "协作", "服务", "落地", "部署", "交付")),
    ("research_track", ("研究", "探索", "跟踪", "调研", "预研", "验证", "测试")),
    ("manage_own", ("主导", "负责", "带领", "管理", "统筹")),
    ("operate_maintain", ("运维", "维护", "监控", "稳定性")),
)
DELIVERABLE_RULES: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("algorithm_model", ("模型", "算法")),
    ("platform_system_tool", ("平台", "系统", "工具", "服务", "接口", "软件")),
    ("prediction_recommendation", ("预测", "推荐", "识别", "结果")),
    ("solution_report", ("方案", "报告")),
    ("domain_artifact", ("候选分子", "先导化合物", "化合物", "分子", "药物")),
)


def _categories(text: str, rules: Sequence[tuple[str, Sequence[str]]], default: str) -> list[str]:
    lower = text.casefold()
    values = [name for name, terms in rules if any(term.casefold() in lower for term in terms)]
    return values or [default]


def closure_signature(item: Mapping[str, Any]) -> dict[str, Any]:
    object_text = str((item.get("object") or {}).get("text") or "")
    action_text = " ".join(str(value.get("action") or "") for value in item.get("core_actions") or [])
    deliverable = str((item.get("deliverable") or {}).get("text") or "")
    all_text = " ".join([object_text, action_text, deliverable, str((item.get("business_goal") or {}).get("text") or "")])
    return {
        "domains": _categories(all_text, DOMAIN_RULES, "general"),
        "actions": _categories(action_text or all_text, ACTION_RULES, "other_action"),
        "deliverables": _categories(deliverable or all_text, DELIVERABLE_RULES, "unknown_deliverable"),
    }


def output_signature(item: Mapping[str, Any]) -> dict[str, Any]:
    text = " ".join(str(item.get(name) or "") for name in (
        "technical_artifact", "domain_deliverable", "business_or_research_result"
    ))
    return {
        "domains": _categories(text, DOMAIN_RULES, "general"),
        "deliverables": _categories(text, DELIVERABLE_RULES, "unknown_deliverable"),
    }


def semantic_text(item: Mapping[str, Any], kind: str) -> str:
    if kind == "closure":
        return "；".join(filter(None, [
            str((item.get("object") or {}).get("text") or ""),
            "、".join(str(value.get("action") or "") for value in item.get("core_actions") or []),
            str((item.get("responsibility_goal") or {}).get("text") or ""),
            str((item.get("deliverable") or {}).get("text") or ""),
            str((item.get("business_goal") or {}).get("text") or ""),
        ]))
    return "；".join(str(item.get(name) or "") for name in (
        "technical_artifact", "domain_deliverable", "downstream_user", "business_or_research_result"
    ) if item.get(name))


def _compatible_signature(left: Mapping[str, Any], right: Mapping[str, Any], kind: str) -> bool:
    left_domains, right_domains = set(left["domains"]), set(right["domains"])
    domain_ok = bool(left_domains & right_domains) or "general" in left_domains or "general" in right_domains
    if kind == "closure":
        return domain_ok and bool(set(left["actions"]) & set(right["actions"]))
    return domain_ok and bool(set(left["deliverables"]) & set(right["deliverables"]))


def _role_covers_candidate_signature(candidate: Mapping[str, Any], role: Mapping[str, Any], kind: str) -> bool:
    """Directional, explainable coverage after embedding-based match recall."""
    candidate_domains = set(candidate.get("domains") or [])
    role_domains = set(role.get("domains") or [])
    candidate_specific = candidate_domains - {"general"}
    if candidate_specific and not (candidate_specific & role_domains):
        return False
    if not candidate_specific and "general" not in role_domains:
        return False
    candidate_deliverables = set(candidate.get("deliverables") or []) - {"unknown_deliverable"}
    role_deliverables = set(role.get("deliverables") or []) - {"unknown_deliverable"}
    deliverable_overlap = bool(candidate_deliverables & role_deliverables)
    if "domain_artifact" in candidate_deliverables and "domain_artifact" not in role_deliverables:
        return False
    if kind == "output":
        return deliverable_overlap
    action_overlap = set(candidate.get("actions") or []) & set(role.get("actions") or [])
    if not action_overlap:
        return False
    if action_overlap == {"other_action"} and not deliverable_overlap:
        return False
    return True


def aggregate_profile(
    *,
    subject: Mapping[str, Any],
    selected_jds: Sequence[Mapping[str, Any]],
    extractions: Sequence[Mapping[str, Any]],
    embedder: LocalBGEEmbedder,
    semantic_cluster_threshold: float,
) -> dict[str, Any]:
    meta = {str(row.get("jd_id")): row for row in selected_jds}
    closures = [copy.deepcopy(item) for row in extractions for item in row.get("responsibility_closures") or []]
    outputs = [copy.deepcopy(item) for row in extractions for item in row.get("business_outputs") or []]

    def aggregate(items: list[dict[str, Any]], kind: str) -> list[dict[str, Any]]:
        if not items:
            return []
        texts = [semantic_text(item, kind) for item in items]
        matrix, _, _ = embedder.encode(texts, f"aggregate_{subject.get('subject_id')}_{kind}")
        signatures = [closure_signature(item) if kind == "closure" else output_signature(item) for item in items]
        parents = list(range(len(items)))

        def find(index: int) -> int:
            while parents[index] != index:
                parents[index] = parents[parents[index]]
                index = parents[index]
            return index

        def union(left: int, right: int) -> None:
            left_root, right_root = find(left), find(right)
            if left_root != right_root:
                parents[right_root] = left_root

        for left in range(len(items)):
            for right in range(left + 1, len(items)):
                if float(matrix[left] @ matrix[right]) >= semantic_cluster_threshold and _compatible_signature(signatures[left], signatures[right], kind):
                    union(left, right)
        groups: dict[int, list[int]] = defaultdict(list)
        for index in range(len(items)):
            groups[find(index)].append(index)
        patterns = []
        for indexes in groups.values():
            sub = matrix[indexes]
            medoid_offset = int(np.argmax(sub @ sub.mean(axis=0)))
            medoid = indexes[medoid_offset]
            group_items = [items[index] for index in indexes]
            jd_ids = sorted({str(item.get("jd_id")) for item in group_items})
            companies = sorted({str(meta[jd_id].get("company") or "") for jd_id in jd_ids if jd_id in meta and meta[jd_id].get("company")})
            evidence_ids = list(dict.fromkeys(value for item in group_items for value in item.get("evidence_ids") or []))
            pattern = {
                "pattern_id": f"P55_{kind.upper()}_{sha256_text('|'.join(sorted(evidence_ids)))[:12].upper()}",
                "summary": texts[medoid],
                "signature": signatures[medoid],
                "independent_jd_count": len(jd_ids),
                "company_count": len(companies),
                "jd_ids": jd_ids,
                "evidence_ids": evidence_ids,
                "member_count": len(group_items),
            }
            if kind == "closure":
                pattern.update({
                    "object_types": sorted({value for sig in (signatures[index] for index in indexes) for value in sig["domains"]}),
                    "core_actions": sorted({value for sig in (signatures[index] for index in indexes) for value in sig["actions"]}),
                    "responsibility_goal": str((items[medoid].get("responsibility_goal") or {}).get("text") or ""),
                    "deliverable": str((items[medoid].get("deliverable") or {}).get("text") or ""),
                    "business_goal": str((items[medoid].get("business_goal") or {}).get("text") or ""),
                })
            else:
                pattern.update({
                    "technical_artifact": str(items[medoid].get("technical_artifact") or ""),
                    "domain_deliverable": str(items[medoid].get("domain_deliverable") or ""),
                    "business_or_research_result": str(items[medoid].get("business_or_research_result") or ""),
                })
            patterns.append(pattern)
        return sorted(patterns, key=lambda row: (-row["independent_jd_count"], -row["company_count"], row["pattern_id"]))

    all_closure_fields = [
        field_name for item in closures for field_name in item.get("missing_fields") or []
    ]
    all_output_fields = [
        field_name for item in outputs for field_name in item.get("missing_fields") or []
    ]
    jd_with_closure = {str(item.get("jd_id")) for item in closures}
    jd_with_output = {str(item.get("jd_id")) for item in outputs}
    profile = {
        "schema_version": SCHEMA_VERSION,
        **dict(subject),
        "sampling": {
            "selected_jd_count": len(selected_jds),
            "selected_company_count": len({str(row.get("company") or "") for row in selected_jds if row.get("company")}),
            "selected_duplicate_cluster_count": len({str(row.get("discovery_unit_id") or row.get("duplicate_cluster_id") or row.get("jd_id")) for row in selected_jds}),
        },
        "responsibility_closures": aggregate(closures, "closure"),
        "business_outputs": aggregate(outputs, "output"),
        "evidence_quality": {
            "responsibility_coverage_rate": round(len(jd_with_closure) / len(selected_jds), 6) if selected_jds else 0.0,
            "output_coverage_rate": round(len(jd_with_output) / len(selected_jds), 6) if selected_jds else 0.0,
            "responsibility_missing_field_statistics": dict(sorted(Counter(all_closure_fields).items())),
            "output_missing_field_statistics": dict(sorted(Counter(all_output_fields).items())),
            "source_flags": [],
            "all_claims_evidence_bound": all(item.get("evidence_ids") for item in [*closures, *outputs]),
        },
        "jd_level_extractions": list(extractions),
    }
    return profile


def compare_profiles(
    candidate: Mapping[str, Any],
    role: Mapping[str, Any],
    embedder: LocalBGEEmbedder,
) -> dict[str, Any]:
    """Use embeddings for match recall; structural fields make the final match."""
    def compare_kind(kind: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], float]:
        candidate_items = list(candidate.get("responsibility_closures" if kind == "closure" else "business_outputs") or [])
        role_items = list(role.get("responsibility_closures" if kind == "closure" else "business_outputs") or [])
        if not candidate_items:
            return [], [], role_items, 0.0
        if not role_items:
            return [], candidate_items, [], 0.0
        candidate_texts = [str(item.get("summary") or "") for item in candidate_items]
        role_texts = [str(item.get("summary") or "") for item in role_items]
        matrix, _, _ = embedder.encode(candidate_texts + role_texts, f"comparison_{kind}")
        candidate_matrix = matrix[:len(candidate_items)]
        role_matrix = matrix[len(candidate_items):]
        shared, candidate_only = [], []
        matched_role: set[int] = set()
        matched_weight = 0
        total_weight = sum(max(1, int(item.get("member_count") or 1)) for item in candidate_items)
        for index, item in enumerate(candidate_items):
            scores = candidate_matrix[index] @ role_matrix.T
            recall_order = np.argsort(-scores)[: min(5, len(role_items))]
            candidate_signature = item.get("signature") or {}
            match_index = next((
                int(role_index) for role_index in recall_order
                if _role_covers_candidate_signature(candidate_signature, role_items[int(role_index)].get("signature") or {}, kind)
            ), None)
            if match_index is None:
                candidate_only.append(item)
                continue
            matched_role.add(match_index)
            matched_weight += max(1, int(item.get("member_count") or 1))
            role_item = role_items[match_index]
            shared.append({
                "candidate_pattern_id": item.get("pattern_id"),
                "existing_role_pattern_id": role_item.get("pattern_id"),
                "candidate_summary": item.get("summary"),
                "existing_role_summary": role_item.get("summary"),
                "structural_match": True,
                "embedding_similarity_for_recall_only": round(float(scores[match_index]), 6),
                "candidate_evidence_ids": item.get("evidence_ids") or [],
                "existing_role_evidence_ids": role_item.get("evidence_ids") or [],
            })
        role_only = [item for index, item in enumerate(role_items) if index not in matched_role]
        coverage = matched_weight / total_weight if total_weight else 0.0
        return shared, candidate_only, role_only, round(coverage, 6)

    shared_c, candidate_only_c, role_only_c, closure_coverage = compare_kind("closure")
    shared_o, candidate_only_o, role_only_o, output_coverage = compare_kind("output")
    candidate_only_closure_jds = {str(value) for item in candidate_only_c for value in item.get("jd_ids") or []}
    candidate_only_output_jds = {str(value) for item in candidate_only_o for value in item.get("jd_ids") or []}
    candidate_meta = {
        str(row.get("jd_id")): row
        for row in candidate.get("selected_jds") or []
    }
    return {
        "schema_version": SCHEMA_VERSION,
        "candidate": candidate.get("candidate_name") or candidate.get("subject_name"),
        "existing_role": role.get("standard_job_name") or role.get("subject_name"),
        "shared_responsibility_closures": shared_c,
        "candidate_only_responsibility_closures": candidate_only_c,
        "existing_role_only_responsibility_closures": role_only_c,
        "shared_business_outputs": shared_o,
        "candidate_only_business_outputs": candidate_only_o,
        "existing_role_only_business_outputs": role_only_o,
        "candidate_only_closure_independent_jd_count": len(candidate_only_closure_jds),
        "candidate_only_closure_company_count": len({
            str(candidate_meta[jd_id].get("company") or "") for jd_id in candidate_only_closure_jds
            if jd_id in candidate_meta and candidate_meta[jd_id].get("company")
        }),
        "candidate_only_output_independent_jd_count": len(candidate_only_output_jds),
        "candidate_only_output_company_count": len({
            str(candidate_meta[jd_id].get("company") or "") for jd_id in candidate_only_output_jds
            if jd_id in candidate_meta and candidate_meta[jd_id].get("company")
        }),
        "coverage": {
            "skill_coverage": None,
            "responsibility_closure_coverage": closure_coverage,
            "business_output_coverage": output_coverage,
        },
        "method": {
            "embedding_role": "top-5 semantic match recall only",
            "final_match": "explainable structural domain/action/deliverable compatibility",
            "embedding_direct_governance_decision": False,
        },
    }


def shadow_dimensions(comparison: Mapping[str, Any], cross_company: str, thresholds: Mapping[str, Any]) -> dict[str, Any]:
    responsibility = float((comparison.get("coverage") or {}).get("responsibility_closure_coverage") or 0.0)
    output = float((comparison.get("coverage") or {}).get("business_output_coverage") or 0.0)
    closure_companies = int(comparison.get("candidate_only_closure_company_count") or 0)
    output_companies = int(comparison.get("candidate_only_output_company_count") or 0)
    high = float(thresholds["coverage_high"])
    medium = float(thresholds["coverage_medium"])
    existing = "HIGH" if responsibility >= high and output >= medium else "MEDIUM" if responsibility >= medium or output >= medium else "LOW"
    duty = "LOW" if responsibility >= high else "HIGH" if responsibility < medium and closure_companies >= int(thresholds["independent_company_high"]) else "MEDIUM" if closure_companies >= int(thresholds["independent_company_medium"]) else "UNKNOWN"
    output_difference = "LOW" if output >= high else "HIGH" if output < medium and output_companies >= int(thresholds["independent_company_high"]) else "MEDIUM" if output_companies >= int(thresholds["independent_company_medium"]) else "UNKNOWN"
    return {
        "status": "DIAGNOSTIC_SHADOW_ONLY",
        "old_frozen_result": {
            "decision": "DEFER",
            "existing_role_coverage": "MEDIUM",
            "duty_closure_difference": "UNKNOWN",
            "output_difference": "UNKNOWN",
            "cross_company_boundary_repeat": "HIGH",
        },
        "new_shadow_dimensions": {
            "existing_role_coverage": existing,
            "duty_closure_difference": duty,
            "output_difference": output_difference,
            "cross_company_boundary_repeat": cross_company,
        },
        "basis": {
            "responsibility_closure_coverage": responsibility,
            "business_output_coverage": output,
            "candidate_only_closure_company_count": closure_companies,
            "candidate_only_output_company_count": output_companies,
            "historical_support_used_as_reliability_not_coverage": True,
        },
        "phase6_result_overwritten": False,
    }


@dataclass
class CostAudit:
    model: str
    planned_jd_count: int = 0
    planned_task_count: int = 0
    estimated_input_tokens: int = 0
    estimated_output_tokens: int = 0
    estimated_cost_cny: float = 0.0
    api_call_count: int = 0
    cache_hit_count: int = 0
    retry_count: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    actual_cost_cny: float = 0.0
    current_run_cost_cny: float = 0.0
    failed_api_call_count: int = 0
    cumulative_successful_api_call_count: int = 0
    traces: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return copy.deepcopy(self.__dict__)
