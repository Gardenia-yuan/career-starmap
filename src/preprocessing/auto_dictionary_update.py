#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用既有开发/测试集和 DeepSeek Pro 生成可追溯的 V4 增量字典。

默认输入只包含 ``data/evaluation/development`` 中明确登记的150条与50条
开发集。文件按“公司+岗位+JD原文”去重；原tzb2026try中的5条重复记录只
保留在来源归档，不作为默认输入。任何文件名中含
``300``、``blind``、``holdout``、``盲测`` 或 ``NEWTEST`` 的数据都会被拒绝，避免未来
盲测集意外进入字典更新。

流程：
1. 用当前 V4 规则抽取器生成统一 JSONL；
2. Pro 对每条更新 JD 做受证据约束的联合审核，产生四类字典候选；
3. 跨 JD/企业聚合候选；
4. Pro 对聚合候选做 add/merge/reject/observe 裁决；
5. 仅自动发布满足高置信、跨企业、双证据和语义安全门槛的候选；
6. 输出独立 ``v4_pro_candidate`` 字典和完整 manifest，不覆盖 V4。

默认是 dry-run。只有显式传入 ``--execute`` 才会联网和发布字典。
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
from collections import Counter
from pathlib import Path
from typing import Any, Dict, Iterable, List, Sequence, Tuple

try:
    from ..common.data_isolation import assert_allowed_path
    from ..common.deepseek_client import DeepSeekConfig, DeepSeekJsonClient, run_cached_tasks
    from ..common.dictionary_paths import dictionary_dir
    from .deepseek_low_confidence_workflow import (
        SYSTEM_PROMPT as JD_REVIEW_PROMPT,
        build_tasks as build_jd_tasks,
        validate_result as validate_jd_result,
    )
    from .dictionary_update_workflow import (
        SYSTEM_PROMPT as DICTIONARY_REVIEW_PROMPT,
        apply_approved,
        build_llm_tasks as build_dictionary_tasks,
        mine_candidates,
        select_candidate_mix,
        validate_decision,
    )
    from .prepare_cross_year_data import (
        PositionMatcher,
        SkillMatcher,
        clean_description,
        load_json,
        normalize_record,
        record_hash,
        short_patterns,
        text,
    )
except ImportError:
    import sys

    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from common.data_isolation import assert_allowed_path
    from common.deepseek_client import DeepSeekConfig, DeepSeekJsonClient, run_cached_tasks
    from common.dictionary_paths import dictionary_dir
    from preprocessing.deepseek_low_confidence_workflow import (
        SYSTEM_PROMPT as JD_REVIEW_PROMPT,
        build_tasks as build_jd_tasks,
        validate_result as validate_jd_result,
    )
    from preprocessing.dictionary_update_workflow import (
        SYSTEM_PROMPT as DICTIONARY_REVIEW_PROMPT,
        apply_approved,
        build_llm_tasks as build_dictionary_tasks,
        mine_candidates,
        select_candidate_mix,
        validate_decision,
    )
    from preprocessing.prepare_cross_year_data import (
        PositionMatcher,
        SkillMatcher,
        clean_description,
        load_json,
        normalize_record,
        record_hash,
        short_patterns,
        text,
    )


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_OUTPUT = ROOT / "outputs" / "dictionary_improvement_v4" / "pro_auto_update"
DEFAULT_BASE = dictionary_dir("v4_base")
DEFAULT_CONFIG = ROOT / "config" / "llm.deepseek.pro.json"
DEFAULT_SOURCES = [
    ROOT / "data" / "evaluation" / "development" / "legacy_2026_150.csv",
    ROOT / "data" / "evaluation" / "development" / "teammate_tzb_50.csv",
]
TAG_SPLIT_RE = re.compile(r"[,，、;；]\s*")
GENERIC_TERMS = {
    "ai", "it", "cv", "nlp", "os", "web", "app", "pc", "id", "sdk", "api", "poc", "cad",
    "工程师", "经理", "主管", "专员", "顾问", "专家", "高级工程师", "资深工程师",
    "开发", "算法", "系统", "平台", "技术", "软件", "硬件", "数据",
}
CANONICAL_STANDARD_NAMES = {
    "numpy": "NumPy",
    "pandas": "Pandas",
}
UNSAFE_MERGE_PAIRS = {
    ("cad", "autocad"),
    ("llama", "llm"),
    ("cv", "opencv"),
    ("caffe", "tensorflow"),
    ("illustrator", "photoshop"),
    ("sap", "erp"),
    ("os", "linux"),
}
PUBLICATION_FIELDS = [
    "candidate_id", "candidate_type", "raw_term", "frequency", "company_count", "years",
    "evidence_summary", "decision", "suggested_standard_name", "category", "layer",
    "aliases", "definition", "reason", "confidence", "evidence_ids", "validation_errors",
    "human_decision", "human_comment", "publication_decision", "approval_basis", "hold_reasons",
]


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_csv(path: Path) -> List[Dict[str, str]]:
    last_error: Exception | None = None
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            with path.open("r", encoding=encoding, newline="") as handle:
                return [
                    {str(key or ""): str(value or "") for key, value in row.items() if key}
                    for row in csv.DictReader(handle)
                ]
        except UnicodeError as exc:
            last_error = exc
    raise ValueError(f"无法读取CSV：{path}: {last_error}")


