import asyncio
import mimetypes
import os
from pathlib import Path
from urllib.parse import unquote, urlparse

from app.adapters.base import FetchRequest, FetchResult
from app.domain.errors import PayloadTooLargeError, UnsupportedContentTypeError
from app.fetchers.base import Fetcher

ALLOWED_SUFFIXES = {".json", ".jsonl", ".csv", ".txt", ".html", ".htm", ".pdf", ".zip"}


class FileFetcher(Fetcher):
    def __init__(self, allowed_root: Path | str, max_bytes: int = 50 * 1024 * 1024) -> None:
        self.allowed_root, self.max_bytes = Path(allowed_root).resolve(), max_bytes

    async def fetch(self, request: FetchRequest) -> FetchResult:
        parsed = urlparse(request.url)
        if parsed.scheme == "file":
            raw = unquote(parsed.path)
            if parsed.netloc:
                raw = f"//{parsed.netloc}{raw}"
            if os.name == "nt" and len(raw) >= 3 and raw[0] == "/" and raw[2] == ":":
                raw = raw[1:]
        else:
            raw = request.url
        path = await asyncio.to_thread(Path(raw).resolve)
        if not path.is_relative_to(self.allowed_root):
            raise AccessError("file escapes configured import root")
        if path.suffix.lower() not in ALLOWED_SUFFIXES:
            raise UnsupportedContentTypeError(f"unsupported file type: {path.suffix}")
        size = path.stat().st_size
        if size > self.max_bytes:
            raise PayloadTooLargeError("file exceeds configured maximum")
        body = await asyncio.to_thread(path.read_bytes)
        return FetchResult(
            target=request.url,
            status_code=None,
            content_type=mimetypes.guess_type(path)[0] or "application/octet-stream",
            body=body,
            final_url=path.as_uri(),
            metadata=request.metadata,
        )


class AccessError(PermissionError):
    pass
