#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""历史遮罩回测：只用截止年份数据发现候选，再揭示未来年份验证。

该脚本不调用 LLM。它把“候选发现”和“未来验证”分成两个阶段，并在审计中明确
记录字典是否使用了截止年份之后的数据，避免把探索性回放误写成严格预测实验。
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import Counter
from dataclasses import asdict
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional, Sequence, Tuple


SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.discovery import new_job_discovery as discovery  # noqa: E402


DEFAULT_INPUT = (
    ROOT / "data" / "processed" / "cross_year_2022_2026_final"
    / "normalized_jds_2020_2026.jsonl"
)
DEFAULT_OUTPUT = ROOT / "outputs" / "evaluation" / "agent_mask_2024"
DEFAULT_DICTIONARY_MANIFEST = ROOT / "outputs" / "dictionary_bootstrap_2022_2026" / "final_manifest.json"

AGENT_TERM = re.compile(r"(?<![A-Za-z0-9])Agent(?![A-Za-z0-9])|智能体(?!验)", re.IGNORECASE)
LLM_CONTEXT = re.compile(
    r"AI\s*Agent|大模型|大语言模型|LLM|RAG|AIGC|生成式|LangChain|LangGraph|Dify|Coze|"
    r"CrewAI|AutoGen|Function\s*Calling|函数调用|工具调用|工作流|提示词|Prompt|向量数据库|知识库",
    re.IGNORECASE,
)
ROLE_TITLE_CONTEXT = re.compile(r"工程师|开发|研发|算法|架构|平台|产品|研究", re.IGNORECASE)
CONCEPT_SKILLS = {
    "agent", "llm", "rag", "langchain", "langgraph", "dify", "coze", "crewai", "autogen",
    "prompt engineering", "function calling",
}


def record_year(record: Dict[str, Any]) -> Optional[int]:
    try:
        return int(record.get("year"))
    except (TypeError, ValueError):
        return None


def iter_records(path: Path) -> Iterator[Dict[str, Any]]:
    if path.suffix.lower() == ".jsonl":
        with path.open("r", encoding="utf-8") as handle:
            for line_no, line in enumerate(handle, start=1):
                if not line.strip():
                    continue
                try:
                    yield json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ValueError(f"{path} 第 {line_no} 行不是合法 JSON") from exc
        return
    data = json.loads(path.read_text(encoding="utf-8"))
    rows = data.get("records") if isinstance(data, dict) else data
    if not isinstance(rows, list):
        raise ValueError("输入必须是 JSONL、JSON 数组或包含 records 的 JSON 对象")
    yield from rows


def record_text(record: Dict[str, Any]) -> str:
    return " ".join([
        str(record.get("raw_job_title") or ""),
        str(record.get("cleaned_description") or ""),
        " ".join(str(value) for value in record.get("unique_responsibility_names") or []),
    ])


def is_llm_agent_record(record: Dict[str, Any]) -> bool:
    """区分 LLM Agent 与游戏/强化学习等传统“智能体”概念。"""
    source = record_text(record)
    if not AGENT_TERM.search(source):
        return False
    return bool(LLM_CONTEXT.search(source))


def is_llm_agent_title(record: Dict[str, Any]) -> bool:
    title = str(record.get("raw_job_title") or "")
    return bool(
        AGENT_TERM.search(title)
        and ROLE_TITLE_CONTEXT.search(title)
        and LLM_CONTEXT.search(record_text(record))
    )


def load_masked_history(
    path: Path,
    detection_year: int,
) -> Tuple[List[Dict[str, Any]], Counter[int]]:
    history: List[Dict[str, Any]] = []
    totals: Counter[int] = Counter()
    for record in iter_records(path):
        year = record_year(record)
        if year is None:
            continue
        totals[year] += 1
        if year <= detection_year:
            history.append(record)
    return history, totals


def discover_candidates(
    history: Sequence[Dict[str, Any]],
    detection_year: int,
    config: discovery.DiscoveryConfig,
) -> List[Dict[str, Any]]:
    target = [record for record in history if record_year(record) == detection_year]
    if not target:
        raise ValueError(f"遮罩数据中不存在检测窗口 {detection_year}")
    skill_names, duty_names, scenario_names = discovery.build_vocab(history)
    weights = discovery.idf_weights(history)
    graph = discovery.build_year_graph(target, weights, skill_names, config)
    clusters = discovery.discover_year_clusters(detection_year, target, graph, config)
    prior = [record for record in history if (record_year(record) or 9999) < detection_year]
    clusters.extend(discovery.discover_emerging_seed_clusters(
        detection_year, target, prior, graph, clusters, skill_names, config,
    ))
    lookup = {str(record.get("jd_id")): record for record in history}
    candidates = []
    for index, cluster in enumerate(clusters, start=1):
        candidate, _ = discovery.evaluate_cluster(
            cluster, history, lookup, weights, skill_names, duty_names, scenario_names,
            detection_year, target, config, index,
        )
        candidates.append(candidate)
    candidates.sort(key=lambda row: (-float(row["overall_score"]), row["candidate_id"]))
    return candidates


