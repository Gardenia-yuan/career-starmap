#!/usr/bin/env python3
"""Import the latest pipeline snapshot's normalized JDs into the graph."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from src.integration.direct_jd_graph import DirectJDGraphMaterializer
from src.integration.normalized_jd_store import NormalizedJDStore
from src.integration.snapshot_jd_migration import migrate_latest_snapshot
from src.platform.graph_store import GraphPublicationStore
from src.platform.pipeline_store import PipelineRunStore


async def run(args: argparse.Namespace) -> dict:
    graph = GraphPublicationStore(args.graph_db)
    return await migrate_latest_snapshot(
        pipeline_store=PipelineRunStore(args.pipeline_db),
        normalized_store=NormalizedJDStore(args.normalized_db),
        graph_materializer=DirectJDGraphMaterializer(
            graph_store=graph,
            kg_api_url=os.getenv("CAREER_KG_API_URL", ""),
            graph_import_token=os.getenv("CAREER_GRAPH_IMPORT_TOKEN", ""),
        ),
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--pipeline-db",
        type=Path,
        default=ROOT / "data" / "runtime" / "pipeline_runs.db",
    )
    parser.add_argument(
        "--normalized-db",
        type=Path,
        default=ROOT / "data" / "runtime" / "normalized_jds.db",
    )
    parser.add_argument(
        "--graph-db",
        type=Path,
        default=ROOT / "data" / "runtime" / "published_graph.db",
    )
    args = parser.parse_args()
    print(json.dumps(asyncio.run(run(args)), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
