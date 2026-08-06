from abc import ABC, abstractmethod
from pathlib import Path
from typing import BinaryIO


class ObjectStorage(ABC):
    @abstractmethod
    async def put_bytes(self, key: str, content: bytes, content_type: str) -> str: ...

    @abstractmethod
    async def get_bytes(self, uri: str) -> bytes: ...

    @abstractmethod
    async def put_fileobj(
        self,
        key: str,
        fileobj: BinaryIO,
        content_type: str,
        sha256: str,
    ) -> str: ...

    @abstractmethod
    async def download_to_path(
        self, uri: str, destination: Path, chunk_size: int
    ) -> None: ...
