from abc import ABC, abstractmethod

from app.adapters.base import FetchRequest, FetchResult


class Fetcher(ABC):
    @abstractmethod
    async def fetch(self, request: FetchRequest) -> FetchResult: ...
