import json
from typing import Any

from app.adapters.base import DiscoveredTarget, FetchRequest, FetchResult, SourceAdapter
from app.adapters.common import make_candidate, text_from_html


class LeverAdapter(SourceAdapter):
    source_type, adapter_version, fetcher_type = "api", "1.0", "http"

    def __init__(self, source_name: str, api_url: str, team: str | None = None) -> None:
        self.source_name, self.api_url, self.team = source_name, api_url.rstrip("/"), team

    async def discover(self, context: dict[str, Any]) -> list[DiscoveredTarget]:
        data = context.get("discovery_data", context) if isinstance(context, dict) else context
        jobs = data if isinstance(data, list) else data.get("data", [])
        return [
            DiscoveredTarget(
                target=str(job.get("hostedUrl") or f"{self.api_url}/{job['id']}"),
                source_job_id=str(job["id"]),
                metadata={"summary": job},
            )
            for job in jobs
        ]

    def build_fetch_request(self, target: DiscoveredTarget) -> FetchRequest:
        return FetchRequest(
            url=f"{self.api_url}/{target.source_job_id}",
            fetcher_type="http",
            metadata={"public_url": target.target},
        )

    async def transform(
        self, target: DiscoveredTarget, result: FetchResult, batch_id: str, raw_payload_uri: str
    ):
        job = json.loads(result.body)
        categories = job.get("categories") or {}
        parts = [job.get("descriptionPlain") or text_from_html(job.get("description"))]
        parts.extend(text_from_html(item.get("content")) for item in job.get("lists", []))
        return make_candidate(
            source_name=self.source_name,
            source_type="api",
            batch_id=batch_id,
            adapter_version=self.adapter_version,
            source_job_id=str(job.get("id") or target.source_job_id),
            source_url=job.get("hostedUrl") or target.target,
            raw_payload_uri=raw_payload_uri,
            title=job.get("text"),
            company=self.team,
            location=categories.get("location"),
            full_text="\n".join(filter(None, parts)),
            structured_data=job,
            metadata={
                "commitment": categories.get("commitment"),
                "http_status": result.status_code,
            },
        )
