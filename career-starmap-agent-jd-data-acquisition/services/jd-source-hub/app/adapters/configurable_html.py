from typing import Any, Literal
from urllib.parse import urljoin

import yaml
from bs4 import BeautifulSoup, Tag
from pydantic import BaseModel, Field, HttpUrl

from app.adapters.base import DiscoveredTarget, FetchRequest, FetchResult, SourceAdapter
from app.adapters.common import make_candidate


class ListPageConfig(BaseModel):
    url: HttpUrl
    job_link_selectors: list[str] = Field(min_length=1)


class PaginationConfig(BaseModel):
    next_page_selectors: list[str] = Field(default_factory=list)
    max_pages: int = Field(default=10, ge=1, le=100)


class DetailPageConfig(BaseModel):
    title: list[str] = Field(min_length=1)
    company: list[str] = Field(default_factory=list)
    location: list[str] = Field(default_factory=list)
    salary: list[str] = Field(default_factory=list)
    publish_time: list[str] = Field(default_factory=list)
    description: list[str] = Field(min_length=1)


class HTMLAdapterConfig(BaseModel):
    source_name: str = Field(pattern=r"^[a-zA-Z0-9_-]+$")
    source_type: str = "html"
    fetcher_type: Literal["http", "scrapling"] = "http"
    default_company: str | None = None
    list_page: ListPageConfig
    pagination: PaginationConfig = Field(default_factory=PaginationConfig)
    detail_page: DetailPageConfig
    remove: list[str] = Field(default_factory=list)

    @classmethod
    def from_yaml(cls, value: str) -> "HTMLAdapterConfig":
        data = yaml.safe_load(value)
        if not isinstance(data, dict):
            raise ValueError("YAML root must be a mapping")
        return cls.model_validate(data)


def first_node(soup: BeautifulSoup | Tag, selectors: list[str]) -> Tag | None:
    for selector in selectors:
        node = soup.select_one(selector)
        if isinstance(node, Tag) and node.get_text(" ", strip=True):
            return node
    return None


class ConfigurableHTMLAdapter(SourceAdapter):
    source_type, adapter_version, fetcher_type = "html", "1.0", "http"

    def __init__(self, config: HTMLAdapterConfig) -> None:
        self.config, self.source_name = config, config.source_name
        self.fetcher_type = config.fetcher_type

    async def discover(self, context: dict[str, Any]) -> list[DiscoveredTarget]:
        pages = context.get("pages") or [(str(self.config.list_page.url), context.get("html", ""))]
        targets: dict[str, DiscoveredTarget] = {}
        max_pages = self.config.pagination.max_pages
        for page_url, html in pages[:max_pages]:
            soup = BeautifulSoup(html, "html.parser")
            for selector in self.config.list_page.job_link_selectors:
                for node in soup.select(selector):
                    href = node.get("href")
                    if href:
                        absolute = urljoin(page_url, str(href))
                        targets[absolute] = DiscoveredTarget(
                            target=absolute,
                            metadata={"listing_title": node.get_text(" ", strip=True)},
                        )
        return list(targets.values())

    def discover_next_page(self, page_url: str, html: str) -> str | None:
        node = first_node(
            BeautifulSoup(html, "html.parser"), self.config.pagination.next_page_selectors
        )
        return urljoin(page_url, str(node.get("href"))) if node and node.get("href") else None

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
        for selector in self.config.remove:
            for node in soup.select(selector):
                node.decompose()
        detail = self.config.detail_page

        def get_text(selectors: list[str]) -> str | None:
            node = first_node(soup, selectors)
            return node.get_text(" ", strip=True) if node else None

        description_node = first_node(soup, detail.description)
        return make_candidate(
            source_name=self.source_name,
            source_type="html",
            batch_id=batch_id,
            adapter_version=self.adapter_version,
            source_job_id=target.source_job_id,
            source_url=target.target,
            raw_payload_uri=raw_payload_uri,
            title=get_text(detail.title),
            company=get_text(detail.company) or self.config.default_company,
            location=get_text(detail.location),
            salary=get_text(detail.salary),
            publish_time=get_text(detail.publish_time),
            full_text=description_node.get_text(" ", strip=True) if description_node else None,
            metadata={"description_html": str(description_node) if description_node else None},
        )
