import json
from typing import Any

from app.adapters.base import DiscoveredTarget, FetchRequest, FetchResult, SourceAdapter
from app.adapters.common import make_candidate, text_from_html


class GreenhouseAdapter(SourceAdapter):
    source_type, adapter_version, fetcher_type = "api", "1.0", "http"

    def __init__(self, source_name: str, api_url: str, company: str | None = None) -> None:
        self.source_name, self.api_url, self.company = source_name, api_url.rstrip("/"), company

    async def discover(self, context: dict[str, Any]) -> list[DiscoveredTarget]:
        data = context.get("discovery_data", context)
        jobs = data.get("jobs", []) if isinstance(data, dict) else []
        return [
            DiscoveredTarget(
                target=str(job.get("absolute_url") or f"{self.api_url}/{job['id']}"),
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
        location = (
            job.get("location", {}).get("name")
            if isinstance(job.get("location"), dict)
            else job.get("location")
        )
        return make_candidate(
            source_name=self.source_name,
            source_type="api",
            batch_id=batch_id,
            adapter_version=self.adapter_version,
            source_job_id=str(job.get("id") or target.source_job_id),
            source_url=job.get("absolute_url") or target.target,
            raw_payload_uri=raw_payload_uri,
            title=job.get("title"),
            company=self.company,
            location=location,
            full_text=text_from_html(job.get("content")),
            structured_data=job,
            metadata={"http_status": result.status_code},
        )
