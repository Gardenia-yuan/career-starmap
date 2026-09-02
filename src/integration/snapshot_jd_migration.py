"""Migrate persisted normalized records from a pipeline snapshot into the JD store."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from src.integration.direct_jd_graph import DirectJDGraphMaterializer
from src.integration.normalized_jd_store import NormalizedJDStore
from src.platform.pipeline_store import PipelineRunStore


def _empty_report() -> dict[str, Any]:
    return {
        "run_id": None,
        "data_scope": None,
        "records_seen": 0,
        "normalized_created": 0,
        "normalized_updated": 0,
        "normalized_unchanged": 0,
        "graph_created": 0,
        "graph_updated": 0,
        "graph_unchanged": 0,
        "skipped": 0,
        "failed": 0,
        "failures": [],
    }


def _latest_records(
    pipeline_store: PipelineRunStore,
) -> tuple[dict[str, Any] | None, list[Mapping[str, Any]]]:
    for summary in pipeline_store.list(limit=100):
        if summary["status"] != "completed" or summary["normalized_count"] < 1:
            continue
        run = pipeline_store.get(summary["run_id"])
        records = ((run["result"].get("extraction") or {}).get("records") or [])
        valid = [record for record in records if isinstance(record, Mapping)]
        if valid:
            return run, valid
    return None, []


async def migrate_latest_snapshot(
    *,
    pipeline_store: PipelineRunStore,
    normalized_store: NormalizedJDStore,
    graph_materializer: DirectJDGraphMaterializer,
) -> dict[str, Any]:
    """Import only normalized JD records from the newest eligible snapshot."""
    report = _empty_report()
    run, records = _latest_records(pipeline_store)
    if run is None:
        return report
    report["run_id"] = run["run_id"]
    report["data_scope"] = run["data_scope"]
    report["records_seen"] = len(records)

    for record in records:
        lineage = record.get("lineage")
        if not isinstance(lineage, Mapping):
            report["skipped"] += 1
            continue
        raw_version_id = str(lineage.get("raw_job_version_id") or "").strip()
        raw_job_id = str(lineage.get("raw_job_id") or "").strip()
        if not raw_version_id or not raw_job_id:
            report["skipped"] += 1
            continue
        source = record.get("source")
        source_name = str(
            record.get("source_platform")
            or (source.get("name") if isinstance(source, Mapping) else "")
            or ""
        ).strip() or None
        try:
            stored = normalized_store.upsert_normalized(
                raw_job_version_id=raw_version_id,
                raw_job_id=raw_job_id,
                source_name=source_name,
                record=record,
            )
            if stored["created"]:
                report["normalized_created"] += 1
            elif stored["changed"]:
                report["normalized_updated"] += 1
            else:
                report["normalized_unchanged"] += 1

            graph = await graph_materializer.materialize(
                raw_job_version_id=raw_version_id,
                record=record,
            )
            if graph["created"]:
                report["graph_created"] += 1
            elif graph.get("payload_updated"):
                report["graph_updated"] += 1
            else:
                report["graph_unchanged"] += 1
        except (RuntimeError, TypeError, ValueError) as exc:
            report["failed"] += 1
            report["failures"].append(
                {
                    "raw_job_version_id": raw_version_id,
                    "error_type": type(exc).__name__,
                }
            )
    return report
