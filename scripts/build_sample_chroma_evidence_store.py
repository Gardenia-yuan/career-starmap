"""Build a sampled JD Chroma collection through batched EvidenceStore ingestion."""

from __future__ import annotations

import argparse
from pathlib import Path
import sys
import time
from typing import Sequence

from openai import APIConnectionError, APIError, APITimeoutError, RateLimitError


PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from loader.sample_jsonl_loader import SampleJSONLLoader
from rag.evidence_store import EvidenceStore


DEFAULT_INPUT = PROJECT_ROOT / "data/evaluation/llm_gen/top207岗位抽样记录.jsonl"
DEFAULT_PERSIST_DIR = PROJECT_ROOT / "data/chroma_db"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--persist-dir", type=Path, default=DEFAULT_PERSIST_DIR)
    parser.add_argument("--collection-name", default="text_memory")
    parser.add_argument("--group-size", type=int, default=500)
    parser.add_argument("--embedding-batch-size", type=int, default=50)
    parser.add_argument("--max-documents", type=int, default=None)
    parser.add_argument("--delay-seconds", type=float, default=0.0)
    parser.add_argument("--max-retries", type=int, default=6)
    parser.add_argument("--retry-seconds", type=float, default=30.0)
    return parser.parse_args()


def groups(items: Sequence, size: int) -> list[Sequence]:
    return [items[start : start + size] for start in range(0, len(items), size)]


def main() -> int:
    args = parse_args()
    if args.group_size < 1:
        raise ValueError("--group-size must be positive.")
    if args.embedding_batch_size != 50:
        raise ValueError(
            "The current ChromaRetriever uses a fixed embedding batch size of 50."
        )
    if args.persist_dir.resolve() != DEFAULT_PERSIST_DIR.resolve():
        raise ValueError(
            "EvidenceStore uses the project's fixed data/chroma_db persist directory."
        )
    if args.collection_name != "text_memory":
        raise ValueError("EvidenceStore uses the fixed text_memory collection.")
    if args.max_documents is not None and args.max_documents < 1:
        raise ValueError("--max-documents must be positive.")
    if args.delay_seconds < 0 or args.max_retries < 0 or args.retry_seconds <= 0:
        raise ValueError("Retry and delay values are invalid.")

    documents = SampleJSONLLoader().load_jsonl(args.input.resolve())
    if args.max_documents is not None:
        documents = documents[: args.max_documents]
    if not documents:
        raise RuntimeError("No Documents selected for ingestion.")

    document_groups = groups(documents, args.group_size)
    retryable_errors = (RateLimitError, APITimeoutError, APIConnectionError, APIError)
    print(
        f"Writing {len(documents)} Documents in {len(document_groups)} EvidenceStore groups "
        f"of at most {args.group_size}; embedding batch size is {args.embedding_batch_size}.",
        flush=True,
    )
    for number, document_group in enumerate(document_groups, start=1):
        for attempt in range(args.max_retries + 1):
            try:
                store = EvidenceStore(
                    docs=list(document_group),
                    use_reranker=False,
                )
                break
            except retryable_errors:
                if attempt >= args.max_retries:
                    raise
                wait_seconds = args.retry_seconds
                print(
                    f"Group {number}/{len(document_groups)} failed; retrying in "
                    f"{wait_seconds:.0f}s ({attempt + 1}/{args.max_retries}).",
                    flush=True,
                )
                time.sleep(wait_seconds)
        collection = store.retriever.vector_retriever.vectorstore._collection
        print(
            f"Group {number}/{len(document_groups)} complete: inserted up to "
            f"{len(document_group)}, collection count {collection.count()}.",
            flush=True,
        )
        if number < len(document_groups) and args.delay_seconds:
            time.sleep(args.delay_seconds)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
