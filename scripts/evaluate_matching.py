"""Evaluate job matching against manually labelled resume-to-JD relevance data.

Input JSONL format (one object per line):
{
  "resume": { ... ResumeData fields ... },
  "target_role": "后端开发工程师",
  "relevant_evidence_ids": ["jd_xxx", "jd_yyy"]
}

The script reports Top-K hit rate and binary nDCG@K. It deliberately requires
at least 100 labelled samples by default, matching the Phase 3 milestone.
"""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
from typing import Any

from app.models import ResumeData


def ndcg_at_k(returned_ids: list[str], relevant_ids: set[str], k: int) -> float:
    """Calculate binary nDCG@K for a single labelled matching query."""
    if not relevant_ids:
        return 0.0
    dcg = sum(
        1.0 / math.log2(rank + 2)
        for rank, evidence_id in enumerate(returned_ids[:k])
        if evidence_id in relevant_ids
    )
    ideal_length = min(k, len(relevant_ids))
    ideal_dcg = sum(1.0 / math.log2(rank + 2) for rank in range(ideal_length))
    return dcg / ideal_dcg if ideal_dcg else 0.0


def evaluate_cases(matcher: Any, cases: list[dict[str, Any]], top_k: int) -> dict[str, float]:
    """Run matching and aggregate the milestone's Top-K and nDCG metrics."""
    hits = 0
    ndcgs: list[float] = []
    for case in cases:
        resume = ResumeData.model_validate(case["resume"])
        relevant_ids = set(case["relevant_evidence_ids"])
        result = matcher.match(
            resume,
            top_k=top_k,
            target_role=case.get("target_role") or None,
        )
        returned_ids = [item.evidence_id for item in result.matches]
        hits += bool(set(returned_ids) & relevant_ids)
        ndcgs.append(ndcg_at_k(returned_ids, relevant_ids, top_k))
    count = len(cases)
    return {
        "sample_count": float(count),
        f"top_{top_k}_hit_rate": hits / count if count else 0.0,
        f"ndcg_at_{top_k}": sum(ndcgs) / count if count else 0.0,
    }


def load_cases(path: Path) -> list[dict[str, Any]]:
    """Validate JSONL labels before any expensive model or retrieval work."""
    cases: list[dict[str, Any]] = []
    with path.open(encoding="utf-8") as handle:
        for line_number, line in enumerate(handle, start=1):
            if not line.strip():
                continue
            item = json.loads(line)
            if not isinstance(item.get("resume"), dict):
                raise ValueError(f"Line {line_number}: resume must be an object")
            if not item.get("relevant_evidence_ids"):
                raise ValueError(f"Line {line_number}: relevant_evidence_ids is required")
            if not isinstance(item["relevant_evidence_ids"], list):
                raise ValueError(f"Line {line_number}: relevant_evidence_ids must be a list")
            cases.append(item)
    return cases


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate Phase 3 JD matching.")
    parser.add_argument("labels", type=Path, help="JSONL file containing manually labelled cases")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--min-samples", type=int, default=100)
    parser.add_argument("--use-llm", action="store_true", help="Include cloud LLM reranking")
    args = parser.parse_args()

    if args.top_k < 1:
        parser.error("--top-k must be at least 1")
    cases = load_cases(args.labels)
    if len(cases) < args.min_samples:
        print(
            f"INSUFFICIENT_LABELS: {len(cases)} labelled cases found; "
            f"Phase 3 requires at least {args.min_samples}."
        )
        return 2

    from app.config import settings
    from app.services.matcher import JobMatcher
    from rag.evidence_store import EvidenceStore

    store = EvidenceStore.from_jsonl(settings.rag_jobs_jsonl, use_reranker=False)
    metrics = evaluate_cases(JobMatcher(store, use_llm=args.use_llm), cases, args.top_k)
    print(json.dumps(metrics, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
