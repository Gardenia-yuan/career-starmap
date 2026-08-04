import json
from datetime import UTC, datetime
from typing import Any
from urllib.parse import quote

import feedparser  # type: ignore[import-untyped]

from app.adapters.base import DiscoveredTarget, FetchRequest, FetchResult
from app.adapters.trend_base import TrendSourceAdapter
from app.domain.errors import AdapterParseError, AuthenticationRequiredError
from app.domain.trend_signal import TrendSignalCandidate
from app.services.lightweight_mapping import classify_configured_themes


def _arxiv_id(value: str) -> str:
    return value.rstrip("/").rsplit("/", 1)[-1]


class ArxivAdapter(TrendSourceAdapter):
    source_type, adapter_version, fetcher_type = "api", "1.0", "http"

    def __init__(self, source_name: str = "arxiv") -> None:
        self.source_name = source_name

    async def discover(self, context: dict[str, Any]) -> list[DiscoveredTarget]:
        body = context.get("xml") or context.get("html") or b""
        feed = feedparser.parse(body)
        return [
            DiscoveredTarget(
                target=str(entry.get("link") or entry.get("id")),
                source_job_id=_arxiv_id(str(entry.get("id"))),
            )
            for entry in feed.entries
            if entry.get("id")
        ]

    def build_fetch_request(self, target: DiscoveredTarget) -> FetchRequest:
        if not target.source_job_id:
            raise AdapterParseError("missing arXiv identifier")
        return FetchRequest(
            url=f"https://export.arxiv.org/api/query?id_list={quote(target.source_job_id)}",
            fetcher_type="http",
            metadata={"polite_min_interval_seconds": 3},
        )

    async def transform(
        self, target: DiscoveredTarget, result: FetchResult, batch_id: str, raw_payload_uri: str
    ) -> TrendSignalCandidate:
        feed = feedparser.parse(result.body)
        if not feed.entries:
            raise AdapterParseError("arXiv response did not contain an entry")
        entry = feed.entries[0]
        title = " ".join(str(entry.get("title") or "").split())
        summary = " ".join(str(entry.get("summary") or "").split()) or None
        keywords = [str(tag.get("term")) for tag in entry.get("tags", []) if tag.get("term")]
        matched, _ = classify_configured_themes(title, summary, " ".join(keywords))
        record_id = _arxiv_id(str(entry.get("id") or target.source_job_id))
        return TrendSignalCandidate.build(
            signal_type="paper",
            title=title,
            summary=summary,
            keywords=keywords,
            authors_or_org=[str(author.get("name")) for author in entry.get("authors", [])],
            published_at=entry.get("published"),
            updated_at=entry.get("updated"),
            categories=matched,
            popularity=None,
            source_url=entry.get("link") or entry.get("id") or target.target,
            source=self.source_name,
            source_record_id=record_id,
            fetched_at=datetime.now(UTC),
            raw_payload_uri=raw_payload_uri,
        )


class OpenAlexAdapter(TrendSourceAdapter):
    source_type, adapter_version, fetcher_type = "api", "1.1", "http"

    def __init__(
        self,
        source_name: str = "openalex",
        mailto: str | None = None,
        *,
        api_key: str | None = None,
    ) -> None:
        self.source_name = source_name
        self.api_key = api_key.strip() if api_key else None
        # Retained for constructor compatibility only. OpenAlex ignores mailto since 2026-02.
        self.mailto = mailto

    def _authentication_params(self) -> dict[str, str]:
        if not self.api_key:
            raise AuthenticationRequiredError(
                "OpenAlex API key is required; set OPENALEX_API_KEY"
            )
        return {"api_key": self.api_key}

    def build_discovery_request(self, url: str) -> FetchRequest:
        return FetchRequest(
            url=url,
            fetcher_type=self.fetcher_type,
            params=self._authentication_params(),
        )

    async def discover(self, context: dict[str, Any]) -> list[DiscoveredTarget]:
        data = context.get("discovery_data", context)
        results = data.get("results", []) if isinstance(data, dict) else []
        return [
            DiscoveredTarget(
                target=str(work.get("doi") or work["id"]),
                source_job_id=str(work["id"]).rstrip("/").rsplit("/", 1)[-1],
                metadata={"summary": work},
            )
            for work in results
            if work.get("id")
        ]

    def build_fetch_request(self, target: DiscoveredTarget) -> FetchRequest:
        if not target.source_job_id or not target.source_job_id.startswith("W"):
            raise AdapterParseError("invalid OpenAlex work identifier")
        return FetchRequest(
            url=f"https://api.openalex.org/works/{target.source_job_id}",
            fetcher_type="http",
            params=self._authentication_params(),
        )

    @staticmethod
    def _abstract(index: Any) -> str | None:
        if not isinstance(index, dict):
            return None
        words = sorted(
            (
                (position, str(word))
                for word, positions in index.items()
                for position in positions
                if isinstance(position, int)
            ),
            key=lambda item: item[0],
        )
        return " ".join(word for _, word in words) or None

    async def transform(
        self, target: DiscoveredTarget, result: FetchResult, batch_id: str, raw_payload_uri: str
    ) -> TrendSignalCandidate:
        work = json.loads(result.body)
        if not isinstance(work, dict) or not work.get("id"):
            raise AdapterParseError("invalid OpenAlex work response")
        title = work.get("display_name") or work.get("title")
        abstract = self._abstract(work.get("abstract_inverted_index"))
        topics = [
            str(topic.get("display_name"))
            for topic in work.get("topics", [])
            if topic.get("display_name")
        ]
        matched, _ = classify_configured_themes(title, abstract, " ".join(topics))
        authors = [
            str(item.get("author", {}).get("display_name"))
            for item in work.get("authorships", [])
            if item.get("author", {}).get("display_name")
        ]
        record_id = str(work["id"]).rstrip("/").rsplit("/", 1)[-1]
        return TrendSignalCandidate.build(
            signal_type="paper",
            title=title,
            summary=abstract,
            keywords=topics,
            authors_or_org=authors,
            published_at=work.get("publication_date"),
            updated_at=work.get("updated_date"),
            categories=matched,
            popularity=work.get("cited_by_count"),
            source_url=work.get("doi") or work.get("id") or target.target,
            source=self.source_name,
            source_record_id=record_id,
            fetched_at=datetime.now(UTC),
            raw_payload_uri=raw_payload_uri,
        )