def concept_relevance(candidate: Dict[str, Any]) -> Dict[str, Any]:
    skills = {
        str(value).strip().lower()
        for value in (candidate.get("required_skills") or []) + (candidate.get("bonus_skills") or [])
    }
    agent_skill = "agent" in skills
    supporting_skills = sorted(skills & (CONCEPT_SKILLS - {"agent"}))
    semantic_source = " ".join([
        str(candidate.get("tentative_name") or ""),
        " ".join(str(value) for value in candidate.get("aliases") or []),
        " ".join(str(value) for value in candidate.get("core_responsibilities") or []),
    ])
    semantic_signal = bool(AGENT_TERM.search(semantic_source) and LLM_CONTEXT.search(semantic_source))
    score = 0.55 * float(agent_skill) + 0.25 * min(len(supporting_skills) / 2.0, 1.0) + 0.20 * float(semantic_signal)
    return {
        "concept_relevance": round(score, 4),
        "agent_skill_present": agent_skill,
        "supporting_concept_skills": supporting_skills,
        "semantic_signal": semantic_signal,
        "is_concept_hit": score >= 0.55,
    }


def future_validation(
    input_path: Path,
    year_totals: Counter[int],
    detection_year: int,
    validation_end_year: int,
) -> List[Dict[str, Any]]:
    concept_counts: Counter[int] = Counter()
    title_counts: Counter[int] = Counter()
    for record in iter_records(input_path):
        year = record_year(record)
        if year is None or year > validation_end_year:
            continue
        concept_counts[year] += int(is_llm_agent_record(record))
        title_counts[year] += int(is_llm_agent_title(record))
    rows = []
    for year in sorted(year for year in year_totals if year <= validation_end_year):
        total = year_totals[year]
        concept_count = concept_counts[year]
        title_count = title_counts[year]
        rows.append({
            "year": year,
            "phase": "masked_detection" if year <= detection_year else "future_reveal",
            "jd_count": total,
            "llm_agent_context_jd_count": concept_count,
            "llm_agent_context_per_10000": round(concept_count / max(total, 1) * 10000, 4),
            "agent_role_title_count": title_count,
            "agent_role_title_per_10000": round(title_count / max(total, 1) * 10000, 4),
        })
    return rows


