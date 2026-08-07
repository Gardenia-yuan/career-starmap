from abc import ABC, abstractmethod
from typing import Any

from pydantic import BaseModel, Field

from app.domain.raw_jd import RawJDCandidate


class DiscoveredTarget(BaseModel):
    target: str
    source_job_id: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class FetchRequest(BaseModel):
    url: str
    method: str = "GET"
    headers: dict[str, str] = Field(default_factory=dict)
    params: dict[str, Any] = Field(default_factory=dict)
    fetcher_type: str
    metadata: dict[str, Any] = Field(default_factory=dict)


class FetchResult(BaseModel):
    target: str
    status_code: int | None = None
    content_type: str | None = None
    body: bytes
    final_url: str | None = None
    headers: dict[str, str] = Field(default_factory=dict)
    metadata: dict[str, Any] = Field(default_factory=dict)


class SourceAdapter(ABC):
    source_name: str
    source_type: str
    adapter_version: str
    fetcher_type: str

    @abstractmethod
    async def discover(self, context: dict[str, Any]) -> list[DiscoveredTarget]: ...

    def build_discovery_request(self, url: str) -> FetchRequest:
        return FetchRequest(url=url, fetcher_type=self.fetcher_type)

    @abstractmethod
    def build_fetch_request(self, target: DiscoveredTarget) -> FetchRequest: ...

    @abstractmethod
    async def transform(
        self, target: DiscoveredTarget, result: FetchResult, batch_id: str, raw_payload_uri: str
    ) -> RawJDCandidate: ...
