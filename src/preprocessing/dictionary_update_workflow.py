#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""规则挖掘字典候选，DeepSeek语义审核，经可追溯批准后输出版本化字典。"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional, Sequence, Set, Tuple

try:
    from ..common.deepseek_client import DeepSeekConfig, DeepSeekJsonClient, run_cached_tasks
    from ..common.dictionary_paths import dictionary_paths
except ImportError:
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from common.deepseek_client import DeepSeekConfig, DeepSeekJsonClient, run_cached_tasks
    from common.dictionary_paths import dictionary_paths


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_INPUT = ROOT / "data" / "processed" / "cross_year_2020_2026" / "normalized_jds_2020_2026.jsonl"
DEFAULT_OUTPUT_DIR = ROOT / "outputs" / "cross_year_2020_2026" / "dictionary_update"
DEFAULT_CONFIG = ROOT / "config" / "llm.deepseek.json"
PRODUCTION_DICTIONARIES = dictionary_paths("production")
SKILL_DICT = PRODUCTION_DICTIONARIES["skill"]
POSITION_DICT = PRODUCTION_DICTIONARIES["position"]
RESPONSIBILITY_DICT = PRODUCTION_DICTIONARIES["responsibility"]
SCENARIO_DICT = PRODUCTION_DICTIONARIES["scenario"]


SYSTEM_PROMPT = """你是招聘能力词典审核助手。输入是程序从多条JD中挖出的候选词和原文证据。
你只能依据证据判断候选是新词、已有词别名、噪声还是继续观察，不得创造证据中没有的词。
技能类别和技术层必须优先复用给定可选值。岗位候选要排除职级、部门、福利、地点、编号和公司名。
输出单个JSON对象，不输出Markdown。"""

TOKEN_RE = re.compile(r"(?<![A-Za-z0-9])([A-Za-z][A-Za-z0-9+#._/\-]{1,31})(?![A-Za-z0-9])")
STOPWORDS = {
    "and", "or", "the", "with", "for", "from", "this", "that", "have", "will", "job", "work",
    "good", "strong", "plus", "office", "word", "excel", "ppt", "www", "http", "https", "com",
    "hr", "jd", "id", "no", "to", "of", "in", "on", "at", "is", "are", "be", "as", "by",
}
TITLE_NOISE_RE = re.compile(
    r"\bMJ\d+\b|\bJ\d+\b|\d+[-—~至]\d+[kK]|五险|一金|双休|急聘|高薪|招聘|校招|社招",
    flags=re.IGNORECASE,
)


