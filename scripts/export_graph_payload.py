#!/usr/bin/env python3
"""Export normalized JD, RAG definition and evolution results to one KG payload."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Iterator

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.integration.knowledge_graph_adapter import (
    ability_changes_to_graph_payload,
    merge_graph_payloads,
    normalized_jd_to_graph_payload,
)
from src.integration.rag_adapter import rag_definition_to_graph_payload


def jsonl(path: Path, limit: int = 0) -> Iterator[dict[str, Any]]:
    with path.open("r", encoding="utf-8") as handle:
        for index, line in enumerate(handle, start=1):
            if limit and index > limit:
                break
            if line.strip():
                yield json.loads(line)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--normalized-jsonl", type=Path)
    parser.add_argument("--job-definition", type=Path)
    parser.add_argument("--ability-changes", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--limit", type=int, default=0)
    args = parser.parse_args()
    payloads: list[dict[str, Any]] = []
    if args.normalized_jsonl:
        payloads.extend(
            normalized_jd_to_graph_payload(record)
            for record in jsonl(args.normalized_jsonl, args.limit)
        )
    if args.job_definition:
        definition = json.loads(args.job_definition.read_text(encoding="utf-8"))
        payloads.append(rag_definition_to_graph_payload(definition))
    if args.ability_changes:
        value = json.loads(args.ability_changes.read_text(encoding="utf-8"))
        changes = value.get("changes", value) if isinstance(value, dict) else value
        payloads.append(ability_changes_to_graph_payload(changes))
    if not payloads:
        raise SystemExit("at least one input is required")
    output = merge_graph_payloads(payloads)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(output, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(
        json.dumps(
            {
                "output": str(args.output),
                "nodes": len(output["nodes"]),
                "relationships": len(output["relationships"]),
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