def dictionary_audit(path: Optional[Path], detection_year: int) -> Dict[str, Any]:
    if path is None or not path.exists():
        return {
            "manifest": "",
            "dictionary_years": [],
            "historical_dictionary_only": False,
            "issue": "未提供可验证的历史字典清单",
        }
    data = json.loads(path.read_text(encoding="utf-8"))
    years = sorted({int(value) for value in data.get("years", [])})
    future_years = sorted({int(value) for value in data.get("future_years_used", [])})
    future_used = bool(data.get("future_data_used")) or bool(future_years)
    historical = bool(years) and max(years) <= detection_year and not future_used
    return {
        "manifest": str(path.resolve()),
        "dictionary_years": years,
        "future_years_used": future_years,
        "future_data_used": future_used,
        "historical_dictionary_only": historical,
        "issue": "" if historical else "字典使用了检测窗口之后的数据，结果只能视为时间遮罩回放，不能宣称严格预测",
    }


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def write_csv(path: Path, rows: Sequence[Dict[str, Any]], fields: Sequence[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def run_backtest(
    input_path: Path,
    output_dir: Path,
    detection_year: int = 2024,
    validation_end_year: int = 2026,
    top_k: int = 5,
    dictionary_manifest: Optional[Path] = DEFAULT_DICTIONARY_MANIFEST,
    config: Optional[discovery.DiscoveryConfig] = None,
) -> Dict[str, Any]:
    config = config or discovery.DiscoveryConfig()
    history, totals = load_masked_history(input_path, detection_year)

    # 阶段 A：只能访问 detection_year 及以前的数据。
    candidates = discover_candidates(history, detection_year, config)
    candidate_rows = []
    hit_rank: Optional[int] = None
    explicit_cluster_rank: Optional[int] = None
    for rank, candidate in enumerate(candidates, start=1):
        relevance = concept_relevance(candidate)
        row = {**candidate, **relevance, "rank_by_overall": rank}
        candidate_rows.append(row)
        if hit_rank is None and relevance["is_concept_hit"]:
            hit_rank = rank
        if (
            explicit_cluster_rank is None
            and relevance["agent_skill_present"]
            and len(relevance["supporting_concept_skills"]) >= 2
        ):
            explicit_cluster_rank = rank

    # 阶段 B：候选已冻结后才统计未来采用情况。
    yearly_validation = future_validation(input_path, totals, detection_year, validation_end_year)
    audit = dictionary_audit(dictionary_manifest, detection_year)
    future_rows = [row for row in yearly_validation if row["phase"] == "future_reveal"]
    detection_row = next(row for row in yearly_validation if row["year"] == detection_year)
    first_future_title_year = next(
        (row["year"] for row in future_rows if row["agent_role_title_count"] > 0), None
    )
    peak_future_rate = max(
        (row["llm_agent_context_per_10000"] for row in future_rows), default=0.0
    )
    summary = {
        "experiment": "LLM Agent 工程师历史遮罩回测",
        "input_file": str(input_path.resolve()),
        "detection_year": detection_year,
        "validation_end_year": validation_end_year,
        "history_record_count": len(history),
        "future_record_count": sum(
            count for year, count in totals.items()
            if detection_year < year <= validation_end_year
        ),
        "candidate_count": len(candidate_rows),
        "hit_rank": hit_rank,
        f"hit_at_{top_k}": hit_rank is not None and hit_rank <= top_k,
        "explicit_agent_cluster_rank": explicit_cluster_rank,
        f"explicit_agent_cluster_hit_at_{top_k}": (
            explicit_cluster_rank is not None and explicit_cluster_rank <= top_k
        ),
        "lead_time_years": (
            first_future_title_year - detection_year if hit_rank is not None and first_future_title_year else None
        ),
        "detection_context_rate_per_10000": detection_row["llm_agent_context_per_10000"],
        "peak_future_context_rate_per_10000": peak_future_rate,
        "future_lift_vs_detection": round(
            peak_future_rate / max(detection_row["llm_agent_context_per_10000"], 1e-12), 4
        ),
        "llm_called": False,
        "dictionary_audit": audit,
        "validity_grade": "strict_historical_backtest" if audit["historical_dictionary_only"] else "time_masked_replay",
        "config": asdict(config),
        "interpretation": (
            "只有 validity_grade=strict_historical_backtest 时才可宣称严格历史预测；"
            "time_masked_replay 仅证明算法在遮罩计数下能否找到信号。"
        ),
    }

    output_dir.mkdir(parents=True, exist_ok=True)
    write_json(output_dir / "回测审计与指标.json", summary)
    write_json(output_dir / "检测窗口候选.json", candidate_rows)
    write_json(output_dir / "未来揭示验证.json", yearly_validation)
    write_csv(output_dir / "检测窗口候选.csv", candidate_rows, [
        "rank_by_overall", "candidate_id", "source_cluster_id", "tentative_name",
        "required_skills", "bonus_skills", "core_responsibilities", "overall_score",
        "classification", "nearest_existing_job", "sim_final", "concept_relevance",
        "agent_skill_present", "supporting_concept_skills", "semantic_signal", "is_concept_hit",
    ])
    write_csv(output_dir / "未来揭示验证.csv", yearly_validation, [
        "year", "phase", "jd_count", "llm_agent_context_jd_count",
        "llm_agent_context_per_10000", "agent_role_title_count", "agent_role_title_per_10000",
    ])
    return summary


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="新岗位发现历史遮罩回测（默认 LLM Agent，且不调用 LLM）")
    parser.add_argument("--input", default=str(DEFAULT_INPUT))
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT))
    parser.add_argument("--detection-year", type=int, default=2024)
    parser.add_argument("--validation-end-year", type=int, default=2026)
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--dictionary-manifest", default=str(DEFAULT_DICTIONARY_MANIFEST))
    parser.add_argument("--min-skill-df", type=int, default=2)
    parser.add_argument("--min-edge-cooccurrence", type=int, default=2)
    parser.add_argument("--min-cluster-support", type=int, default=2)
    parser.add_argument("--min-candidate-support", type=int, default=3)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    config = discovery.DiscoveryConfig(
        min_skill_df=args.min_skill_df,
        min_edge_cooccurrence=args.min_edge_cooccurrence,
        min_cluster_support=args.min_cluster_support,
        min_candidate_support=args.min_candidate_support,
    )
    summary = run_backtest(
        Path(args.input), Path(args.output_dir), args.detection_year,
        args.validation_end_year, args.top_k,
        Path(args.dictionary_manifest) if args.dictionary_manifest else None,
        config,
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
