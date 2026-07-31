import json
from typing import Any

from bs4 import BeautifulSoup, Tag

from app.adapters.base import DiscoveredTarget, FetchRequest, FetchResult, SourceAdapter
from app.adapters.common import make_candidate


def job_postings(value: Any) -> list[dict[str, Any]]:
    if isinstance(value, list):
        return [item for node in value for item in job_postings(node)]
    if not isinstance(value, dict):
        return []
    nodes = value.get("@graph", []) if "@graph" in value else [value]
    result = []
    for node in nodes:
        if isinstance(node, dict) and (
            node.get("@type") == "JobPosting" or "JobPosting" in (node.get("@type") or [])
        ):
            result.append(node)
    return result


class GenericJobPostingAdapter(SourceAdapter):
    source_type, adapter_version, fetcher_type = "html", "1.0", "http"

    def __init__(
        self,
        source_name: str,
        urls: list[str] | None = None,
        content_selectors: list[str] | None = None,
        fetcher_type: str = "http",
    ) -> None:
        self.source_name, self.urls = source_name, urls or []
        self.content_selectors = content_selectors or ["main", "article"]
        if fetcher_type not in {"http", "scrapling"}:
            raise ValueError("generic JobPosting fetcher_type must be http or scrapling")
        self.fetcher_type = fetcher_type

    async def discover(self, context: dict[str, Any]) -> list[DiscoveredTarget]:
        return [DiscoveredTarget(target=url) for url in context.get("urls", self.urls)]

    def build_fetch_request(self, target: DiscoveredTarget) -> FetchRequest:
        return FetchRequest(
            url=target.target,
            fetcher_type=self.fetcher_type,
            metadata=target.metadata,
        )

    async def transform(
        self, target: DiscoveredTarget, result: FetchResult, batch_id: str, raw_payload_uri: str
    ):
        soup = BeautifulSoup(result.body, "html.parser")
        postings: list[dict[str, Any]] = []
        for script in soup.select('script[type="application/ld+json"]'):
            try:
                postings.extend(job_postings(json.loads(script.get_text())))
            except (json.JSONDecodeError, TypeError):
                continue
        data = postings[0] if postings else {}
        location_data = data.get("jobLocation", {})
        if isinstance(location_data, list):
            location_data = location_data[0] if location_data else {}
        address = location_data.get("address", {}) if isinstance(location_data, dict) else {}
        company_data = data.get("hiringOrganization", {})
        node: Tag | None = None
        if not data:
            for selector in self.content_selectors:
                selected = soup.select_one(selector)
                if isinstance(selected, Tag):
                    node = selected
                    break
        description = data.get("description")
        if description:
            description = BeautifulSoup(str(description), "html.parser").get_text(" ", strip=True)
        return make_candidate(
            source_name=self.source_name,
            source_type="html",
            batch_id=batch_id,
            adapter_version=self.adapter_version,
            source_job_id=str(data.get("identifier", {}).get("value") or "")
            or target.source_job_id,
            source_url=target.target,
            raw_payload_uri=raw_payload_uri,
            title=data.get("title") or (soup.title.string if soup.title else None),
            company=company_data.get("name") if isinstance(company_data, dict) else None,
            location=address.get("addressLocality") if isinstance(address, dict) else None,
            salary=str(data.get("baseSalary")) if data.get("baseSalary") else None,
            publish_time=data.get("datePosted"),
            full_text=description or (node.get_text(" ", strip=True) if node else None),
            structured_data=data,
            metadata={"json_ld_job_posting_count": len(postings)},
        )
