"""Direct, idempotent graph materialization for accepted normalized JDs."""

from __future__ import annotations

import logging
from collections.abc import Mapping
from typing import Any

import httpx

from src.integration.knowledge_graph_adapter import normalized_jd_to_graph_payload
from src.integration.normalized_jd_store import NormalizedJDStore
from src.platform.graph_store import GraphPublicationStore

LOGGER = logging.getLogger("career_starmap.direct_jd_graph")


class DirectGraphSyncError(RuntimeError):
    """A direct JD graph write did not complete and may be retried."""


class DirectJDGraphMaterializer:
    """Write normalized JD facts locally and optionally mirror them to Neo4j."""

    def __init__(
        self,
        *,
        graph_store: GraphPublicationStore,
        kg_api_url: str = "",
        graph_import_token: str = "",
        client: httpx.AsyncClient | None = None,
        timeout: float = 15,
    ) -> None:
        self.graph_store = graph_store
        self.kg_api_url = kg_api_url.strip().rstrip("/")
        self.graph_import_token = graph_import_token.strip()
        self.client = client
        self.timeout = timeout

    async def materialize(
        self,
        *,
        raw_job_version_id: str,
        record: Mapping[str, Any],
    ) -> dict[str, Any]:
        if not raw_job_version_id.strip():
            raise ValueError("raw_job_version_id is required for graph materialization")
        payload = normalized_jd_to_graph_payload(record)
        reservation = self.graph_store.reserve_direct(
            source_record_id=raw_job_version_id,
            graph_payload=payload,
            remote_enabled=bool(self.kg_api_url),
        )
        if not self.kg_api_url:
            return reservation
        if reservation["remote_status"] == "imported":
            return reservation
        if not reservation["remote_reserved"]:
            raise DirectGraphSyncError(
                f"graph synchronization is already pending for {raw_job_version_id}"
            )

        owns_client = self.client is None
        client = self.client or httpx.AsyncClient(timeout=self.timeout)
        headers = (
            {"X-Graph-Import-Token": self.graph_import_token}
            if self.graph_import_token
            else None
        )
        try:
            response = await client.post(
                f"{self.kg_api_url}/integration/graph-payloads",
                json=payload,
                headers=headers,
            )
            response.raise_for_status()
            detail = response.json()
            if not isinstance(detail, dict):
                detail = {"result": detail}
        except (httpx.HTTPError, ValueError) as exc:
            self.graph_store.complete_remote(
                publication_id=reservation["publication_id"],
                remote_status="failed",
                remote_detail={"error_type": type(exc).__name__},
            )
            raise DirectGraphSyncError(
                f"Neo4j graph synchronization failed for {raw_job_version_id}"
            ) from exc
        finally:
            if owns_client:
                await client.aclose()

        completed = self.graph_store.complete_remote(
            publication_id=reservation["publication_id"],
            remote_status="imported",
            remote_detail=detail,
        )
        completed["created"] = reservation["created"]
        completed["remote_reserved"] = reservation["remote_reserved"]
        return completed

    async def backfill(
        self,
        normalized_store: NormalizedJDStore,
        *,
        page_size: int = 500,
    ) -> dict[str, int]:
        offset = 0
        total = 0
        materialized = 0
        failed = 0
        while True:
            page = normalized_store.list_normalized(offset=offset, limit=page_size)
            items = page["items"]
            if not items:
                break
            for item in items:
                total += 1
                try:
                    await self.materialize(
                        raw_job_version_id=item["raw_job_version_id"],
                        record=item["record"],
                    )
                    materialized += 1
                except (DirectGraphSyncError, TypeError, ValueError) as exc:
                    failed += 1
                    LOGGER.warning(
                        "normalized JD graph backfill failed version_id=%s error_type=%s",
                        item["raw_job_version_id"],
                        type(exc).__name__,
                    )
            offset += len(items)
            if offset >= page["total"]:
                break
        return {"total": total, "materialized": materialized, "failed": failed}
