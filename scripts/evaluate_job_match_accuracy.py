"""Evaluate cached resume-to-job matches with normalized rank-weighted relevance."""

from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timezone
from hashlib import sha256
import json
import math
from pathlib import Path
import re
import unicodedata
from typing import Any


PROJECT_ROOT = Path(__file__).resolve().parent.parent
EVALUATION_ROOT = PROJECT_ROOT / "data/evaluation/llm_gen"
DEFAULT_INDEX = EVALUATION_ROOT / "top207岗位简历索引.json"
DEFAULT_SAMPLES = EVALUATION_ROOT / "top207岗位抽样清单.json"
DEFAULT_RELEVANCE = EVALUATION_ROOT / "job_match_relevance.json"
DEFAULT_POSITION_ALIASES = EVALUATION_ROOT / "position_aliases.json"
DEFAULT_CACHE_ROOT = PROJECT_ROOT / "data/resume_cache"
DEFAULT_OUTPUT = EVALUATION_ROOT / "job_match_accuracy_report.json"
DEFAULT_MARKDOWN_OUTPUT = EVALUATION_ROOT / "job_match_accuracy_report.md"


def normalized_name(value: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(value))).casefold()


def alias_lookup_key(value: str) -> str:
    """Normalize presentation-only separators for explicit alias lookup."""
    normalized = unicodedata.normalize("NFKC", str(value)).casefold()
    return re.sub(r"[\s_./\\-]+", "", normalized)


def load_json(path: Path) -> dict[str, Any]:
    value = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(value, dict):
        raise ValueError(f"JSON 顶层必须为对象：{path}")
    return value


class PositionCanonicalizer:
    """Resolve only curated same-position aliases to a stable canonical name."""

    def __init__(self, aliases: dict[str, str]) -> None:
        self._aliases: dict[str, str] = {}
        for alias, canonical in aliases.items():
            if not isinstance(alias, str) or not isinstance(canonical, str):
                continue
            alias = alias.strip()
            canonical = canonical.strip()
            if not alias or not canonical:
                continue
            key = alias_lookup_key(alias)
            existing = self._aliases.get(key)
            if existing is not None and existing != canonical:
                raise ValueError(f"Ambiguous position alias: {alias}")
            self._aliases[key] = canonical
            self._aliases.setdefault(alias_lookup_key(canonical), canonical)

    @classmethod
    def from_file(cls, path: Path) -> "PositionCanonicalizer":
        if not path.is_file():
            return cls({})
        payload = load_json(path)
        aliases = payload.get("aliases", {})
        if not isinstance(aliases, dict):
            raise ValueError("position aliases must contain an aliases object")
        return cls(aliases)

    def canonicalize(self, value: str) -> str:
        display_name = str(value).strip()
        return self._aliases.get(alias_lookup_key(display_name), display_name)