def content_key(row: Dict[str, str]) -> str:
    payload = "|".join([
        text(row.get("企业名称")),
        text(row.get("招聘岗位")),
        clean_description(row.get("职位描述") or row.get("清洗后职位描述")),
    ])
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def infer_year(row: Dict[str, str]) -> int:
    for key in ("招聘发布年份", "year", "招聘结束年份"):
        value = text(row.get(key))
        match = re.search(r"20(?:2[0-6])", value)
        if match:
            return int(match.group())
    return 2026


def split_tags(value: str) -> List[str]:
    tags = []
    for item in TAG_SPLIT_RE.split(str(value or "")):
        item = re.sub(r":[A-Za-z_]+$", "", item.strip())
        if item and item not in tags:
            tags.append(item)
    return tags


def load_update_sets(source_paths: Sequence[Path]) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """读取并精确去重旧更新集；拒绝疑似盲测文件。"""
    rows: List[Dict[str, Any]] = []
    seen: set[str] = set()
    per_source: List[Dict[str, Any]] = []
    duplicate_count = 0
    for source in source_paths:
        source = assert_allowed_path(source, "自动字典更新")
        if not source.exists():
            raise FileNotFoundError(source)
        source_rows = read_csv(source)
        kept = 0
        duplicates = 0
        for row in source_rows:
            key = content_key(row)
            if key in seen:
                duplicates += 1
                duplicate_count += 1
                continue
            seen.add(key)
            rows.append({"row": row, "source": str(source), "content_sha256": key})
            kept += 1
        per_source.append({
            "path": str(source),
            "sha256": sha256(source),
            "source_rows": len(source_rows),
            "kept_unique_rows": kept,
            "duplicates_skipped": duplicates,
        })
    return rows, {
        "sources": per_source,
        "unique_rows": len(rows),
        "duplicates_skipped": duplicate_count,
        "blind_source_patterns_rejected": ["300", "blind", "holdout", "盲测", "newtest"],
    }


