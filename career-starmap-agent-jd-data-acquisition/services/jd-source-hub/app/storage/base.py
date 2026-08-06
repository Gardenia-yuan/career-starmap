from abc import ABC, abstractmethod


class ObjectStorage(ABC):
    @abstractmethod
    async def put_bytes(self, key: str, content: bytes, content_type: str) -> str: ...

    @abstractmethod
    async def get_bytes(self, uri: str) -> bytes: ...
