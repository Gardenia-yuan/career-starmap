#!/usr/bin/env python3
"""Export a portable new-job and existing-job competition evidence bundle."""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.platform.catalog import DEMO_RESUME  # noqa: E402
from src.platform.closed_loop import (  # noqa: E402
    ClosedLoopService,
    competition_demo_candidates,
)

OUTPUT_DIR = ROOT / "examples" / "competition_demo"


def _write(name: str, value: Any) -> None:
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    (OUTPUT_DIR / name).write_text(
        json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True) + "\n",
        encoding="utf-8",
    )


def _graph_neighborhood(graph: dict[str, Any], position_name: str) -> dict[str, Any]:
    positions = {
        node["key"]
        for node in graph["nodes"]
        if node["label"] == "Position"
        and node.get("properties", {}).get("name") == position_name
    }
    relationships = [
        relationship
        for relationship in graph["relationships"]
        if relationship["from"]["key"] in positions
        or relationship["to"]["key"] in positions
    ]
    related_keys = positions | {
        key
        for relationship in relationships
        for key in (relationship["from"]["key"], relationship["to"]["key"])
    }
    return {
        "schema_version": graph.get("schema_version", "1.0"),
        "nodes": [node for node in graph["nodes"] if node["key"] in related_keys],
        "relationships": relationships,
    }


def main() -> None:
    candidates = competition_demo_candidates()
    result = ClosedLoopService().run(candidates=candidates, resume_text=DEMO_RESUME)
    # Make the exported evidence reproducible while the live API continues to use real run IDs.
    result["run_id"] = "run_competition_demo"
    result["started_at"] = "2026-08-01T00:00:00+00:00"
    result["completed_at"] = "2026-08-01T00:00:00+00:00"
    result["elapsed_ms"] = 0
    result["discovery"]["job_definition"]["generated_at"] = (
        "2026-08-01T00:00:00+00:00"
    )
    result["review_payloads"]["job_definition"]["generated_at"] = (
        "2026-08-01T00:00:00+00:00"
    )

    new_job_name = result["discovery"]["job_definition"]["role_name"]
    new_job_source = [
        record for record in candidates if record["title_raw"] == new_job_name
    ]
    existing_job_source = [
        record for record in candidates if record["title_raw"] == "Java开发工程师"
    ]
    existing_changes = [
        change
        for change in result["evolution"]["changes"]
        if change["standard_job_name"] == "Java开发工程师"
    ]

    _write(
        "closed_loop_input.json",
        {
            "schema_version": "1.0",
            "resume_text": DEMO_RESUME,
            "source_records": candidates,
        },
    )
    _write("closed_loop_output.json", result)
    _write(
        "new_job_case.json",
        {
            "case_type": "new_job_candidate",
            "claim_boundary": "算法候选，须经人工审核，不代表官方认定的新职业。",
            "source_records": new_job_source,
            "discovery_candidate": result["discovery"]["selected_candidate"],
            "job_definition": result["discovery"]["job_definition"],
            "graph_payload": _graph_neighborhood(result["graph"], new_job_name),
        },
    )
    _write(
        "existing_job_case.json",
        {
            "case_type": "existing_job_evolution",
            "claim_boundary": "变化均为待人工审核的观察性候选。",
            "source_records": existing_job_source,
            "annual_profiles": result["evolution"]["annual_profiles"],
            "ability_changes": existing_changes,
            "graph_payload": _graph_neighborhood(result["graph"], "Java开发工程师"),
        },
    )
    print(
        json.dumps(
            {
                "output_directory": str(OUTPUT_DIR.relative_to(ROOT)),
                "new_job": new_job_name,
                "new_job_source_count": len(new_job_source),
                "existing_job": "Java开发工程师",
                "existing_job_source_count": len(existing_job_source),
                "ability_change_count": len(existing_changes),
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