def content_cache_id(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def load_sample_position_map(path: Path) -> dict[str, str]:
    payload = load_json(path)
    mapping: dict[str, str] = {}
    for position in payload.get("positions", []):
        canonical = str(position.get("canonical_position", "")).strip()
        for sample_id in position.get("sample_ids", []):
            if isinstance(sample_id, str) and canonical:
                mapping[sample_id] = canonical
    return mapping


def load_relevance(
    path: Path,
    canonicalizer: PositionCanonicalizer,
) -> dict[str, dict[str, float]]:
    payload = load_json(path)
    annotations = payload.get("annotations", {})
    if not isinstance(annotations, dict):
        raise ValueError("relevance annotations 必须是对象")
    result: dict[str, dict[str, float]] = {}
    for expected, related in annotations.items():
        if not isinstance(related, dict):
            continue
        normalized_related: dict[str, float] = {}
        for position, value in related.items():
            try:
                canonical_position = canonicalizer.canonicalize(position)
                normalized_related[normalized_name(canonical_position)] = min(
                    1.0, max(0.0, float(value))
                )
            except (TypeError, ValueError):
                continue
        canonical_expected = canonicalizer.canonicalize(expected)
        result[normalized_name(canonical_expected)] = normalized_related
    return result


def select_match_result(cache_dir: Path, top_k: int) -> tuple[dict[str, Any] | None, str | None]:
    """Select the latest non-targeted cached result with the requested Top-K."""
    stage_dir = cache_dir / "job_match"
    candidates: list[tuple[str, Path, dict[str, Any]]] = []
    for path in stage_dir.glob("*.json") if stage_dir.is_dir() else ():
        try:
            payload = load_json(path)
        except (OSError, ValueError, json.JSONDecodeError):
            continue
        context = payload.get("context", {})
        if not isinstance(context, dict):
            continue
        if int(context.get("top_k", 0) or 0) != top_k:
            continue
        if str(context.get("target_role", "")).strip():
            continue
        result = payload.get("result")
        if isinstance(result, dict):
            candidates.append((str(payload.get("generated_at", "")), path, result))
    if not candidates:
        return None, None
    _, path, result = max(candidates, key=lambda item: item[0])
    return result, path.name


def relevance_of(
    expected_position: str,
    candidate_position: str,
    annotations: dict[str, dict[str, float]],
    canonicalizer: PositionCanonicalizer,
) -> float:
    expected_position = canonicalizer.canonicalize(expected_position)
    candidate_position = canonicalizer.canonicalize(candidate_position)
    if normalized_name(expected_position) == normalized_name(candidate_position):
        return 1.0
    return annotations.get(normalized_name(expected_position), {}).get(
        normalized_name(candidate_position), 0.0
    )


def rank_weight(rank: int) -> float:
    return 1.0 / math.log2(rank + 1)


def score_result(
    expected_position: str,
    matches: list[dict[str, Any]],
    sample_position_map: dict[str, str],
    annotations: dict[str, dict[str, float]],
    top_k: int,
    canonicalizer: PositionCanonicalizer,
) -> dict[str, Any]:
    """Score the returned Top-K JDs using normalized rank weights only."""
    ranked_matches: list[dict[str, Any]] = []
    unique_positions: list[dict[str, Any]] = []
    seen_positions: set[str] = set()
    unmapped_evidence_ids: list[str] = []
    for jd_rank, match in enumerate(matches[:top_k], start=1):
        if not isinstance(match, dict):
            continue
        evidence_id = str(match.get("evidence_id", ""))
        position = sample_position_map.get(evidence_id)
        score = match.get("match_score", {})
        overall = score.get("overall", 0.0) if isinstance(score, dict) else 0.0
        if not position:
            unmapped_evidence_ids.append(evidence_id)
            ranked_matches.append(
                {
                    "rank": jd_rank,
                    "canonical_position": None,
                    "evidence_id": evidence_id,
                    "jd_title": str(match.get("title", "")),
                    "overall_score": overall,
                    "relevance": 0.0,
                }
            )
            continue
        relevance = relevance_of(expected_position, position, annotations, canonicalizer)
        ranked_matches.append(
            {
                "rank": jd_rank,
                "canonical_position": position,
                "evidence_id": evidence_id,
                "jd_title": str(match.get("title", "")),
                "overall_score": overall,
                "relevance": relevance,
            }
        )
        position_key = normalized_name(canonicalizer.canonicalize(position))
        if position_key in seen_positions:
            continue
        seen_positions.add(position_key)
        unique_positions.append(
            {
                "rank": len(unique_positions) + 1,
                "source_jd_rank": jd_rank,
                "canonical_position": position,
                "evidence_id": evidence_id,
                "jd_title": str(match.get("title", "")),
                "overall_score": overall,
                "relevance": relevance,
            }
        )

    total_rank_weight = sum(rank_weight(int(item["rank"])) for item in ranked_matches)
    for item in ranked_matches:
        weight = rank_weight(int(item["rank"]))
        item["rank_weight"] = weight
        item["normalized_weight"] = weight / total_rank_weight if total_rank_weight else 0.0
        item["weighted_contribution"] = item["normalized_weight"] * float(item["relevance"])
    weighted_match_accuracy = 100.0 * sum(
        float(item["weighted_contribution"]) for item in ranked_matches
    )
    expected_key = normalized_name(canonicalizer.canonicalize(expected_position))
    expected_ranks = [
        int(item["rank"])
        for item in ranked_matches
        if item["canonical_position"]
        and normalized_name(canonicalizer.canonicalize(str(item["canonical_position"])))
        == expected_key
    ]
    strict_rank = expected_ranks[0] if expected_ranks else None
    # Continuous relevance of the first result.  This preserves the graded
    # relevance signal (exact=1.0, same family=0.9, adjacent=0.5) without
    # introducing a separate best-of-K metric.
    top1_relevance = float(ranked_matches[0]["relevance"]) if ranked_matches else 0.0
    return {
        "weighted_match_accuracy_at_k": round(weighted_match_accuracy, 2),
        "similarity_weighted_top1": round(100.0 * top1_relevance, 2),
        "exact_match_rank": strict_rank,
        "ranked_matches": ranked_matches,
        "unique_positions": unique_positions,
        "unmapped_evidence_ids": [item for item in unmapped_evidence_ids if item],
    }


def render_markdown(report: dict[str, Any]) -> str:
    summary = report["summary"]
    lines = [
        "# 人岗匹配准确度评测报告",
        "",
        "## 指标",
        "",
        "单份简历使用岗位去重后的 Top-K，按 `1/log2(rank + 1)` 排名权重和人工可接受度计算归一化加权匹配度。",
        "预期岗位得 1.0，相近岗位得分由 `job_match_relevance.json` 人工维护；未标注岗位按 0 处理。",
        "",
        "## 汇总",
        "",
        f"- 计划评测简历：{summary['eligible_resumes']}；实际有可用匹配结果：{summary['evaluated_resumes']}；覆盖率：{summary['coverage_rate']:.2%}。",
        f"- Macro Weighted Match Accuracy@{report['top_k']}：{summary['macro_weighted_match_accuracy']:.2f}。",
        f"- Similarity-weighted Top-1：{summary['similarity_weighted_top1']:.2f}。",
        "",
        "## 明细",
        "",
        "| 简历 | 预期岗位 | 加权匹配度 | 相似度 Top-1 | 精确岗位排名 | 状态 |",
        "| --- | --- | ---: | ---: | ---: | ---: | --- |",
    ]
    for item in report["results"]:
        lines.append(
            f"| {item['resume_path']} | {item['expected_position']} | "
            f"{item.get('weighted_match_accuracy_at_k', 0.0):.2f} | "
            f"{item.get('similarity_weighted_top1', 0.0):.2f} | "
            f"{item.get('exact_match_rank') or '-'} | {item['status']} |"
        )
    lines.append("")
    return "\n".join(lines)


def build_table_rows(results: list[dict[str, Any]], top_k: int) -> list[dict[str, Any]]:
    """Reduce detailed per-JD records to a stable, human-readable matrix."""
    rows: list[dict[str, Any]] = []
    for item in results:
        cells: list[dict[str, Any]] = []
        ranked_matches = item.get("ranked_matches", [])
        by_rank = {
            int(match["rank"]): match
            for match in ranked_matches
            if isinstance(match, dict) and isinstance(match.get("rank"), int)
        }
        for rank in range(1, top_k + 1):
            match = by_rank.get(rank)
            cells.append(
                {
                    "rank": rank,
                    "position": match.get("canonical_position") if match else None,
                    "relevance": match.get("relevance") if match else None,
                }
            )
        rows.append(
            {
                "expected_position": item["expected_position"],
                "status": item["status"],
                "ranked_positions": cells,
                "match_accuracy_at_k": item.get("weighted_match_accuracy_at_k"),
                "similarity_weighted_top1": item.get("similarity_weighted_top1"),
                "exact_match_rank": item.get("exact_match_rank"),
            }
        )
    return rows


def render_markdown(report: dict[str, Any]) -> str:
    """Backward-compatible alias for the current markdown renderer."""
    return render_accuracy_markdown(report)


def render_accuracy_markdown(report: dict[str, Any]) -> str:
    """Render the compact role-by-ranked-position evaluation matrix."""
    summary = report["summary"]
    lines = [
        "# 岗位匹配准确率报告",
        "",
        "## 计算口径",
        "",
        "```text",
        "Accuracy@K = 100 * sum((w_i / sum_j(w_j)) * g_i)",
        "w_i = 1 / log2(i + 1)",
        "```",
        "",
        "每个单元格为 `规范岗位 [g=岗位相近性]`。原始 Top-10 中重复出现的"
        "规范岗位仍按其实际名次保留，并分别参与准确率计算。",
        "",
        "## 总体结果",
        "",
        f"- 可评测岗位：{summary['eligible_resumes']}",
        f"- 已评测岗位：{summary['evaluated_resumes']}",
        f"- 覆盖率：{summary['coverage_rate']:.2%}",
        f"- 整体 Match Accuracy@{report['top_k']}："
        f"{summary['macro_weighted_match_accuracy']:.2f}",
        "",
        "## 岗位匹配矩阵",
        "",
        "| 预期规范岗位 | "
        + " | ".join(f"第 {rank} 位" for rank in range(1, report["top_k"] + 1))
        + " | 单岗位准确率 | 严格命中首位 | 状态 |",
        "| --- | " + " | ".join("---" for _ in range(report["top_k"]))
        + " | ---: | ---: | --- |",
    ]
    for item in report["rows"]:
        cells = []
        for match in item["ranked_positions"]:
            position = match["position"]
            relevance = match["relevance"]
            cells.append(
                f"{position} [g={float(relevance):.1f}]"
                if position is not None and relevance is not None
                else "-"
            )
        lines.append(
            f"| {item['expected_position']} | "
            + " | ".join(cells)
            + f" | {item.get('match_accuracy_at_k') or 0.0:.2f} | "
            + f"{item.get('strict_first_rank') or '-'} | {item['status']} |"
        )
    lines.extend(
        [
            "",
            "## 整体准确度",
            "",
            f"**整体 Match Accuracy@{report['top_k']}："
            f"{summary['macro_weighted_match_accuracy']:.2f}**",
            "",
            f"Similarity-weighted Top-1：{summary['similarity_weighted_top1']:.2f}；"
            f"覆盖率：{summary['coverage_rate']:.2%}",
        ]
    )
    return "\n".join(lines)


def render_accuracy_markdown(report: dict[str, Any]) -> str:
    """Render the evaluation matrix with similarity-weighted diagnostics."""
    summary = report["summary"]
    top_k = report["top_k"]
    lines = [
        "# Job Match Accuracy Report",
        "",
        "## Metrics",
        "",
        "```text",
        "Match Accuracy@K = 100 * sum((w_i / sum_j(w_j)) * g_i)",
        "w_i = 1 / log2(i + 1)",
        "Similarity-weighted Top-1 = 100 * g_1",
        "```",
        "",
        "g is the manually reviewed job relevance: exact=1.0, same family=0.9, adjacent transferable=0.5, unannotated=0.",
        "",
        "## Summary",
        "",
        f"- Evaluated resumes: {summary['evaluated_resumes']}/{summary['eligible_resumes']}",
        f"- Coverage: {summary['coverage_rate']:.2%}",
        f"- Match Accuracy@{top_k}: {summary['macro_weighted_match_accuracy']:.2f}",
        f"- Similarity-weighted Top-1: {summary['similarity_weighted_top1']:.2f}",
        "",
        "## Matrix",
        "",
        "| Expected position | "
        + " | ".join(f"Rank {rank}" for rank in range(1, top_k + 1))
        + " | Match Accuracy@K | Similarity Top-1 | Exact rank | Status |",
        "| --- | " + " | ".join("---" for _ in range(top_k))
        + " | ---: | ---: | ---: | --- |",
    ]
    for item in report["rows"]:
        cells = []
        for match in item["ranked_positions"]:
            position = match["position"]
            relevance = match["relevance"]
            cells.append(
                f"{position} [g={float(relevance):.1f}]"
                if position is not None and relevance is not None
                else "-"
            )
        lines.append(
            f"| {item['expected_position']} | "
            + " | ".join(cells)
            + f" | {item.get('match_accuracy_at_k') or 0.0:.2f} | "
            + f"{item.get('similarity_weighted_top1') or 0.0:.2f} | "
            + f"{item.get('exact_match_rank') or '-'} | {item['status']} |"
        )
    lines.extend(
        [
            "",
            "## Overall",
            "",
            f"Match Accuracy@{top_k}: {summary['macro_weighted_match_accuracy']:.2f}",
            f"Similarity-weighted Top-1: {summary['similarity_weighted_top1']:.2f}",
        ]
    )
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--index", type=Path, default=DEFAULT_INDEX)
    parser.add_argument("--samples", type=Path, default=DEFAULT_SAMPLES)
    parser.add_argument("--relevance", type=Path, default=DEFAULT_RELEVANCE)
    parser.add_argument("--position-aliases", type=Path, default=DEFAULT_POSITION_ALIASES)
    parser.add_argument("--cache-root", type=Path, default=DEFAULT_CACHE_ROOT)
    parser.add_argument(
        "--resume-root",
        type=Path,
        default=EVALUATION_ROOT,
        help="Directory used to resolve resume_path entries in the index.",
    )
    parser.add_argument("--top-k", type=int, default=10)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--markdown-output", type=Path, default=DEFAULT_MARKDOWN_OUTPUT)
    args = parser.parse_args()
    if args.top_k < 1:
        raise ValueError("--top-k 必须为正整数")

    index = load_json(args.index)
    sample_position_map = load_sample_position_map(args.samples)
    canonicalizer = PositionCanonicalizer.from_file(args.position_aliases)
    annotations = load_relevance(args.relevance, canonicalizer)
    results: list[dict[str, Any]] = []
    for entry in index.get("positions", []):
        relative_resume_path = entry.get("resume_path")
        expected_position = str(entry.get("canonical_position", "")).strip()
        if not isinstance(relative_resume_path, str) or not relative_resume_path or not expected_position:
            continue
        resume_path = args.resume_root / relative_resume_path
        if not resume_path.is_file():
            results.append(
                {
                    "resume_path": relative_resume_path,
                    "expected_position": expected_position,
                    "status": "resume_missing",
                }
            )
            continue
        cache_id = content_cache_id(resume_path)
        match_result, result_file = select_match_result(
            args.cache_root / cache_id, args.top_k
        )
        if match_result is None:
            results.append(
                {
                    "resume_path": relative_resume_path,
                    "cache_id": cache_id,
                    "expected_position": expected_position,
                    "status": "match_result_missing",
                }
            )
            continue
        matches = match_result.get("matches", [])
        if not isinstance(matches, list):
            matches = []
        scored = score_result(
            expected_position,
            matches,
            sample_position_map,
            annotations,
            args.top_k,
            canonicalizer,
        )
        results.append(
            {
                "resume_path": relative_resume_path,
                "cache_id": cache_id,
                "expected_position": expected_position,
                "status": "evaluated",
                "match_result_file": result_file,
                **scored,
            }
        )

    evaluated = [item for item in results if item["status"] == "evaluated"]
    eligible = [item for item in results if item["status"] != "resume_missing"]
    summary = {
        "eligible_resumes": len(eligible),
        "evaluated_resumes": len(evaluated),
        "coverage_rate": len(evaluated) / len(eligible) if eligible else 0.0,
        "macro_weighted_match_accuracy": (
            sum(item["weighted_match_accuracy_at_k"] for item in evaluated) / len(evaluated)
            if evaluated
            else 0.0
        ),
        "similarity_weighted_top1": (
            sum(item["similarity_weighted_top1"] for item in evaluated) / len(evaluated)
            if evaluated
            else 0.0
        ),
    }
    report = {
        "schema_version": "2.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "top_k": args.top_k,
        "formula": "100 * sum((w_i / sum_j(w_j)) * g_i), where w_i = 1 / log2(i + 1)",
        "sources": {
            "resume_index": str(args.index),
            "sample_manifest": str(args.samples),
            "relevance_annotations": str(args.relevance),
            "position_aliases": str(args.position_aliases),
            "resume_cache_root": str(args.cache_root),
            "resume_root": str(args.resume_root),
        },
        "summary": summary,
        "columns": [
            "expected_position",
            *[f"rank_{rank}" for rank in range(1, args.top_k + 1)],
            "match_accuracy_at_k",
            "similarity_weighted_top1",
            "exact_match_rank",
            "status",
        ],
        "rows": build_table_rows(results, args.top_k),
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    args.markdown_output.write_text(render_accuracy_markdown(report), encoding="utf-8")
    print(
        f"Evaluated {summary['evaluated_resumes']}/{summary['eligible_resumes']} resumes; "
        f"Macro Match Accuracy@{args.top_k}={summary['macro_weighted_match_accuracy']:.2f}; "
        f"Similarity-weighted Top-1={summary['similarity_weighted_top1']:.2f}."
    )
    print(f"Wrote {args.output}.")
    print(f"Wrote {args.markdown_output}.")


if __name__ == "__main__":
    main()