def read_json(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_jsonl(path: Path) -> Iterator[Dict[str, Any]]:
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                row = json.loads(line)
                if isinstance(row, dict):
                    yield row


def normalize_token(value: str) -> str:
    return value.strip("._/-").strip()


def known_skill_terms(data: Dict[str, Any]) -> Set[str]:
    values = {str(name).lower() for name in data.get("skills", {})}
    for aliases in data.get("skill_synonyms", {}).values():
        values.update(str(alias).lower() for alias in aliases)
    return values


def normalize_title(value: str) -> str:
    result = TITLE_NOISE_RE.sub("", value)
    result = re.sub(r"[（(][A-Za-z0-9_\- ]{1,30}[）)]", "", result)
    result = re.sub(r"\s+", " ", result).strip(" ,，、;；-—_/|")
    return result[:80]


def add_evidence(
    store: Dict[Tuple[str, str], Dict[str, Any]],
    candidate_type: str,
    term: str,
    record: Dict[str, Any],
    evidence_text: str,
) -> None:
    key = (candidate_type, term)
    candidate_hash = hashlib.sha1(f"{candidate_type}|{term}".encode("utf-8")).hexdigest()[:10].upper()
    row = store.setdefault(key, {
        "candidate_id": f"DICT_{candidate_type.upper()}_{candidate_hash}",
        "candidate_type": candidate_type,
        "raw_term": term,
        "frequency": 0,
        "years": set(),
        "companies": set(),
        "job_titles": set(),
        "evidence": [],
    })
    row["frequency"] += 1
    row["years"].add(record.get("year"))
    if record.get("company"):
        row["companies"].add(str(record["company"]))
    if record.get("raw_job_title"):
        row["job_titles"].add(str(record["raw_job_title"]))
    if len(row["evidence"]) < 5:
        row["evidence"].append({
            "evidence_id": f"{row['candidate_id']}_EV{len(row['evidence']) + 1:02d}",
            "jd_id": record.get("jd_id"),
            "year": record.get("year"),
            "job_title": record.get("raw_job_title"),
            "text": evidence_text[:350],
        })


def mine_candidates(
    input_path: Path,
    min_frequency: int,
    min_companies: int,
    max_records: int,
    overlays_path: Optional[Path] = None,
    skill_dict_path: Path = SKILL_DICT,
) -> List[Dict[str, Any]]:
    skill_data = read_json(skill_dict_path)
    known = known_skill_terms(skill_data)
    candidates: Dict[Tuple[str, str], Dict[str, Any]] = {}
    overlay_rows = list(read_jsonl(overlays_path)) if overlays_path and overlays_path.exists() else []
    overlay_jd_ids = {str(row.get("jd_id") or "") for row in overlay_rows}
    overlay_context: Dict[str, Dict[str, Any]] = {}
    for index, record in enumerate(read_jsonl(input_path), start=1):
        record_id = str(record.get("jd_id") or "")
        if record_id in overlay_jd_ids:
            overlay_context[record_id] = {
                "jd_id": record_id,
                "year": record.get("year"),
                "raw_job_title": record.get("raw_job_title"),
                "company": record.get("company"),
            }
        description = str(record.get("cleaned_description") or "")
        for match in TOKEN_RE.finditer(description):
            token = normalize_token(match.group(1))
            lower = token.lower()
            if (
                len(token) < 2 or lower in known or lower in STOPWORDS
                or token.isdigit() or lower.startswith(("http", "www"))
                or (token.islower() and len(token) <= 3)
            ):
                continue
            start = max(match.start() - 100, 0)
            end = min(match.end() + 100, len(description))
            add_evidence(candidates, "skill", token, record, description[start:end].strip())

        if record.get("job_is_pending"):
            title = normalize_title(str(record.get("raw_job_title") or ""))
            if 2 <= len(title) <= 80:
                add_evidence(candidates, "position", title, record, title)
        if max_records and index >= max_records:
            break

    for overlay in overlay_rows:
            pseudo_record = {
                "jd_id": overlay.get("jd_id"), "year": None,
                "raw_job_title": None, "company": None,
                **overlay_context.get(str(overlay.get("jd_id") or ""), {}),
            }
            for item in overlay.get("dictionary_candidates") or []:
                candidate_type = str(item.get("type") or "")
                # 先按模型建议标准名聚合，避免“智能体开发/Agent开发”等同义表述
                # 因原始写法不同而永远达不到跨企业频次阈值。
                term = str(item.get("suggested_standard_name") or item.get("raw_term") or "").strip()
                if candidate_type in {"skill", "position", "responsibility", "scenario"} and term:
                    add_evidence(candidates, candidate_type, term, pseudo_record, str(item.get("evidence") or ""))

    result = []
    for row in candidates.values():
        effective_min_frequency = (
            min(min_frequency, 2)
            if row["candidate_type"] in {"responsibility", "scenario"}
            else min_frequency
        )
        if row["frequency"] < effective_min_frequency or len(row["companies"]) < min_companies:
            continue
        result.append({
            **row,
            "years": sorted(year for year in row["years"] if year is not None),
            "company_count": len(row["companies"]),
            "job_title_count": len(row["job_titles"]),
            "companies": sorted(row["companies"])[:20],
            "job_titles": sorted(row["job_titles"])[:20],
        })
    return sorted(result, key=lambda row: (-row["frequency"], -row["company_count"], row["raw_term"]))


def select_candidate_mix(candidates: Sequence[Dict[str, Any]], limit: int) -> List[Dict[str, Any]]:
    """为四类字典保留审核配额，剩余名额再按全局排名补齐。"""
    if limit <= 0 or len(candidates) <= limit:
        return list(candidates)
    ratios = {"skill": 0.45, "position": 0.25, "responsibility": 0.20, "scenario": 0.10}
    selected: List[Dict[str, Any]] = []
    selected_ids: Set[str] = set()
    for candidate_type, ratio in ratios.items():
        quota = max(1, int(limit * ratio))
        typed = [row for row in candidates if row["candidate_type"] == candidate_type]
        for row in typed[:quota]:
            selected.append(row)
            selected_ids.add(str(row["candidate_id"]))
    for row in candidates:
        if len(selected) >= limit:
            break
        if str(row["candidate_id"]) not in selected_ids:
            selected.append(row)
            selected_ids.add(str(row["candidate_id"]))
    return selected[:limit]


def build_llm_tasks(
    candidates: Sequence[Dict[str, Any]],
    skill_dict_path: Path = SKILL_DICT,
    position_dict_path: Path = POSITION_DICT,
    responsibility_dict_path: Path = RESPONSIBILITY_DICT,
    scenario_dict_path: Path = SCENARIO_DICT,
) -> List[Dict[str, Any]]:
    skills = read_json(skill_dict_path)
    positions = read_json(position_dict_path)
    responsibilities = read_json(responsibility_dict_path)
    scenarios = read_json(scenario_dict_path)
    existing_names = {
        "skill": sorted(skills.get("skills", {})),
        "position": sorted(positions.get("position_standard", {})),
        "responsibility": sorted(
            str(item.get("standard_name")) for item in responsibilities.get("responsibility_taxonomy", [])
        ),
        "scenario": sorted(str(item.get("standard_name")) for item in scenarios.get("scenario_dictionary", [])),
    }
    return [{
        "task_id": row["candidate_id"],
        "candidate_type": row["candidate_type"],
        "raw_term": row["raw_term"],
        "frequency": row["frequency"],
        "company_count": row["company_count"],
        "years": row["years"],
        "evidence": row["evidence"],
        "existing_standard_names": existing_names.get(row["candidate_type"], []),
        "allowed_skill_categories": skills.get("skill_categories", []),
        "allowed_skill_layers": skills.get("skill_layers", []),
        "output_schema": {
            "task_id": "string",
            "decision": "add|merge_alias|reject|observe",
            "suggested_standard_name": "string",
            "category": "string|null",
            "layer": "string|null",
            "aliases": ["string"],
            "definition": "string",
            "reason": "string",
            "confidence": "0-1",
            "evidence_ids": ["必须来自输入evidence_id"],
        },
    } for row in candidates]


def validate_decision(task: Dict[str, Any], result: Dict[str, Any]) -> Dict[str, Any]:
    allowed_ids = {str(item["evidence_id"]) for item in task.get("evidence") or []}
    cited = {str(value) for value in result.get("evidence_ids") or []}
    decision = str(result.get("decision") or "observe")
    errors = []
    if decision not in {"add", "merge_alias", "reject", "observe"}:
        errors.append("非法decision")
        decision = "observe"
    if decision in {"add", "merge_alias"} and not cited:
        errors.append("新增或合并必须引用证据")
        decision = "observe"
    if cited - allowed_ids:
        errors.append("引用了不存在的evidence_id")
        decision = "observe"
    standard = str(result.get("suggested_standard_name") or task["raw_term"]).strip()
    existing = set(task.get("existing_standard_names") or [])
    if decision == "merge_alias" and standard not in existing:
        errors.append("merge_alias必须指向已有标准词")
        decision = "observe"
    if decision == "add" and standard in existing:
        errors.append("建议标准词已存在，自动改为merge_alias")
        decision = "merge_alias"
    if decision == "add" and task.get("candidate_type") == "skill":
        if result.get("category") not in set(task.get("allowed_skill_categories") or []):
            errors.append("新增技能类别不在允许范围")
            decision = "observe"
        if result.get("layer") not in set(task.get("allowed_skill_layers") or []):
            errors.append("新增技能层级不在允许范围")
            decision = "observe"
    return {
        "candidate_id": task["task_id"],
        "candidate_type": task["candidate_type"],
        "raw_term": task["raw_term"],
        "frequency": task.get("frequency"),
        "company_count": task.get("company_count"),
        "years": task.get("years", []),
        "evidence_summary": [
            f"{item.get('evidence_id')} | {item.get('year')} | {item.get('job_title')} | {item.get('text')}"
            for item in (task.get("evidence") or [])
        ],
        "decision": decision,
        "suggested_standard_name": standard,
        "category": result.get("category"),
        "layer": result.get("layer"),
        "aliases": [str(value) for value in result.get("aliases") or []],
        "definition": str(result.get("definition") or ""),
        "reason": str(result.get("reason") or ""),
        "confidence": result.get("confidence"),
        "evidence_ids": sorted(cited & allowed_ids),
        "validation_errors": errors,
        "human_decision": "",
        "human_comment": "",
    }


def write_review_csv(path: Path, rows: Sequence[Dict[str, Any]]) -> None:
    fields = [
        "candidate_id", "candidate_type", "raw_term", "frequency", "company_count", "years",
        "evidence_summary", "decision", "suggested_standard_name",
        "category", "layer", "aliases", "definition", "reason", "confidence", "evidence_ids",
        "validation_errors", "human_decision", "human_comment",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({
                field: json.dumps(row.get(field), ensure_ascii=False) if isinstance(row.get(field), list) else row.get(field, "")
                for field in fields
            })


def parse_list_cell(value: str) -> List[str]:
    try:
        parsed = json.loads(value or "[]")
        return [str(item) for item in parsed] if isinstance(parsed, list) else []
    except json.JSONDecodeError:
        return [item.strip() for item in value.split(",") if item.strip()]


def apply_approved(
    review_path: Path,
    output_dir: Path,
    skill_dict_path: Path = SKILL_DICT,
    position_dict_path: Path = POSITION_DICT,
    responsibility_dict_path: Path = RESPONSIBILITY_DICT,
    scenario_dict_path: Path = SCENARIO_DICT,
) -> Dict[str, int]:
    skill_data = read_json(skill_dict_path)
    position_data = read_json(position_dict_path)
    responsibility_data = read_json(responsibility_dict_path)
    scenario_data = read_json(scenario_dict_path)
    counts = Counter()
    with review_path.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            publication_decision = str(
                row.get("publication_decision") or row.get("human_decision") or ""
            ).strip().lower()
            if publication_decision not in {"approve", "批准", "通过", "yes"}:
                continue
            candidate_type = str(row.get("candidate_type") or "")
            action = str(row.get("decision") or "")
            raw = str(row.get("raw_term") or "").strip()
            standard = str(row.get("suggested_standard_name") or raw).strip()
            aliases = sorted(set([raw] + parse_list_cell(str(row.get("aliases") or ""))))
            definition = str(row.get("definition") or row.get("human_comment") or "").strip()
            if candidate_type == "skill" and action == "add":
                skill_data.setdefault("skills", {}).setdefault(standard, {
                    "category": row.get("category") or "其他",
                    "layer": row.get("layer") or "tools",
                })
                skill_data.setdefault("skill_synonyms", {}).setdefault(standard, aliases)
                counts["skills_added"] += 1
            elif candidate_type == "skill" and action == "merge_alias" and standard in skill_data.get("skills", {}):
                current = set(skill_data.setdefault("skill_synonyms", {}).get(standard, []))
                skill_data["skill_synonyms"][standard] = sorted(current | set(aliases))
                counts["skill_aliases_merged"] += 1
            elif candidate_type == "position" and action == "add":
                position_data.setdefault("position_standard", {}).setdefault(standard, aliases)
                counts["positions_added"] += 1
            elif candidate_type == "position" and action == "merge_alias" and standard in position_data.get("position_standard", {}):
                current = set(position_data["position_standard"][standard])
                position_data["position_standard"][standard] = sorted(current | set(aliases))
                counts["position_aliases_merged"] += 1
            elif candidate_type == "responsibility":
                taxonomy = responsibility_data.setdefault("responsibility_taxonomy", [])
                current = next((item for item in taxonomy if item.get("standard_name") == standard), None)
                if action == "add" and current is None:
                    taxonomy.append({
                        "responsibility_id": f"RESP_{len(taxonomy) + 1:03d}",
                        "standard_name": standard,
                        "definition": definition,
                        "aliases": aliases,
                        "included_examples": [],
                        "excluded_examples": [],
                    })
                    counts["responsibilities_added"] += 1
                elif action == "merge_alias" and current is not None:
                    current["aliases"] = sorted(set(current.get("aliases", [])) | set(aliases))
                    counts["responsibility_aliases_merged"] += 1
            elif candidate_type == "scenario":
                dictionary = scenario_data.setdefault("scenario_dictionary", [])
                current = next((item for item in dictionary if item.get("standard_name") == standard), None)
                if action == "add" and current is None:
                    dictionary.append({
                        "scenario_id": f"SCENE_{len(dictionary) + 1:03d}",
                        "standard_name": standard,
                        "aliases": aliases,
                        "definition": definition,
                        "evidence_examples": [],
                        "confidence": 1.0,
                    })
                    counts["scenarios_added"] += 1
                elif action == "merge_alias" and current is not None:
                    current["aliases"] = sorted(set(current.get("aliases", [])) | set(aliases))
                    counts["scenario_aliases_merged"] += 1
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "skill_dict.reviewed.json").write_text(json.dumps(skill_data, ensure_ascii=False, indent=2), encoding="utf-8")
    (output_dir / "position_dict.reviewed.json").write_text(json.dumps(position_data, ensure_ascii=False, indent=2), encoding="utf-8")
    (output_dir / "responsibility_dict.reviewed.json").write_text(
        json.dumps(responsibility_data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (output_dir / "scenario_dict.reviewed.json").write_text(
        json.dumps(scenario_data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return dict(counts)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="AI辅助、人工或双模型共识批准的版本化字典更新")
    parser.add_argument("--input", default=str(DEFAULT_INPUT))
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR))
    parser.add_argument("--llm-overlays", help="可选：低置信度LLM输出中的字典候选JSONL")
    parser.add_argument("--min-frequency", type=int, default=5)
    parser.add_argument("--min-companies", type=int, default=2)
    parser.add_argument("--max-records", type=int, default=0)
    parser.add_argument("--max-candidates", type=int, default=500)
    parser.add_argument("--budget-yuan", type=float, default=20.0)
    parser.add_argument("--config", default=str(DEFAULT_CONFIG))
    parser.add_argument("--skill-dict", default=str(SKILL_DICT))
    parser.add_argument("--position-dict", default=str(POSITION_DICT))
    parser.add_argument("--responsibility-dict", default=str(RESPONSIBILITY_DICT))
    parser.add_argument("--scenario-dict", default=str(SCENARIO_DICT))
    parser.add_argument("--execute", action="store_true", help="显式调用DeepSeek；默认只生成候选和任务")
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--apply-approved", help="读取人工已填写的审核CSV并生成新版字典，不覆盖正式字典")
    parser.add_argument("--reviewed-output-dir", help="新版字典输出目录")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    skill_dict_path = Path(args.skill_dict)
    position_dict_path = Path(args.position_dict)
    responsibility_dict_path = Path(args.responsibility_dict)
    scenario_dict_path = Path(args.scenario_dict)
    if args.apply_approved:
        reviewed_dir = Path(args.reviewed_output_dir or output_dir / "reviewed_dictionaries")
        counts = apply_approved(
            Path(args.apply_approved), reviewed_dir,
            skill_dict_path, position_dict_path, responsibility_dict_path, scenario_dict_path,
        )
        print(json.dumps({"applied": counts, "output_dir": str(reviewed_dir)}, ensure_ascii=False, indent=2))
        return

    all_candidates = mine_candidates(
        Path(args.input), args.min_frequency, args.min_companies, args.max_records,
        Path(args.llm_overlays) if args.llm_overlays else None,
        skill_dict_path,
    )
    candidates = select_candidate_mix(all_candidates, args.max_candidates)
    (output_dir / "dictionary_candidates.json").write_text(json.dumps(candidates, ensure_ascii=False, indent=2), encoding="utf-8")
    tasks = build_llm_tasks(
        candidates, skill_dict_path, position_dict_path,
        responsibility_dict_path, scenario_dict_path,
    )
    (output_dir / "llm_dictionary_tasks.json").write_text(json.dumps(tasks, ensure_ascii=False, indent=2), encoding="utf-8")
    config = DeepSeekConfig.load(Path(args.config))
    batch = run_cached_tasks(
        client=DeepSeekJsonClient(config), system_prompt=SYSTEM_PROMPT, tasks=tasks,
        cache_path=output_dir / "deepseek_dictionary_cache.jsonl",
        execute=args.execute, max_tasks=args.max_candidates,
        budget_cny=args.budget_yuan, expected_output_tokens=400,
        concurrency=args.concurrency,
    )
    task_lookup = {task["task_id"]: task for task in tasks}
    decisions = []
    if args.execute:
        for row in batch["results"]:
            if row.get("result") and not row.get("error"):
                task_id = str(row.get("task_id") or row["result"].get("task_id") or "")
                if task_id in task_lookup:
                    decisions.append(validate_decision(task_lookup[task_id], row["result"]))
    else:
        decisions = [{
            "candidate_id": row["candidate_id"], "candidate_type": row["candidate_type"],
            "raw_term": row["raw_term"], "frequency": row["frequency"],
            "company_count": row["company_count"], "years": row["years"],
            "evidence_summary": [
                f"{item.get('evidence_id')} | {item.get('year')} | {item.get('job_title')} | {item.get('text')}"
                for item in row.get("evidence", [])
            ],
            "decision": "observe", "suggested_standard_name": row["raw_term"],
            "category": "", "layer": "", "aliases": [], "definition": "", "reason": "等待DeepSeek或人工审核",
            "confidence": "", "evidence_ids": [], "validation_errors": [],
            "human_decision": "", "human_comment": "",
        } for row in candidates]
    write_review_csv(output_dir / "dictionary_human_review.csv", decisions)
    report = {k: v for k, v in batch.items() if k != "results"}
    report.update({"candidate_count": len(candidates), "review_row_count": len(decisions), "model": config.model})
    (output_dir / "run_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
