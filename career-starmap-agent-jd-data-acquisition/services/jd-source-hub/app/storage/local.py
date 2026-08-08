import asyncio
import hashlib
import json
import shutil
from pathlib import Path, PurePosixPath
from typing import BinaryIO

from app.domain.errors import ObjectStorageError
from app.storage.base import ObjectStorage


class LocalObjectStorage(ObjectStorage):
    def __init__(self, root: Path | str, copy_chunk_size: int = 8 * 1024 * 1024) -> None:
        self.root = Path(root).resolve()
        self.copy_chunk_size = copy_chunk_size
        self.root.mkdir(parents=True, exist_ok=True)

    def _safe_path(self, value: str) -> Path:
        relative = value.removeprefix("local://")
        if PurePosixPath(relative).is_absolute() or ".." in PurePosixPath(relative).parts:
            raise ObjectStorageError("unsafe object path")
        path = (self.root / relative).resolve()
        if not path.is_relative_to(self.root):
            raise ObjectStorageError("object path escapes storage root")
        return path

    async def put_bytes(self, key: str, content: bytes, content_type: str) -> str:
        path = self._safe_path(key)
        try:
            await asyncio.to_thread(path.parent.mkdir, parents=True, exist_ok=True)
            await asyncio.to_thread(path.write_bytes, content)
            metadata = {
                "content_type": content_type,
                "size": len(content),
                "sha256": hashlib.sha256(content).hexdigest(),
            }
            await asyncio.to_thread(
                path.with_suffix(path.suffix + ".metadata.json").write_text,
                json.dumps(metadata),
                "utf-8",
            )
        except OSError as exc:
            raise ObjectStorageError(str(exc)) from exc
        return f"local://{key}"

    async def get_bytes(self, uri: str) -> bytes:
        try:
            return await asyncio.to_thread(self._safe_path(uri).read_bytes)
        except OSError as exc:
            raise ObjectStorageError(str(exc)) from exc

    async def put_fileobj(
        self,
        key: str,
        fileobj: BinaryIO,
        content_type: str,
        sha256: str,
    ) -> str:
        path = self._safe_path(key)

        def copy() -> None:
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("wb") as destination:
                shutil.copyfileobj(fileobj, destination, length=self.copy_chunk_size)
            metadata = {"content_type": content_type, "size": path.stat().st_size, "sha256": sha256}
            path.with_suffix(path.suffix + ".metadata.json").write_text(
                json.dumps(metadata), encoding="utf-8"
            )

        try:
            await asyncio.to_thread(copy)
        except OSError as exc:
            raise ObjectStorageError(str(exc)) from exc
        return f"local://{key}"

    async def download_to_path(self, uri: str, destination: Path, chunk_size: int) -> None:
        source = self._safe_path(uri)

        def copy() -> None:
            destination.parent.mkdir(parents=True, exist_ok=True)
            with source.open("rb") as input_file, destination.open("wb") as output_file:
                shutil.copyfileobj(input_file, output_file, length=chunk_size)

        try:
            await asyncio.to_thread(copy)
        except OSError as exc:
            raise ObjectStorageError(str(exc)) from exc
