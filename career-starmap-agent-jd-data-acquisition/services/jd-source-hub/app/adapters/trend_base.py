from abc import ABC, abstractmethod
from typing import Any

from app.adapters.base import DiscoveredTarget, FetchRequest, FetchResult
from app.domain.trend_signal import TrendSignalCandidate


class TrendSourceAdapter(ABC):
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
        self,
        target: DiscoveredTarget,
        result: FetchResult,
        batch_id: str,
        raw_payload_uri: str,
    ) -> TrendSignalCandidate: ...
