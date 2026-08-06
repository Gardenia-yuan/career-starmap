import json
from datetime import UTC, datetime
from typing import Any

from app.adapters.base import DiscoveredTarget, FetchRequest, FetchResult
from app.adapters.trend_base import TrendSourceAdapter
from app.domain.errors import AdapterParseError
from app.domain.trend_signal import TrendSignalCandidate
from app.services.lightweight_mapping import classify_configured_themes


class GitHubSearchAdapter(TrendSourceAdapter):
    source_type, adapter_version, fetcher_type = "api", "1.0", "http"

    def __init__(self, source_name: str = "github", token: str | None = None) -> None:
        self.source_name = source_name
        self.token = token

    def _headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        return headers

    def build_discovery_request(self, url: str) -> FetchRequest:
        return FetchRequest(url=url, fetcher_type="http", headers=self._headers())

    async def discover(self, context: dict[str, Any]) -> list[DiscoveredTarget]:
        data = context.get("discovery_data", context)
        items = data.get("items", []) if isinstance(data, dict) else []
        return [
            DiscoveredTarget(
                target=str(item.get("html_url") or ""),
                source_job_id=str(item["id"]),
                metadata={"summary": item},
            )
            for item in items
            if item.get("id") and item.get("html_url")
        ]

    def build_fetch_request(self, target: DiscoveredTarget) -> FetchRequest:
        if not target.source_job_id or not target.source_job_id.isdigit():
            raise AdapterParseError("invalid GitHub repository identifier")
        return FetchRequest(
            url=f"https://api.github.com/repositories/{target.source_job_id}",
            fetcher_type="http",
            headers=self._headers(),
            metadata={"source_record_id": target.source_job_id},
        )

    async def transform(
        self, target: DiscoveredTarget, result: FetchResult, batch_id: str, raw_payload_uri: str
    ) -> TrendSignalCandidate:
        repo = json.loads(result.body)
        if not isinstance(repo, dict) or not repo.get("id"):
            raise AdapterParseError("invalid GitHub repository response")
        topics = [str(value) for value in repo.get("topics", [])]
        description = repo.get("description")
        matched, _ = classify_configured_themes(
            repo.get("full_name"),
            description,
            " ".join(topic.replace("-", " ").replace("_", " ") for topic in topics),
        )
        owner = repo.get("owner") or {}
        return TrendSignalCandidate.build(
            signal_type="github_repository",
            title=repo.get("full_name") or repo.get("name"),
            summary=description,
            keywords=topics,
            authors_or_org=[owner["login"]] if owner.get("login") else [],
            published_at=repo.get("created_at"),
            updated_at=repo.get("pushed_at") or repo.get("updated_at"),
            categories=matched,
            popularity=repo.get("stargazers_count"),
            source_url=repo.get("html_url") or target.target,
            source=self.source_name,
            source_record_id=str(repo.get("id") or target.source_job_id),
            fetched_at=datetime.now(UTC),
            raw_payload_uri=raw_payload_uri,
        )
