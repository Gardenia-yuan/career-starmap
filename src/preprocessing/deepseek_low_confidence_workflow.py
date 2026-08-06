#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""仅对低置信度 JD 做一次 DeepSeek 联合抽取；默认 dry-run。"""

from __future__ import annotations

import argparse
import hashlib
import heapq
import json
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, Iterator, List, Optional

try:
    from ..common.data_isolation import assert_allowed_path
    from ..common.deepseek_client import DeepSeekConfig, DeepSeekJsonClient, run_cached_tasks
    from ..common.dictionary_paths import dictionary_paths
except ImportError:
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from common.data_isolation import assert_allowed_path
    from common.deepseek_client import DeepSeekConfig, DeepSeekJsonClient, run_cached_tasks
    from common.dictionary_paths import dictionary_paths


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_INPUT = ROOT / "data" / "processed" / "cross_year_2020_2026" / "low_confidence_records.jsonl"
DEFAULT_ALL_RECORDS = ROOT / "data" / "processed" / "cross_year_2020_2026" / "normalized_jds_2020_2026.jsonl"
DEFAULT_OUTPUT_DIR = ROOT / "outputs" / "cross_year_2020_2026" / "llm_extraction"
DEFAULT_CONFIG = ROOT / "config" / "llm.deepseek.json"
PRODUCTION_DICTIONARIES = dictionary_paths("production")
SKILL_DICT = PRODUCTION_DICTIONARIES["skill"]
POSITION_DICT = PRODUCTION_DICTIONARIES["position"]


SYSTEM_PROMPT = """你是招聘JD结构化审核助手。只依据给定JD原文和候选字典输出JSON。
一次完成岗位归一化、技能补抽、职责摘要和字典候选发现。不得编造原文没有的信息。
每个技能、职责和候选词必须给出JD原文中的连续证据片段。若不确定，返回空数组或needs_human_review=true。
不得把普通词、福利、公司介绍、职级、部门名当作岗位或技能。
严格控制输出长度：skills最多5项，responsibilities最多3项，dictionary_candidates最多3项；
每个evidence只引用最短必要连续片段且不超过50个字符，reason不超过80个字符；不要输出输入字段和额外键。"""


def read_jsonl(path: Path) -> Iterator[Dict[str, Any]]:
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                row = json.loads(line)
                if isinstance(row, dict):
                    yield row