def build_corpus(
    update_rows: Sequence[Dict[str, Any]],
    output_path: Path,
    base_dir: Path,
) -> Dict[str, Any]:
    position_path = base_dir / "position_dict.reviewed.json"
    skill_path = base_dir / "skill_dict.reviewed.json"
    responsibility_path = base_dir / "responsibility_dict.reviewed.json"
    scenario_path = base_dir / "scenario_dict.reviewed.json"
    position_data = load_json(position_path)
    skill_data = load_json(skill_path)
    responsibility_data = load_json(responsibility_path)
    scenario_data = load_json(scenario_path)
    position_matcher = PositionMatcher(position_data)
    skill_matcher = SkillMatcher(skill_data)
    responsibilities = [
        short_patterns(item, "responsibility_id")
        for item in responsibility_data.get("responsibility_taxonomy", [])
    ]
    scenarios = [
        short_patterns(item, "scenario_id")
        for item in scenario_data.get("scenario_dictionary", [])
    ]

    output_path.parent.mkdir(parents=True, exist_ok=True)
    counts: Counter[str] = Counter()
    with output_path.open("w", encoding="utf-8", newline="\n") as handle:
        for source_item in update_rows:
            row = source_item["row"]
            year = infer_year(row)
            digest = record_hash(
                year,
                text(row.get("企业名称")),
                text(row.get("招聘岗位")),
                clean_description(row.get("职位描述") or row.get("清洗后职位描述")),
            )
            normalized = normalize_record(
                row, year, position_matcher, position_data, skill_matcher,
                responsibilities, scenarios, digest,
            )
            normalized["update_source"] = source_item["source"]
            normalized["update_content_sha256"] = source_item["content_sha256"]
            normalized["gold_job_family"] = text(row.get("标注岗位类别")) or None
            normalized["gold_skill_labels"] = split_tags(row.get("标注技能标签", ""))
            normalized["update_set_only"] = True
            handle.write(json.dumps(normalized, ensure_ascii=False, separators=(",", ":")) + "\n")
            counts["records"] += 1
            counts["with_gold_job_family"] += int(bool(normalized["gold_job_family"]))
            counts["with_gold_skills"] += int(bool(normalized["gold_skill_labels"]))
    return {
        **dict(counts),
        "output": str(output_path.resolve()),
        "sha256": sha256(output_path),
        "base_dictionaries": {
            "position": {"path": str(position_path.resolve()), "sha256": sha256(position_path)},
            "skill": {"path": str(skill_path.resolve()), "sha256": sha256(skill_path)},
            "responsibility": {"path": str(responsibility_path.resolve()), "sha256": sha256(responsibility_path)},
            "scenario": {"path": str(scenario_path.resolve()), "sha256": sha256(scenario_path)},
        },
    }


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def write_jsonl(path: Path, rows: Iterable[Dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")


def merge_overlays(rows: Sequence[Dict[str, Any]]) -> List[Dict[str, Any]]:
    merged: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        jd_id = str(row.get("jd_id") or "")
        if not jd_id:
            continue
        target = merged.setdefault(jd_id, {
            "jd_id": jd_id,
            "job": {},
            "validated_skills": [],
            "rejected_skills": [],
            "responsibilities": [],
            "dictionary_candidates": [],
            "rejected_dictionary_candidates": [],
            "needs_human_review": False,
        })
        for key in (
            "validated_skills", "rejected_skills", "responsibilities",
            "dictionary_candidates", "rejected_dictionary_candidates",
        ):
            target[key].extend(row.get(key) or [])
        if row.get("job"):
            target["job"] = row["job"]
        target["needs_human_review"] = bool(
            target["needs_human_review"] or row.get("needs_human_review")
        )
    return list(merged.values())


def float_value(value: Any) -> float:
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def list_value(value: Any) -> List[str]:
    if isinstance(value, list):
        return [str(item) for item in value]
    try:
        parsed = json.loads(str(value or "[]"))
        return [str(item) for item in parsed] if isinstance(parsed, list) else []
    except json.JSONDecodeError:
        return []


def term_pattern(term: str) -> re.Pattern[str]:
    escaped = re.escape(term)
    if re.fullmatch(r"[A-Za-z0-9+#._/\-]+", term):
        return re.compile(rf"(?<![A-Za-z0-9]){escaped}(?![A-Za-z0-9])", re.IGNORECASE)
    return re.compile(escaped, re.IGNORECASE)


def unsafe_merge_cooccurrence(raw: str, target: str, evidence: Sequence[str]) -> bool:
    if not raw or not target or raw.casefold() == target.casefold():
        return False
    raw_re = term_pattern(raw)
    target_re = term_pattern(target)
    return any(raw_re.search(item) and target_re.search(item) for item in evidence)


def create_pro_publication_review(
    decisions: Sequence[Dict[str, Any]],
    output_path: Path,
    confidence_threshold: float = 0.95,
    min_frequency: int = 2,
    min_companies: int = 2,
    base_dir: Path | None = None,
) -> Dict[str, Any]:
    """把 Pro 裁决转换为保守机器发布表；不冒充人工批准。"""
    rows: List[Dict[str, Any]] = []
    counts: Counter[str] = Counter()
    standard_names: Dict[str, Dict[str, str]] = {
        "skill": {}, "position": {}, "responsibility": {}, "scenario": {},
    }
    aliases_by_standard: Dict[Tuple[str, str], set[str]] = {}
    if base_dir:
        skill_data = load_json(base_dir / "skill_dict.reviewed.json")
        position_data = load_json(base_dir / "position_dict.reviewed.json")
        responsibility_data = load_json(base_dir / "responsibility_dict.reviewed.json")
        scenario_data = load_json(base_dir / "scenario_dict.reviewed.json")
        for name in skill_data.get("skills", {}):
            standard_names["skill"].setdefault(str(name).casefold(), str(name))
            aliases = skill_data.get("skill_synonyms", {}).get(name, [])
            aliases_by_standard[("skill", str(name))] = {
                str(value).casefold() for value in [name, *aliases]
            }
        for name, aliases in position_data.get("position_standard", {}).items():
            standard_names["position"].setdefault(str(name).casefold(), str(name))
            aliases_by_standard[("position", str(name))] = {
                str(value).casefold() for value in [name, *aliases]
            }
        for item in responsibility_data.get("responsibility_taxonomy", []):
            name = str(item.get("standard_name") or "")
            standard_names["responsibility"].setdefault(name.casefold(), name)
            aliases_by_standard[("responsibility", name)] = {
                str(value).casefold() for value in [name, *(item.get("aliases") or [])]
            }
        for item in scenario_data.get("scenario_dictionary", []):
            name = str(item.get("standard_name") or "")
            standard_names["scenario"].setdefault(name.casefold(), name)
            aliases_by_standard[("scenario", name)] = {
                str(value).casefold() for value in [name, *(item.get("aliases") or [])]
            }
    for source in decisions:
        reasons: List[str] = []
        decision = str(source.get("decision") or "observe")
        candidate_type = str(source.get("candidate_type") or "")
        raw = str(source.get("raw_term") or "").strip()
        standard = str(source.get("suggested_standard_name") or raw).strip()
        standard = CANONICAL_STANDARD_NAMES.get(standard.casefold(), standard)
        proposed_aliases = [raw, *list_value(source.get("aliases"))]
        confidence = float_value(source.get("confidence"))
        evidence_ids = list_value(source.get("evidence_ids"))
        validation_errors = list_value(source.get("validation_errors"))
        evidence_summary = list_value(source.get("evidence_summary"))
        frequency = int(float_value(source.get("frequency")))
        companies = int(float_value(source.get("company_count")))

        if decision not in {"add", "merge_alias"}:
            reasons.append(f"decision:{decision}")
        if validation_errors:
            reasons.append("validation_errors")
        if confidence < confidence_threshold:
            reasons.append("low_confidence")
        if frequency < min_frequency:
            reasons.append("insufficient_frequency")
        if companies < min_companies:
            reasons.append("insufficient_company_coverage")
        if len(evidence_ids) < 2:
            reasons.append("insufficient_cited_evidence")
        if not raw or not standard or len(raw) > 80 or len(standard) > 80:
            reasons.append("invalid_term_length")
        if raw.casefold() in {term.casefold() for term in GENERIC_TERMS}:
            reasons.append("generic_or_ambiguous_term")
        if re.search(r"<[^>]+>|https?://|www\.|招聘|五险|双休|急聘", raw, re.IGNORECASE):
            reasons.append("noise_pattern")
        if candidate_type == "position" and (
            standard in GENERIC_TERMS or len(standard) < 3
        ):
            reasons.append("generic_position")
        if candidate_type in {"responsibility", "scenario"} and decision == "add":
            if frequency < 3 or companies < 3 or confidence < 0.97:
                reasons.append("new_taxonomy_requires_stronger_support")
        if decision == "merge_alias" and unsafe_merge_cooccurrence(
            raw, standard, evidence_summary
        ):
            reasons.append("raw_and_target_cooccur_as_distinct_terms")
        if decision == "merge_alias" and (
            raw.casefold(), standard.casefold()
        ) in UNSAFE_MERGE_PAIRS:
            reasons.append("known_broader_narrower_or_distinct_merge")

        existing_target = (
            standard
            if (candidate_type, standard) in aliases_by_standard
            else standard_names.get(candidate_type, {}).get(standard.casefold())
        )
        if decision == "add" and existing_target:
            # 大小写不同但语义相同的新增项转成已有标准的别名，防止 Pandas/pandas 双标准。
            decision = "merge_alias"
            standard = existing_target
        elif decision == "merge_alias" and existing_target:
            standard = existing_target
        elif decision == "merge_alias" and not existing_target:
            reasons.append("merge_target_not_in_snapshot")

        if decision == "merge_alias" and not reasons:
            current_aliases = aliases_by_standard.get((candidate_type, standard), {standard.casefold()})
            new_aliases = [
                value for value in proposed_aliases
                if value and value.casefold() not in current_aliases
            ]
            if not new_aliases:
                reasons.append("no_effect_existing_aliases")
            proposed_aliases = new_aliases

        approved = not reasons
        row = {
            key: source.get(key, "")
            for key in PUBLICATION_FIELDS
            if key not in {"publication_decision", "approval_basis", "hold_reasons"}
        }
        row.update({
            "decision": decision,
            "suggested_standard_name": standard,
            "aliases": proposed_aliases,
            "human_decision": "",
            "human_comment": "",
            "publication_decision": "approve" if approved else "hold",
            "approval_basis": (
                "pro_high_confidence_cross_company_evidence_and_program_guards"
                if approved else "machine_hold"
            ),
            "hold_reasons": reasons,
        })
        rows.append(row)
        counts["approved" if approved else "held"] += 1
        counts[f"{'approved' if approved else 'held'}_{candidate_type}"] += 1
        if approved:
            counts[f"approved_{decision}"] += 1
            if decision == "add":
                standard_names.setdefault(candidate_type, {})[standard.casefold()] = standard
                aliases_by_standard[(candidate_type, standard)] = {
                    value.casefold() for value in [standard, *proposed_aliases]
                }
            else:
                aliases_by_standard.setdefault((candidate_type, standard), set()).update(
                    value.casefold() for value in proposed_aliases
                )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=PUBLICATION_FIELDS)
        writer.writeheader()
        for row in rows:
            writer.writerow({
                key: json.dumps(row.get(key), ensure_ascii=False)
                if isinstance(row.get(key), list) else row.get(key, "")
                for key in PUBLICATION_FIELDS
            })
    report = {
        "input_decisions": len(decisions),
        "confidence_threshold": confidence_threshold,
        "min_frequency": min_frequency,
        "min_companies": min_companies,
        "automatic": True,
        "approval_is_not_human_review": True,
        **dict(counts),
        "output": str(output_path.resolve()),
    }
    write_json(output_path.with_suffix(".report.json"), report)
    return report


def dictionary_counts(directory: Path) -> Dict[str, int]:
    skill = load_json(directory / "skill_dict.reviewed.json")
    position = load_json(directory / "position_dict.reviewed.json")
    responsibility = load_json(directory / "responsibility_dict.reviewed.json")
    scenario = load_json(directory / "scenario_dict.reviewed.json")
    return {
        "skill": len(skill.get("skills", {})),
        "position": len(position.get("position_standard", {})),
        "responsibility": len(responsibility.get("responsibility_taxonomy", [])),
        "scenario": len(scenario.get("scenario_dictionary", [])),
    }


def stamp_dictionary_version(directory: Path, version: str) -> Dict[str, str]:
    hashes: Dict[str, str] = {}
    for path in sorted(directory.glob("*.reviewed.json")):
        data = load_json(path)
        data["dictionary_version"] = version
        path.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        hashes[path.name] = sha256(path)
    if len(hashes) != 4:
        raise ValueError(f"字典快照必须包含4个reviewed JSON，实际为{len(hashes)}")
    return hashes


def cache_usage_summary(paths: Sequence[Path]) -> Dict[str, Any]:
    all_rows: List[Dict[str, Any]] = []
    unique_rows: Dict[str, Dict[str, Any]] = {}
    for path in paths:
        if not path.exists():
            continue
        with path.open("r", encoding="utf-8") as handle:
            for line in handle:
                if not line.strip():
                    continue
                row = json.loads(line)
                all_rows.append(row)
                unique_rows[str(row.get("task_hash") or hashlib.sha256(line.encode()).hexdigest())] = row
    cost = sum(
        float((row.get("usage") or {}).get("estimated_cost_cny")
              or row.get("estimated_cost_cny") or 0)
        for row in all_rows
    )
    return {
        "cache_rows": len(all_rows),
        "unique_cached_requests": len(unique_rows),
        "duplicate_cache_rows": len(all_rows) - len(unique_rows),
        "successful_requests": sum(
            bool(row.get("result")) and not row.get("error") for row in all_rows
        ),
        "error_requests": sum(bool(row.get("error")) for row in all_rows),
        "cumulative_estimated_or_actual_spent_cny": round(cost, 6),
    }


def validate_dictionary_snapshot(base_dir: Path, output_dir: Path) -> Dict[str, Any]:
    base_skill = load_json(base_dir / "skill_dict.reviewed.json")
    output_skill = load_json(output_dir / "skill_dict.reviewed.json")
    errors: List[str] = []
    warnings: List[str] = []

    casefold_groups: Dict[str, List[str]] = {}
    for name in output_skill.get("skills", {}):
        casefold_groups.setdefault(str(name).casefold(), []).append(str(name))
    duplicate_standards = {
        key: values for key, values in casefold_groups.items() if len(values) > 1
    }
    unexpected_duplicates = {
        key: values for key, values in duplicate_standards.items()
        if set(values) != {"SOC", "SoC"}
    }
    if unexpected_duplicates:
        errors.append("unexpected_casefold_duplicate_skill_standards")
    if "soc" in duplicate_standards:
        warnings.append("SOC/SoC为有意保留的大小写语义对")

    alias_owners: Dict[str, set[str]] = {}
    for standard, aliases in output_skill.get("skill_synonyms", {}).items():
        for alias in [standard, *aliases]:
            alias_owners.setdefault(str(alias).casefold(), set()).add(str(standard))
    collisions = {
        alias: sorted(owners) for alias, owners in alias_owners.items() if len(owners) > 1
    }
    unexpected_collisions = {
        alias: owners for alias, owners in collisions.items()
        if set(owners) != {"SOC", "SoC"}
    }
    if unexpected_collisions:
        errors.append("unexpected_skill_alias_multi_ownership")

    for filename in (
        "position_dict.reviewed.json", "skill_dict.reviewed.json",
        "responsibility_dict.reviewed.json", "scenario_dict.reviewed.json",
    ):
        if not (output_dir / filename).exists():
            errors.append(f"missing:{filename}")

    return {
        "valid": not errors,
        "errors": errors,
        "warnings": warnings,
        "casefold_duplicate_skill_standards": duplicate_standards,
        "skill_alias_collisions": collisions,
        "added_skills": sorted(
            set(output_skill.get("skills", {})) - set(base_skill.get("skills", {}))
        ),
    }


def evaluate_development_sources(
    source_manifest: Dict[str, Any],
    base_dir: Path,
    output_dir: Path,
    evaluation_dir: Path,
) -> List[Dict[str, Any]]:
    try:
        from ..evaluation.evaluate_current_extraction import run_evaluation
    except ImportError:
        from evaluation.evaluate_current_extraction import run_evaluation

    reports: List[Dict[str, Any]] = []
    for index, source in enumerate(source_manifest.get("sources") or [], start=1):
        if int(source.get("kept_unique_rows") or 0) <= 0:
            continue
        labels = Path(str(source["path"]))
        base_metrics = run_evaluation(
            labels,
            base_dir / "position_dict.reviewed.json",
            base_dir / "skill_dict.reviewed.json",
            evaluation_dir / f"source_{index:02d}_base_v4",
        )
        output_metrics = run_evaluation(
            labels,
            output_dir / "position_dict.reviewed.json",
            output_dir / "skill_dict.reviewed.json",
            evaluation_dir / f"source_{index:02d}_pro_candidate",
        )
        reports.append({
            "label_file": str(labels.resolve()),
            "row_count": base_metrics["labeled_row_count"],
            "base_v4": {
                key: base_metrics[key] for key in (
                    "position_family_accuracy", "skill_micro_precision",
                    "skill_micro_recall", "skill_micro_f1",
                )
            },
            "pro_candidate": {
                key: output_metrics[key] for key in (
                    "position_family_accuracy", "skill_micro_precision",
                    "skill_micro_recall", "skill_micro_f1",
                )
            },
            "not_blind_evaluation": True,
        })
    write_json(evaluation_dir / "development_evaluation_summary.json", reports)
    return reports


def successful_results(
    batch: Dict[str, Any],
    expected_count: int,
) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
    results = list(batch.get("results") or [])
    errors = [row for row in results if row.get("error") or not row.get("result")]
    successes = [row for row in results if row.get("result") and not row.get("error")]
    if len(results) != expected_count:
        errors.append({
            "error": f"incomplete_result_set:{len(results)}/{expected_count}",
        })
    return successes, errors


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="用旧更新集和DeepSeek Pro自动更新V4候选字典")
    parser.add_argument("--source", action="append", default=[], help="旧更新集CSV；可重复传入")
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT))
    parser.add_argument("--base-dir", default=str(DEFAULT_BASE))
    parser.add_argument("--config", default=str(DEFAULT_CONFIG))
    parser.add_argument("--execute", action="store_true", help="显式联网并在全部任务成功后发布候选字典")
    parser.add_argument("--max-candidates", type=int, default=300)
    parser.add_argument("--min-frequency", type=int, default=2)
    parser.add_argument("--min-companies", type=int, default=2)
    parser.add_argument("--confidence-threshold", type=float, default=0.95)
    parser.add_argument("--extraction-budget-yuan", type=float, default=5.0)
    parser.add_argument("--candidate-budget-yuan", type=float, default=3.0)
    parser.add_argument("--concurrency", type=int, default=8)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    output_dir = Path(args.output_dir)
    base_dir = Path(args.base_dir)
    sources = [Path(value) for value in args.source] if args.source else DEFAULT_SOURCES
    output_dir.mkdir(parents=True, exist_ok=True)

    update_rows, source_manifest = load_update_sets(sources)
    corpus_path = output_dir / "update_corpus" / "normalized_update_records.jsonl"
    corpus_manifest = build_corpus(update_rows, corpus_path, base_dir)
    write_json(output_dir / "update_corpus" / "source_manifest.json", {
        **source_manifest,
        "corpus": corpus_manifest,
        "future_300_blind_set_used": False,
    })

    skill_path = base_dir / "skill_dict.reviewed.json"
    position_path = base_dir / "position_dict.reviewed.json"
    responsibility_path = base_dir / "responsibility_dict.reviewed.json"
    scenario_path = base_dir / "scenario_dict.reviewed.json"
    config = DeepSeekConfig.load(Path(args.config))
    client = DeepSeekJsonClient(config)

    jd_tasks, selection = build_jd_tasks(
        corpus_path, len(update_rows), min_priority=0,
        skill_dict_path=skill_path, position_dict_path=position_path,
    )
    write_json(output_dir / "jd_review" / "llm_tasks.json", jd_tasks)
    jd_batch = run_cached_tasks(
        client, JD_REVIEW_PROMPT, jd_tasks,
        output_dir / "jd_review" / "deepseek_cache.jsonl",
        execute=args.execute, max_tasks=len(jd_tasks),
        budget_cny=args.extraction_budget_yuan,
        expected_output_tokens=700, concurrency=args.concurrency,
    )
    jd_successes, jd_errors = successful_results(jd_batch, len(jd_tasks)) if args.execute else ([], [])
    overlays: List[Dict[str, Any]] = []
    if args.execute:
        task_lookup = {str(task["task_id"]): task for task in jd_tasks}
        for row in jd_successes:
            task_id = str(row.get("task_id") or row["result"].get("task_id") or "")
            if task_id in task_lookup:
                overlays.append(validate_jd_result(task_lookup[task_id], row["result"]))
    overlays = merge_overlays(overlays)
    overlay_path = output_dir / "jd_review" / "validated_overlays.jsonl"
    write_jsonl(overlay_path, overlays)
    jd_report = {
        **{key: value for key, value in jd_batch.items() if key != "results"},
        "task_count": len(jd_tasks),
        "validated_overlay_count": len(overlays),
        "error_count": len(jd_errors),
        "selection": selection,
        "model": config.model,
    }
    write_json(output_dir / "jd_review" / "run_report.json", jd_report)

    candidates = mine_candidates(
        corpus_path, args.min_frequency, args.min_companies, 0,
        overlay_path if overlays else None, skill_path,
        responsibility_path, scenario_path,
    )
    candidates = select_candidate_mix(candidates, args.max_candidates)
    write_json(output_dir / "candidate_review" / "dictionary_candidates.json", candidates)
    dictionary_tasks = build_dictionary_tasks(
        candidates, skill_path, position_path, responsibility_path, scenario_path,
    )
    write_json(output_dir / "candidate_review" / "llm_dictionary_tasks.json", dictionary_tasks)
    candidate_batch = run_cached_tasks(
        client, DICTIONARY_REVIEW_PROMPT, dictionary_tasks,
        output_dir / "candidate_review" / "deepseek_dictionary_cache.jsonl",
        execute=args.execute and not jd_errors,
        max_tasks=len(dictionary_tasks),
        budget_cny=args.candidate_budget_yuan,
        expected_output_tokens=400, concurrency=args.concurrency,
    )
    candidate_successes, candidate_errors = (
        successful_results(candidate_batch, len(dictionary_tasks))
        if args.execute and not jd_errors else ([], [])
    )
    task_lookup = {str(task["task_id"]): task for task in dictionary_tasks}
    decisions = []
    for row in candidate_successes:
        task_id = str(row.get("task_id") or row["result"].get("task_id") or "")
        if task_id in task_lookup:
            decisions.append(validate_decision(task_lookup[task_id], row["result"]))
    candidate_report = {
        **{key: value for key, value in candidate_batch.items() if key != "results"},
        "candidate_count": len(candidates),
        "decision_count": len(decisions),
        "error_count": len(candidate_errors),
        "model": config.model,
    }
    write_json(output_dir / "candidate_review" / "run_report.json", candidate_report)

    publication_path = output_dir / "publication" / "pro_publication_review.csv"
    publication_report = create_pro_publication_review(
        decisions, publication_path,
        confidence_threshold=args.confidence_threshold,
        min_frequency=args.min_frequency,
        min_companies=args.min_companies,
        base_dir=base_dir,
    )

    applied: Dict[str, int] = {}
    output_hashes: Dict[str, str] = {}
    snapshot_validation: Dict[str, Any] | None = None
    development_evaluation: List[Dict[str, Any]] = []
    reviewed_dir = output_dir / "reviewed_dictionaries"
    complete = bool(args.execute and not jd_errors and not candidate_errors)
    if complete:
        applied = apply_approved(
            publication_path, reviewed_dir,
            skill_path, position_path, responsibility_path, scenario_path,
        )
        output_hashes = stamp_dictionary_version(reviewed_dir, "v4_pro_candidate")
        snapshot_validation = validate_dictionary_snapshot(base_dir, reviewed_dir)
        if not snapshot_validation["valid"]:
            raise RuntimeError(f"自动字典快照校验失败：{snapshot_validation['errors']}")
        write_json(output_dir / "snapshot_validation.json", snapshot_validation)
        development_evaluation = evaluate_development_sources(
            source_manifest, base_dir, reviewed_dir, output_dir / "evaluation",
        )

    cache_usage = cache_usage_summary([
        output_dir / "jd_review" / "deepseek_cache.jsonl",
        output_dir / "candidate_review" / "deepseek_dictionary_cache.jsonl",
    ])

    manifest = {
        "status": "v4_pro_candidate" if complete else "dry_run_or_incomplete",
        "model": config.model,
        "automatic_pro_publication": True,
        "approval_is_not_human_review": True,
        "future_300_blind_set_used": False,
        "unique_update_records": len(update_rows),
        "source_manifest": source_manifest,
        "corpus_manifest": corpus_manifest,
        "jd_review": jd_report,
        "candidate_review": candidate_report,
        "publication": publication_report,
        "applied": applied,
        "base_counts": dictionary_counts(base_dir),
        "output_counts": dictionary_counts(reviewed_dir) if complete else None,
        "output_hashes": output_hashes,
        "snapshot_validation": snapshot_validation,
        "development_evaluation": development_evaluation,
        "cumulative_api_usage": cache_usage,
        "budgets_cny": {
            "extraction_cap": args.extraction_budget_yuan,
            "candidate_cap": args.candidate_budget_yuan,
            "total_cap": args.extraction_budget_yuan + args.candidate_budget_yuan,
        },
    }
    write_json(output_dir / "auto_update_manifest.json", manifest)
    print(json.dumps({
        "status": manifest["status"],
        "unique_update_records": len(update_rows),
        "jd_tasks": len(jd_tasks),
        "candidates": len(candidates),
        "approved": publication_report.get("approved", 0),
        "held": publication_report.get("held", 0),
        "applied": applied,
        "estimated_or_actual_spent_cny": round(
            float(jd_report.get("estimated_or_actual_spent_cny") or 0)
            + float(candidate_report.get("estimated_or_actual_spent_cny") or 0),
            6,
        ),
        "output_dir": str(output_dir.resolve()),
    }, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
