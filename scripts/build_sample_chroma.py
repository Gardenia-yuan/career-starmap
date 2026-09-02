"""Build Chroma from sampled JD JSONL through the project's RAGPipeline."""

from __future__ import annotations

import argparse
from collections import Counter
import json
from pathlib import Path
import sys
import time

from openai import RateLimitError

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from loader.sample_jsonl_loader import SampleJSONLLoader
from rag.rag_pipeline import RAGPipeline


DEFAULT_INPUT = PROJECT_ROOT / "data/evaluation/llm_gen/top207岗位抽样记录.jsonl"
DEFAULT_PERSIST_DIR = PROJECT_ROOT / "data/chroma_db"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument(
        "--pruning-plan",
        type=Path,
        default=None,
        help="Optional pruning plan. Only its retained_ids are rebuilt.",
    )
    parser.add_argument(
        "--role-count-output",
        type=Path,
        default=None,
        help="Optional JSON output for retained document counts by canonical role.",
    )
    parser.add_argument(
        "--segment-size",
        type=int,
        default=3000,
        help="每个独立 RAGPipeline 接收的 Document 数量。",
    )
    parser.add_argument(
        "--delay-seconds",
        type=float,
        default=5.0,
        help="相邻 RAGPipeline 分段之间的等待秒数，用于缓解 embedding API 限流。",
    )
    parser.add_argument(
        "--start-index",
        type=int,
        default=0,
        help="仅处理从该零基索引起的 Document，方便失败后续跑。",
    )
    parser.add_argument(
        "--end-index",
        type=int,
        default=None,
        help="仅处理到该零基索引之前的 Document；省略则处理至末尾。",
    )
    parser.add_argument(
        "--allow-existing",
        action="store_true",
        help="允许继续向已有的 data/chroma_db 写入后续分段。",
    )
    parser.add_argument(
        "--max-retries",
        type=int,
        default=6,
        help="分段遇到 embedding 限流时的最大重试次数。",
    )
    parser.add_argument(
        "--retry-seconds",
        type=float,
        default=75.0,
        help="分段遇到 embedding 限流后的首次等待秒数；后续按倍数退避。",
    )
    return parser.parse_args()


def retained_ids_from_plan(plan_path: Path) -> set[str]:
    """Load the retained evidence IDs from an auditable pruning plan."""
    plan = json.loads(plan_path.read_text(encoding="utf-8"))
    return {
        evidence_id
        for role in plan.get("roles", [])
        for evidence_id in role.get("retained_ids", [])
    }


def write_role_counts(documents: list, output_path: Path) -> None:
    counts = Counter(
        str(document.metadata.get("canonical_position", "")).strip()
        for document in documents
    )
    payload = {
        "document_count": len(documents),
        "role_count": len(counts),
        "max_documents_per_role": max(counts.values(), default=0),
        "roles": [
            {"canonical_position": role, "document_count": count}
            for role, count in sorted(counts.items())
        ],
    }
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8"
    )


def main() -> None:
    args = parse_args()
    if args.segment_size <= 0:
        raise ValueError("--segment-size 必须为正整数")
    if args.delay_seconds < 0:
        raise ValueError("--delay-seconds 不能为负数")
    if args.start_index < 0:
        raise ValueError("--start-index 不能为负数")
    if args.end_index is not None and args.end_index <= args.start_index:
        raise ValueError("--end-index 必须大于 --start-index")
    if args.max_retries < 0 or args.retry_seconds <= 0:
        raise ValueError("--max-retries 不能为负数，--retry-seconds 必须为正数")

    if (
        DEFAULT_PERSIST_DIR.exists()
        and any(DEFAULT_PERSIST_DIR.iterdir())
        and not args.allow_existing
    ):
        raise RuntimeError(
            f"目标向量库已存在且非空：{DEFAULT_PERSIST_DIR}。"
            "如需重建，请先将该目录改名或移走。"
        )

    all_documents = SampleJSONLLoader().load_jsonl(args.input)
    if args.pruning_plan is not None:
        retained_ids = retained_ids_from_plan(args.pruning_plan)
        all_documents = [
            document
            for document in all_documents
            if document.metadata.get("chunk_id") in retained_ids
        ]
        if len(all_documents) != len(retained_ids):
            found_ids = {document.metadata.get("chunk_id") for document in all_documents}
            missing_ids = retained_ids - found_ids
            raise RuntimeError(
                f"Pruning plan references {len(missing_ids)} IDs absent from input: "
                f"{sorted(missing_ids)[:5]}"
            )
        print(f"Applied pruning plan: retained {len(all_documents)} Documents.")
    if args.role_count_output is not None:
        write_role_counts(all_documents, args.role_count_output)
        print(f"Role counts written to: {args.role_count_output}")
    end_index = min(args.end_index or len(all_documents), len(all_documents))
    documents = all_documents[args.start_index:end_index]
    if not documents:
        raise RuntimeError("本次索引范围内没有可写入的 Document。")

    segment_count = (len(documents) + args.segment_size - 1) // args.segment_size
    print(
        f"将 {len(documents)} 条 Document 分为 {segment_count} 段，"
        f"每段最多 {args.segment_size} 条，并通过 RAGPipeline 写入 {DEFAULT_PERSIST_DIR}。"
    )
    for offset in range(0, len(documents), args.segment_size):
        segment = documents[offset : offset + args.segment_size]
        segment_number = offset // args.segment_size + 1
        # RAGPipeline is the project's standard ingestion entry point. It
        # performs vector-store de-duplication based on Document.chunk_id.
        for attempt in range(args.max_retries + 1):
            try:
                pipeline = RAGPipeline(segment)
                break
            except RateLimitError:
                if attempt >= args.max_retries:
                    raise
                wait_seconds = args.retry_seconds * (2**attempt)
                print(
                    f"分段 {segment_number}/{segment_count} 触发 TPM 限流，"
                    f"{wait_seconds:.0f} 秒后重试（{attempt + 1}/{args.max_retries}）。",
                    flush=True,
                )
                time.sleep(wait_seconds)
        collection = pipeline.store.retriever.vector_retriever.vectorstore._collection
        print(
            f"分段完成：{segment_number}/{segment_count}，"
            f"本段 {len(segment)} 条，当前向量库 {collection.count()} 条。",
            flush=True,
        )
        if segment_number < segment_count and args.delay_seconds:
            time.sleep(args.delay_seconds)

    print("向量库构建完成。")


if __name__ == "__main__":
    main()
