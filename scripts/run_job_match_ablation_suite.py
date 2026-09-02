"""Run cached job-matching ablations through public retriever APIs only.

The Chroma database is accessed exclusively by ChromaRetriever.get_all_documents
and ChromaRetriever.get_relevant_documents. All later variants reuse the saved
dense recall, BM25 recall, ATS scores, and local ranking inputs.
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import subprocess
import sys
import time
from typing import Any, Iterable, Sequence

from langchain_core.documents import Document


PROJECT_ROOT = Path(__file__).resolve().parents[1]
TEST_ROOT = PROJECT_ROOT / "tests" / "job_match_accuracy_test"
DEFAULT_OUTPUT_ROOT = PROJECT_ROOT / "tests" / "job_match_accuracy_test_new"
DEFAULT_CACHE_DIR = DEFAULT_OUTPUT_ROOT / "消融实验缓存"
DEFAULT_CHROMA_DIR = Path("data") / "chroma_db"
RRF_K = 60
DEFAULT_TOP_K = 10
DEFAULT_RAW_DEPTH = 100
DEFAULT_FIELD_DEPTH = 20
DEFAULT_FUSED_DEPTH = 50
CACHE_SCHEMA_VERSION = "1.1"
ATS_CHECKPOINT_BATCH_SIZE = 25
WEIGHTED_FIELDS = {
    "target_role": 0.15,
    "technical_skills": 0.25,
    "work_experience": 0.25,
    "projects": 0.25,
    "summary": 0.05,
    "education": 0.03,
    "certifications": 0.02,
    "raw_text": 1.0,
}
ATS_WEIGHT = 0.58
RETRIEVAL_WEIGHT = 0.42

EXPERIMENT_DIRECTORIES = {
    "multi_field_equal_weight": "对照表——多字段检索但等权",
    "dense_only": "对照表——稠密向量单独检索",
    "bm25_only": "对照表——BM25单独检索",
    "ats_disabled": "对照表——关闭ATS",
    "candidate_depth": "对照表——不同候选深度",
}

if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))


def parse_depths(value: str) -> list[int]:
    try:
        depths = sorted({int(item.strip()) for item in value.split(",") if item.strip()})
    except ValueError as exc:
        raise argparse.ArgumentTypeError("depths must be comma-separated integers") from exc
    if not depths or any(depth < 1 for depth in depths):
        raise argparse.ArgumentTypeError("depths must be positive")
    return depths


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=TEST_ROOT)
    parser.add_argument("--index", type=Path, default=TEST_ROOT / "resume_index.json")
    parser.add_argument("--chroma-dir", type=Path, default=DEFAULT_CHROMA_DIR)
    parser.add_argument("--collection-name", default="text_memory")
    parser.add_argument("--output-root", type=Path, default=DEFAULT_OUTPUT_ROOT)
    parser.add_argument("--cache-dir", type=Path, default=DEFAULT_CACHE_DIR)
    parser.add_argument("--top-k", type=int, default=DEFAULT_TOP_K)
    parser.add_argument("--raw-depth", type=int, default=DEFAULT_RAW_DEPTH)
    parser.add_argument("--field-depths", type=parse_depths, default=[10, 20, 50, 100])
    parser.add_argument("--fused-depths", type=parse_depths, default=[50, 100])
    parser.add_argument("--limit", type=int, default=None)
    parser.add_argument("--retry-seconds", type=float, default=30.0)
    parser.add_argument("--max-retries", type=int, default=6)
    parser.add_argument("--force-cache", action="store_true")
    parser.add_argument("--skip-evaluation", action="store_true")
    return parser.parse_args()


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(path.suffix + ".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    temporary.replace(path)


def stable_digest(value: Any) -> str:
    payload = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def clean(value: Any) -> str:
    return " ".join(str(value or "").split()).strip()


def make_base_fingerprint(args: argparse.Namespace) -> dict[str, Any]:
    sqlite_path = args.chroma_dir.resolve() / "chroma.sqlite3"
    stat = sqlite_path.stat() if sqlite_path.is_file() else None
    return {
        "schema_version": CACHE_SCHEMA_VERSION,
        "chroma_dir": str(args.chroma_dir.resolve()),
        "collection_name": args.collection_name,
        "sqlite_size": stat.st_size if stat else None,
    }


def retriever_persist_directory(path: Path) -> str:
    resolved = path.resolve()
    try:
        return str(resolved.relative_to(PROJECT_ROOT))
    except ValueError:
        return str(resolved)


def load_resumes(root: Path, index_path: Path, limit: int | None) -> list[tuple[str, str, Any]]:
    from app.models import ResumeData

    payload = read_json(index_path)
    rows: list[tuple[str, str, Any]] = []
    for item in payload.get("positions", []):
        role = clean(item.get("canonical_position"))
        resume_path = str(item.get("resume_path", "")).replace("\\", "/")
        if not role or not resume_path:
            continue
        parsed_path = root / "parsed_resume_json" / f"{Path(resume_path).stem}.parsed_resume.json"
        if not parsed_path.is_file():
            raise FileNotFoundError(parsed_path)
        rows.append((role, resume_path, ResumeData.model_validate(read_json(parsed_path))))
    if limit is not None:
        if limit < 1:
            raise ValueError("--limit must be positive")
        rows = rows[:limit]
    if not rows:
        raise RuntimeError("No parsed resumes were selected")
    return rows


def cache_matches(path: Path, fingerprint: dict[str, Any], force: bool) -> dict[str, Any] | None:
    if force or not path.is_file():
        return None
    payload = read_json(path)
    return payload if payload.get("fingerprint") == fingerprint else None


def load_document_catalog(
    retriever: Any,
    path: Path,
    fingerprint: dict[str, Any],
    args: argparse.Namespace,
) -> dict[str, Document]:
    cached = cache_matches(path, fingerprint, args.force_cache)
    if cached is not None:
        return {
            identifier: Document(page_content=value["page_content"], metadata=value["metadata"])
            for identifier, value in cached["documents"].items()
        }

    for attempt in range(args.max_retries + 1):
        try:
            source_documents = retriever.get_all_documents()
            break
        except Exception as exc:
            if attempt >= args.max_retries:
                raise RuntimeError(
                    "ChromaRetriever.get_all_documents() failed after retries. "
                    "The HNSW index is not currently readable."
                ) from exc
            print(
                f"Document catalog query failed; retrying in {args.retry_seconds:.0f}s "
                f"({attempt + 1}/{args.max_retries}).",
                flush=True,
            )
            time.sleep(args.retry_seconds)
    documents: dict[str, Document] = {}
    for document in source_documents:
        identifier = clean(document.metadata.get("chunk_id"))
        if identifier:
            documents[identifier] = document
    if not documents:
        raise RuntimeError("ChromaRetriever.get_all_documents() returned no chunk_id documents")
    write_json(path, {
        "fingerprint": fingerprint,
        "documents": {
            identifier: {"page_content": document.page_content, "metadata": document.metadata}
            for identifier, document in documents.items()
        },
    })
    return documents


def build_queries(resumes: Sequence[tuple[str, str, Any]]) -> tuple[dict[str, dict[str, str]], dict[str, str]]:
    from app.services.matcher import JobMatcher

    query_keys: dict[str, dict[str, str]] = {}
    queries: dict[str, str] = {}
    for role, _resume_path, resume in resumes:
        query_keys[role] = {}
        for field, (query, _weight) in JobMatcher._build_retrieval_queries(resume, None).items():
            key = stable_digest({"field": field, "query": query})
            queries[key] = query
            query_keys[role][field] = key
    if not queries:
        raise RuntimeError("Selected resumes produced no retrieval queries")
    return query_keys, queries


def load_dense_recall(
    retriever: Any,
    queries: dict[str, str],
    depth: int,
    path: Path,
    fingerprint: dict[str, Any],
    args: argparse.Namespace,
) -> dict[str, list[dict[str, Any]]]:
    cached = cache_matches(path, fingerprint, args.force_cache)
    results: dict[str, list[dict[str, Any]]] = cached.get("results", {}) if cached else {}
    for index, (query_key, query) in enumerate(queries.items(), start=1):
        if query_key in results:
            continue
        for attempt in range(args.max_retries + 1):
            try:
                matches = retriever.get_relevant_documents(query, k=depth)
                results[query_key] = [
                    {
                        "id": clean(document.metadata.get("chunk_id")),
                        "distance": float(distance),
                    }
                    for document, distance in matches
                    if clean(document.metadata.get("chunk_id"))
                ]
                break
            except Exception as exc:
                if attempt >= args.max_retries:
                    raise RuntimeError(
                        "ChromaRetriever.get_relevant_documents() failed after retries. "
                        "The HNSW index is not currently readable."
                    ) from exc
                print(
                    f"Dense query {index}/{len(queries)} failed; retrying in "
                    f"{args.retry_seconds:.0f}s ({attempt + 1}/{args.max_retries}).",
                    flush=True,
                )
                time.sleep(args.retry_seconds)
        write_json(path, {"fingerprint": fingerprint, "results": results})
        print(f"Dense cache: {len(results)}/{len(queries)}", flush=True)
    return results


def load_bm25_recall(
    documents: dict[str, Document],
    queries: dict[str, str],
    depth: int,
    path: Path,
    fingerprint: dict[str, Any],
    force: bool,
) -> dict[str, list[str]]:
    from retriever.BM25_retriever import BM25RetrieverWrapper

    cached = cache_matches(path, fingerprint, force)
    results: dict[str, list[str]] = cached.get("results", {}) if cached else {}
    if all(query_key in results for query_key in queries):
        return results
    bm25 = BM25RetrieverWrapper(list(documents.values()), k=depth)
    for index, (query_key, query) in enumerate(queries.items(), start=1):
        if query_key in results:
            continue
        identifiers: list[str] = []
        seen: set[str] = set()
        for document in bm25.retrieve(query, k=depth):
            identifier = clean(document.metadata.get("chunk_id"))
            if identifier and identifier not in seen:
                seen.add(identifier)
                identifiers.append(identifier)
        results[query_key] = identifiers
        write_json(path, {"fingerprint": fingerprint, "results": results})
        print(f"BM25 cache: {index}/{len(queries)}", flush=True)
    return results


def records_from_documents(documents: dict[str, Document]) -> dict[str, Any]:
    from rag.models import JobRecord

    return {
        identifier: JobRecord.from_document(document.metadata, document.page_content)
        for identifier, document in documents.items()
    }


def filter_preferences(
    ranked_ids: Sequence[str],
    records: dict[str, Any],
    resume: Any,
) -> list[str]:
    from app.services.job_preference_filter import matches_job_preferences

    return [
        identifier
        for identifier in ranked_ids
        if identifier in records and matches_job_preferences(records[identifier], resume.job_preferences)
    ]


def merge_hybrid_ids(dense_items: Sequence[dict[str, Any]], bm25_ids: Sequence[str]) -> list[str]:
    scores: defaultdict[str, float] = defaultdict(float)
    first_seen: dict[str, int] = {}
    for rank, item in enumerate(dense_items, start=1):
        identifier = str(item["id"])
        if identifier:
            scores[identifier] += 1.0 / (RRF_K + rank)
            first_seen.setdefault(identifier, len(first_seen))
    for rank, identifier in enumerate(bm25_ids, start=1):
        if identifier:
            scores[identifier] += 1.0 / (RRF_K + rank)
            first_seen.setdefault(identifier, len(first_seen))
    return sorted(scores, key=lambda identifier: (-scores[identifier], first_seen[identifier]))


def field_candidates(
    backend: str,
    dense_items: Sequence[dict[str, Any]],
    bm25_ids: Sequence[str],
) -> list[str]:
    if backend == "dense":
        return [str(item["id"]) for item in dense_items if str(item["id"])]
    if backend == "bm25":
        return [identifier for identifier in bm25_ids if identifier]
    return merge_hybrid_ids(dense_items, bm25_ids)[:max(len(dense_items), len(bm25_ids))]


def fuse_fields(
    field_results: dict[str, Sequence[str]],
    field_weights: dict[str, float],
    limit: int,
) -> list[tuple[str, float]]:
    populated = [field for field, identifiers in field_results.items() if identifiers]
    total_weight = sum(field_weights.get(field, 0.0) for field in populated)
    if total_weight <= 0:
        return []
    scores: defaultdict[str, float] = defaultdict(float)
    for field in populated:
        weight = field_weights[field] / total_weight
        seen: set[str] = set()
        for rank, identifier in enumerate(field_results[field], start=1):
            if identifier in seen:
                continue
            seen.add(identifier)
            scores[identifier] += weight / (RRF_K + rank)
    ordered = sorted(scores, key=lambda identifier: (-scores[identifier], identifier))
    return [(identifier, scores[identifier]) for identifier in ordered[:limit]]


def load_cached_ats_scores(
    records: dict[str, Any],
    path: Path,
    fingerprint: dict[str, Any],
    force: bool,
) -> dict[str, dict[str, dict[str, Any]]]:
    cached = cache_matches(path, fingerprint, force)
    return cached.get("scores", {}) if cached else {}


def ensure_ats_scores(
    role: str,
    resume: Any,
    identifiers: Sequence[str],
    records: dict[str, Any],
    scores: dict[str, dict[str, dict[str, Any]]],
    path: Path,
    fingerprint: dict[str, Any],
) -> None:
    from app.services.ats_scorer import compute_ats_score

    role_scores = scores.setdefault(role, {})
    pending = [identifier for identifier in identifiers if identifier not in role_scores]
    if not pending:
        return
    for index, identifier in enumerate(pending, start=1):
        role_scores[identifier] = compute_ats_score(resume, records[identifier])
        if index % ATS_CHECKPOINT_BATCH_SIZE == 0:
            write_json(path, {"fingerprint": fingerprint, "scores": scores})
    write_json(path, {"fingerprint": fingerprint, "scores": scores})
    print(f"ATS cache: {role} +{len(pending)} (total={len(role_scores)})", flush=True)


def configuration_fingerprint(
    cache_fingerprint: dict[str, Any],
    name: str,
    top_k: int,
    field_depth: int,
    fused_depth: int,
    backend: str,
    equal_weights: bool,
    ats_enabled: bool,
) -> str:
    return stable_digest({
        "cache_fingerprint": cache_fingerprint,
        "name": name,
        "top_k": top_k,
        "field_depth": field_depth,
        "fused_depth": fused_depth,
        "backend": backend,
        "equal_weights": equal_weights,
        "ats_enabled": ats_enabled,
    })


def has_completed_match(
    path: Path,
    fingerprint: str,
    role: str,
    resume_path: str,
) -> bool:
    if not path.is_file():
        return False
    try:
        payload = read_json(path)
    except (OSError, ValueError, json.JSONDecodeError):
        return False
    context = payload.get("context", {})
    return (
        payload.get("expected_position") == role
        and payload.get("resume_path") == resume_path
        and isinstance(payload.get("result"), dict)
        and context.get("configuration_fingerprint") == fingerprint
    )


def load_configuration_checkpoint(path: Path, fingerprint: str) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        payload = read_json(path)
    except (OSError, ValueError, json.JSONDecodeError):
        return None
    return payload if payload.get("configuration_fingerprint") == fingerprint else None


def normalise_scores(scores: Sequence[float]) -> list[float]:
    if not scores:
        return []
    best, worst = max(scores), min(scores)
    if math.isclose(best, worst):
        return [100.0] * len(scores)
    if worst >= 0.0 and best > 0.0:
        return [round(100.0 * score / best, 1) for score in scores]
    span = best - worst
    return [round(100.0 * (score - worst) / span, 1) for score in scores]


def make_match_payload(
    resume: Any,
    ranked: Sequence[tuple[str, float]],
    records: dict[str, Any],
    ats_scores: dict[str, dict[str, Any]],
    top_k: int,
    ats_enabled: bool,
) -> dict[str, Any]:
    from app.models import JDMatchResult, MatchResponse, MatchScore

    retrieval_scores = normalise_scores([score for _identifier, score in ranked])
    matches = []
    for (identifier, _score), retrieval_score in zip(ranked, retrieval_scores, strict=True):
        record = records[identifier]
        ats = ats_scores.get(identifier, {}) if ats_enabled else {}
        ats_score = float(ats.get("overall", 0.0))
        overall = ATS_WEIGHT * ats_score + RETRIEVAL_WEIGHT * retrieval_score if ats_enabled else retrieval_score
        matches.append(JDMatchResult(
            evidence_id=record.evidence_id,
            title=record.title,
            company=record.company,
            city=record.city,
            match_score=MatchScore(
                hybrid_score=retrieval_score,
                llm_score=0.0,
                ats_score=ats_score,
                overall=round(overall, 1),
            ),
            skill_overlap=list(ats.get("skill_overlap", [])),
            missing_skills=list(ats.get("missing_skills", [])),
        ))
    matches.sort(key=lambda item: item.match_score.overall, reverse=True)
    return MatchResponse(
        resume=resume,
        matches=matches[:top_k],
        total_jds_considered=len(ranked),
    ).model_dump(mode="json")


def run_configuration(
    name: str,
    output_dir: Path,
    resumes: Sequence[tuple[str, str, Any]],
    query_keys: dict[str, dict[str, str]],
    dense: dict[str, list[dict[str, Any]]],
    bm25: dict[str, list[str]],
    records: dict[str, Any],
    ats_scores: dict[str, dict[str, dict[str, Any]]],
    ats_cache_path: Path,
    ats_fingerprint: dict[str, Any],
    cache_fingerprint: dict[str, Any],
    top_k: int,
    field_depth: int,
    fused_depth: int,
    backend: str,
    equal_weights: bool,
    ats_enabled: bool,
    force_results: bool,
) -> dict[str, Any]:
    match_root = output_dir / "job_match_json"
    report_root = output_dir / "reports"
    weights = {field: 1.0 for field in WEIGHTED_FIELDS} if equal_weights else WEIGHTED_FIELDS
    effective_fused_depth = max(top_k * 5, fused_depth)
    fingerprint = configuration_fingerprint(
        cache_fingerprint,
        name,
        top_k,
        field_depth,
        effective_fused_depth,
        backend,
        equal_weights,
        ats_enabled,
    )
    positions = []
    generated = 0
    resumed = 0
    for role, resume_path, resume in resumes:
        match_path = match_root / f"{Path(resume_path).stem}.job_match.json"
        positions.append({"canonical_position": role, "resume_path": resume_path})
        if not force_results and has_completed_match(match_path, fingerprint, role, resume_path):
            resumed += 1
            continue
        field_results: dict[str, list[str]] = {}
        for field, query_key in query_keys[role].items():
            ranked_ids = field_candidates(
                backend,
                dense.get(query_key, [])[:field_depth],
                bm25.get(query_key, [])[:field_depth],
            )
            field_results[field] = filter_preferences(ranked_ids, records, resume)
        ranked = fuse_fields(field_results, weights, effective_fused_depth)
        if ats_enabled:
            ensure_ats_scores(
                role,
                resume,
                [identifier for identifier, _score in ranked],
                records,
                ats_scores,
                ats_cache_path,
                ats_fingerprint,
            )
        result = make_match_payload(
            resume,
            ranked,
            records,
            ats_scores.get(role, {}),
            top_k,
            ats_enabled,
        )
        write_json(match_path, {
            "expected_position": role,
            "resume_path": resume_path,
            "context": {
                "target_role": "",
                "top_k": top_k,
                "experiment": name,
                "configuration_fingerprint": fingerprint,
                "backend": backend,
                "field_candidate_k": field_depth,
                "fused_candidate_k": effective_fused_depth,
                "equal_field_weights": equal_weights,
                "ats_enabled": ats_enabled,
                "preference_filter_enabled": True,
            },
            "result": result,
        })
        generated += 1
    index_path = report_root / "resume_index.json"
    write_json(index_path, {
        "schema_version": "1.0",
        "resume_root": str(TEST_ROOT),
        "positions": positions,
    })
    write_json(report_root / "batch_job_match_report.json", {
        "schema_version": "1.0",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "configuration_fingerprint": fingerprint,
        "experiment": name,
        "field_candidate_k": field_depth,
        "fused_candidate_k": effective_fused_depth,
        "backend": backend,
        "equal_field_weights": equal_weights,
        "ats_enabled": ats_enabled,
        "preference_filter_enabled": True,
        "statistics": {
            "total": len(resumes),
            "matched": len(resumes),
            "resumed": resumed,
            "generated": generated,
            "failed": 0,
        },
    })
    checkpoint_path = report_root / "ablation_checkpoint.json"
    checkpoint = load_configuration_checkpoint(checkpoint_path, fingerprint)
    if generated or not checkpoint:
        write_json(checkpoint_path, {
            "configuration_fingerprint": fingerprint,
            "state": "generated",
            "generated_at": datetime.now(timezone.utc).isoformat(),
        })
    return {
        "name": name,
        "directory": str(output_dir),
        "match_root": str(match_root),
        "index": str(index_path),
        "field_candidate_k": field_depth,
        "fused_candidate_k": effective_fused_depth,
        "backend": backend,
        "equal_field_weights": equal_weights,
        "ats_enabled": ats_enabled,
        "configuration_fingerprint": fingerprint,
    }


def evaluate(configuration: dict[str, Any], root: Path, skip: bool) -> dict[str, Any]:
    if skip:
        return configuration
    report_root = Path(configuration["directory"]) / "reports"
    output = report_root / "job_match_accuracy_report.json"
    markdown = report_root / "job_match_accuracy_report.md"
    checkpoint_path = report_root / "ablation_checkpoint.json"
    checkpoint = load_configuration_checkpoint(
        checkpoint_path,
        configuration["configuration_fingerprint"],
    )
    if checkpoint and checkpoint.get("state") == "evaluated" and output.is_file() and markdown.is_file():
        configuration["summary"] = read_json(output)["summary"]
        return configuration
    subprocess.run([
        sys.executable,
        "-X",
        "utf8",
        str(TEST_ROOT / "evaluate_job_match_accuracy.py"),
        "--index", configuration["index"],
        "--samples", str(TEST_ROOT / "sample_manifest.json"),
        "--relevance", str(TEST_ROOT / "job_match_relevance.json"),
        "--position-aliases", str(TEST_ROOT / "position_aliases.json"),
        "--match-root", configuration["match_root"],
        "--resume-root", str(root),
        "--top-k", "10",
        "--output", str(output),
        "--markdown-output", str(markdown),
    ], cwd=PROJECT_ROOT, check=True)
    configuration["summary"] = read_json(output)["summary"]
    write_json(checkpoint_path, {
        "configuration_fingerprint": configuration["configuration_fingerprint"],
        "state": "evaluated",
        "evaluated_at": datetime.now(timezone.utc).isoformat(),
    })
    return configuration


def write_summary(path: Path, configurations: Sequence[dict[str, Any]], metadata: dict[str, Any]) -> None:
    write_json(path.with_suffix(".json"), {**metadata, "experiments": configurations})
    lines = [
        "# 岗位匹配消融实验汇总",
        "",
        f"- Chroma 目录：`{metadata['chroma_dir']}`",
        f"- JD 数量：{metadata['document_count']}",
        f"- 简历数量：{metadata['resume_count']}",
        f"- 原始召回最大深度：{metadata['raw_depth']}",
        f"- 缓存目录：`{metadata['cache_dir']}`",
        "",
        "| 实验 | 字段候选深度 | 融合候选深度 | Match Accuracy@10 | Similarity-weighted Top-1 |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for configuration in configurations:
        summary = configuration.get("summary", {})
        lines.append(
            f"| `{configuration['name']}` | {configuration['field_candidate_k']} | "
            f"{configuration['fused_candidate_k']} | "
            f"{summary.get('macro_weighted_match_accuracy', '未评测')} | "
            f"{summary.get('similarity_weighted_top1', '未评测')} |"
        )
    path.with_suffix(".md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    args = parse_args()
    if args.top_k < 1 or args.raw_depth < 1:
        raise ValueError("--top-k and --raw-depth must be positive")
    if max(args.field_depths) > args.raw_depth:
        raise ValueError("--raw-depth must be at least every --field-depths value")
    if args.retry_seconds < 0 or args.max_retries < 0:
        raise ValueError("retry values must be non-negative")

    root = args.root.resolve()
    output_root = args.output_root.resolve()
    cache_dir = args.cache_dir.resolve()
    cache_dir.mkdir(parents=True, exist_ok=True)
    resumes = load_resumes(root, args.index.resolve(), args.limit)
    base_fingerprint = make_base_fingerprint(args)

    from retriever.vector_store import ChromaRetriever

    chroma = ChromaRetriever(
        persist_directory=retriever_persist_directory(args.chroma_dir),
        collection_name=args.collection_name,
    )
    documents = load_document_catalog(
        chroma,
        cache_dir / "document_catalog.json",
        base_fingerprint,
        args,
    )
    records = records_from_documents(documents)
    query_keys, queries = build_queries(resumes)
    fingerprint = {
        **base_fingerprint,
        "raw_depth": args.raw_depth,
        "query_digest": stable_digest(queries),
        "resume_digest": stable_digest([role for role, _path, _resume in resumes]),
    }
    dense = load_dense_recall(
        chroma,
        queries,
        args.raw_depth,
        cache_dir / "dense_recall.json",
        fingerprint,
        args,
    )
    bm25 = load_bm25_recall(
        documents,
        queries,
        args.raw_depth,
        cache_dir / "bm25_recall.json",
        fingerprint,
        args.force_cache,
    )
    ats_cache_path = cache_dir / "ats_scores.json"
    ats_scores = load_cached_ats_scores(
        records,
        ats_cache_path,
        fingerprint,
        args.force_cache,
    )
    write_json(cache_dir / "cache_manifest.json", {
        "fingerprint": fingerprint,
        "document_count": len(documents),
        "resume_count": len(resumes),
        "query_count": len(queries),
        "cached_layers": ["document_catalog", "dense_recall", "bm25_recall", "ats_scores"],
        "generated_at": datetime.now(timezone.utc).isoformat(),
    })

    configurations: list[dict[str, Any]] = []
    fixed = [
        ("multi_field_equal_weight", "hybrid", True, True),
        ("dense_only", "dense", False, True),
        ("bm25_only", "bm25", False, True),
        ("ats_disabled", "hybrid", False, False),
    ]
    for name, backend, equal_weights, ats_enabled in fixed:
        configuration = run_configuration(
            name,
            output_root / EXPERIMENT_DIRECTORIES[name],
            resumes,
            query_keys,
            dense,
            bm25,
            records,
            ats_scores,
            ats_cache_path,
            fingerprint,
            fingerprint,
            args.top_k,
            DEFAULT_FIELD_DEPTH,
            DEFAULT_FUSED_DEPTH,
            backend,
            equal_weights,
            ats_enabled,
            args.force_cache,
        )
        configurations.append(evaluate(configuration, root, args.skip_evaluation))

    depth_root = output_root / EXPERIMENT_DIRECTORIES["candidate_depth"]
    for field_depth in args.field_depths:
        for fused_depth in args.fused_depths:
            effective_fused_depth = max(args.top_k * 5, fused_depth)
            configuration = run_configuration(
                f"field_{field_depth}_fused_{effective_fused_depth}",
                depth_root / f"field_{field_depth}_fused_{effective_fused_depth}",
                resumes,
                query_keys,
                dense,
                bm25,
                records,
                ats_scores,
                ats_cache_path,
                fingerprint,
                fingerprint,
                args.top_k,
                field_depth,
                fused_depth,
                "hybrid",
                False,
                True,
                args.force_cache,
            )
            configurations.append(evaluate(configuration, root, args.skip_evaluation))

    metadata = {
        "schema_version": CACHE_SCHEMA_VERSION,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "chroma_dir": str(args.chroma_dir.resolve()),
        "collection_name": args.collection_name,
        "document_count": len(documents),
        "resume_count": len(resumes),
        "raw_depth": args.raw_depth,
        "field_depths": args.field_depths,
        "fused_depths": args.fused_depths,
        "cache_dir": str(cache_dir),
    }
    write_summary(output_root / "ablation_suite_summary", configurations, metadata)
    print(f"Ablation suite completed: {output_root}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
