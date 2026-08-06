import asyncio
import hashlib
import json
from pathlib import Path, PurePosixPath

from app.domain.errors import ObjectStorageError
from app.storage.base import ObjectStorage


class LocalObjectStorage(ObjectStorage):
    def __init__(self, root: Path | str) -> None:
        self.root = Path(root).resolve()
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