def load_json(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def select_records(
    path: Path, max_records: int, min_priority: int,
) -> tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """按年度均衡选择最高风险记录，避免文件顺序造成只抽到早期年份。"""
    heaps: Dict[int, List[Any]] = defaultdict(list)
    stats: Counter[str] = Counter()
    eligible_by_year: Counter[int] = Counter()
    priority_counts: Counter[int] = Counter()
    for record in read_jsonl(path):
        stats["pool_rows"] += 1
        priority = int(record.get("review_priority") or 0)
        priority_counts[priority] += 1
        if priority < min_priority:
            continue
        stats["eligible_rows"] += 1
        year = int(record.get("year") or 0)
        eligible_by_year[year] += 1
        confidence = float(record.get("extraction_confidence") or 0.0)
        jd_id = str(record.get("jd_id") or "")
        tie_breaker = int(hashlib.sha1(jd_id.encode("utf-8")).hexdigest()[:12], 16)
        # 越高越应被选中：优先级高、综合置信度低、稳定哈希较大。
        entry = (priority, -confidence, tie_breaker, jd_id, record)
        heap = heaps[year]
        heapq.heappush(heap, entry)
        if len(heap) > max_records:
            heapq.heappop(heap)

    ranked = {
        year: [entry[-1] for entry in sorted(heap, reverse=True)]
        for year, heap in heaps.items()
    }
    selected: List[Dict[str, Any]] = []
    offsets = Counter()
    years = sorted(ranked)
    while len(selected) < max_records:
        progressed = False
        for year in years:
            offset = offsets[year]
            if offset < len(ranked[year]):
                selected.append(ranked[year][offset])
                offsets[year] += 1
                progressed = True
                if len(selected) >= max_records:
                    break
        if not progressed:
            break
    selection_report = {
        "pool_rows": stats["pool_rows"],
        "eligible_rows": stats["eligible_rows"],
        "selected_rows": len(selected),
        "min_priority": min_priority,
        "priority_counts": dict(sorted(priority_counts.items())),
        "eligible_by_year": dict(sorted(eligible_by_year.items())),
        "selected_by_year": dict(sorted(Counter(int(row.get("year") or 0) for row in selected).items())),
    }
    return selected, selection_report


def build_tasks(
    path: Path, max_records: int, min_priority: int = 2,
    skill_dict_path: Path = SKILL_DICT,
    position_dict_path: Path = POSITION_DICT,
) -> tuple[List[Dict[str, Any]], Dict[str, Any]]:
    skill_data = load_json(skill_dict_path)
    position_data = load_json(position_dict_path)
    skill_names = sorted(skill_data.get("skills", {}))
    position_names = sorted(position_data.get("position_standard", {}))
    selected, selection_report = select_records(path, max_records, min_priority)
    tasks = []
    for record in selected:
        tasks.append({
            "task_id": str(record["jd_id"]),
            "year": record.get("year"),
            "raw_job_title": record.get("raw_job_title"),
            "current_standard_job": record.get("standard_job_name"),
            "current_skills": record.get("unique_skill_names", []),
            "review_reasons": record.get("llm_review_reasons", []),
            "review_flags": record.get("review_flags", []),
            "review_priority": record.get("review_priority"),
            "extraction_confidence": record.get("extraction_confidence"),
            "confidence_components": record.get("confidence_components", {}),
            "jd_text": str(record.get("cleaned_description") or "")[:3500],
            "allowed_standard_jobs": position_names,
            "allowed_standard_skills": skill_names,
            "output_schema": {
                "task_id": "string",
                "job": {
                    "decision": "existing|new_candidate|uncertain",
                    "standard_name": "string",
                    "position_type": "string",
                    "confidence": "0-1",
                    "reason": "string",
                },
                "skills": [{"standard_name": "string", "evidence": "原文连续片段", "confidence": "0-1"}],
                "responsibilities": [{"name": "string", "evidence": "原文连续片段"}],
                "dictionary_candidates": [{
                    "type": "skill|position|responsibility|scenario",
                    "raw_term": "string",
                    "suggested_standard_name": "string",
                    "action": "add|merge_alias|observe",
                    "evidence": "原文连续片段",
                }],
                "needs_human_review": "boolean",
            },
        })
    return tasks, selection_report


def evidence_valid(evidence: Any, source: str) -> bool:
    value = str(evidence or "").strip()
    return len(value) >= 2 and value in source


def validate_result(task: Dict[str, Any], result: Dict[str, Any]) -> Dict[str, Any]:
    source = str(task.get("jd_text") or "")
    allowed_skills = set(task.get("allowed_standard_skills") or [])
    allowed_jobs = set(task.get("allowed_standard_jobs") or [])
    job = dict(result.get("job") or {})
    job_decision = str(job.get("decision") or "uncertain")
    if job_decision == "existing" and job.get("standard_name") not in allowed_jobs:
        job_decision = "uncertain"
        job["validation_error"] = "existing岗位不在正式字典"
    job["decision"] = job_decision

    valid_skills = []
    rejected_skills = []
    for item in result.get("skills") or []:
        value = dict(item) if isinstance(item, dict) else {}
        if value.get("standard_name") in allowed_skills and evidence_valid(value.get("evidence"), source):
            valid_skills.append(value)
        else:
            value["validation_error"] = "技能不在正式字典或证据不是JD原文片段"
            rejected_skills.append(value)

    valid_candidates = []
    rejected_candidates = []
    for item in result.get("dictionary_candidates") or []:
        value = dict(item) if isinstance(item, dict) else {}
        if value.get("type") in {"skill", "position", "responsibility", "scenario"} and evidence_valid(value.get("evidence"), source):
            valid_candidates.append(value)
        else:
            value["validation_error"] = "候选类型非法或缺少原文证据"
            rejected_candidates.append(value)

    return {
        "jd_id": task["task_id"],
        "job": job,
        "validated_skills": valid_skills,
        "rejected_skills": rejected_skills,
        "responsibilities": [
            item for item in (result.get("responsibilities") or [])
            if isinstance(item, dict) and evidence_valid(item.get("evidence"), source)
        ],
        "dictionary_candidates": valid_candidates,
        "rejected_dictionary_candidates": rejected_candidates,
        "needs_human_review": bool(result.get("needs_human_review", True)),
    }


def apply_overlays(
    input_path: Path, output_path: Path, overlays: Dict[str, Dict[str, Any]],
    skill_dict_path: Path = SKILL_DICT,
) -> Dict[str, int]:
    skill_data = load_json(skill_dict_path)
    definitions = skill_data.get("skills", {})
    counts = {"records": 0, "overlays_applied": 0, "jobs_updated": 0, "skills_added": 0}
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with input_path.open("r", encoding="utf-8") as source, output_path.open("w", encoding="utf-8", newline="\n") as output:
        for line in source:
            if not line.strip():
                continue
            record = json.loads(line)
            counts["records"] += 1
            overlay = overlays.get(str(record.get("jd_id")))
            if overlay:
                counts["overlays_applied"] += 1
                job = overlay.get("job") or {}
                if job.get("decision") == "existing" and job.get("standard_name"):
                    name = str(job["standard_name"])
                    record["standard_job_name"] = name
                    record["standard_job_id"] = "JOB_" + __import__("hashlib").sha1(name.encode("utf-8")).hexdigest()[:10].upper()
                    record["job_is_pending"] = False
                    record["job_normalization_method"] = "deepseek_validated"
                    record["job_normalization_confidence"] = float(job.get("confidence") or 0.7)
                    counts["jobs_updated"] += 1
                known = set(record.get("unique_skill_names") or [])
                for item in overlay.get("validated_skills") or []:
                    name = str(item["standard_name"])
                    if name in known or name not in definitions:
                        continue
                    definition = definitions[name]
                    skill_row = {
                        "raw_skill": name,
                        "skill_id": "SKILL_" + __import__("hashlib").sha1(name.encode("utf-8")).hexdigest()[:10].upper(),
                        "standard_name": name,
                        "category": definition.get("category"),
                        "parent_skill": definition.get("layer"),
                        "skill_level": None,
                        "source_type": "required",
                        "evidence": item.get("evidence"),
                        "confidence": float(item.get("confidence") or 0.7),
                        "is_pending": False,
                    }
                    record.setdefault("normalized_skills", []).append(skill_row)
                    record.setdefault("unique_skill_names", []).append(name)
                    record.setdefault("unique_skill_ids", []).append(skill_row["skill_id"])
                    known.add(name)
                    counts["skills_added"] += 1
                record["llm_review_applied"] = True
            output.write(json.dumps(record, ensure_ascii=False, separators=(",", ":")) + "\n")
    return counts


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="低置信度JD的DeepSeek受控联合抽取")
    parser.add_argument("--input", default=str(DEFAULT_INPUT))
    parser.add_argument("--all-records", default=str(DEFAULT_ALL_RECORDS))
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR))
    parser.add_argument("--config", default=str(DEFAULT_CONFIG))
    parser.add_argument("--skill-dict", default=str(SKILL_DICT))
    parser.add_argument("--position-dict", default=str(POSITION_DICT))
    parser.add_argument("--max-records", type=int, default=100)
    parser.add_argument("--min-priority", type=int, choices=(1, 2, 3), default=2)
    parser.add_argument("--budget-yuan", type=float, default=20.0)
    parser.add_argument(
        "--expected-output-tokens", type=int, default=700,
        help="结构化JSON最大输出；低于约500容易截断复杂JD",
    )
    parser.add_argument("--execute", action="store_true", help="显式联网调用；默认只生成任务和费用预估")
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--apply-output", help="可选：把通过证据校验的结果流式回填到新JSONL，绝不覆盖输入")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    assert_allowed_path(Path(args.input), "低置信JD审核")
    assert_allowed_path(Path(args.all_records), "低置信JD审核")
    if args.apply_output:
        assert_allowed_path(Path(args.apply_output), "低置信JD审核输出")
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    skill_dict_path = Path(args.skill_dict)
    position_dict_path = Path(args.position_dict)
    tasks, selection_report = build_tasks(
        Path(args.input), args.max_records, args.min_priority,
        skill_dict_path, position_dict_path,
    )
    (output_dir / "llm_tasks.json").write_text(json.dumps(tasks, ensure_ascii=False, indent=2), encoding="utf-8")
    config = DeepSeekConfig.load(Path(args.config))
    client = DeepSeekJsonClient(config)
    batch = run_cached_tasks(
        client=client,
        system_prompt=SYSTEM_PROMPT,
        tasks=tasks,
        cache_path=output_dir / "deepseek_cache.jsonl",
        execute=args.execute,
        max_tasks=args.max_records,
        budget_cny=args.budget_yuan,
        expected_output_tokens=args.expected_output_tokens,
        concurrency=args.concurrency,
    )
    validated = []
    if args.execute:
        task_by_id = {str(task["task_id"]): task for task in tasks}
        for row in batch["results"]:
            if row.get("error") or not row.get("result"):
                continue
            task_id = str(row.get("task_id") or row["result"].get("task_id") or "")
            task = task_by_id.get(task_id)
            if task:
                validated.append(validate_result(task, row["result"]))
    overlays = {row["jd_id"]: row for row in validated}
    with (output_dir / "validated_overlays.jsonl").open("w", encoding="utf-8", newline="\n") as handle:
        for row in validated:
            handle.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
    apply_counts: Optional[Dict[str, int]] = None
    if args.apply_output:
        if not args.execute:
            raise SystemExit("--apply-output 只能与 --execute 一起使用")
        apply_counts = apply_overlays(
            Path(args.all_records), Path(args.apply_output), overlays, skill_dict_path
        )
    report = {k: v for k, v in batch.items() if k != "results"}
    estimated_cost = float(report.get("estimated_or_actual_spent_cny") or 0)
    report.update({
        "api_called": bool(args.execute),
        "actual_spent_cny": estimated_cost if args.execute else 0.0,
        "estimated_cost_if_executed_cny": estimated_cost if not args.execute else None,
        "task_count": len(tasks),
        "validated_overlay_count": len(validated),
        "apply_counts": apply_counts,
        "model": config.model,
        "budget_yuan": args.budget_yuan,
        "selection": selection_report,
    })
    (output_dir / "run_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
