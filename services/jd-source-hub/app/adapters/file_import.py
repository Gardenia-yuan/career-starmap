import csv
import io
import json
import zipfile
from pathlib import PurePosixPath
from typing import Any

from app.adapters.base import DiscoveredTarget, FetchRequest, FetchResult, SourceAdapter
from app.adapters.common import make_candidate
from app.domain.errors import AdapterParseError, PayloadTooLargeError, UnsupportedContentTypeError

ALLOWED = {".csv", ".json", ".jsonl", ".txt", ".html", ".htm", ".pdf"}


class FileImportAdapter(SourceAdapter):
    source_type, adapter_version, fetcher_type = "file", "1.0", "file"

    def __init__(
        self,
        source_name: str = "file_import",
        paths: list[str] | None = None,
        max_uncompressed_bytes: int = 100 * 1024 * 1024,
        max_ratio: int = 100,
    ) -> None:
        self.source_name, self.paths = source_name, paths or []
        self.max_uncompressed_bytes, self.max_ratio = max_uncompressed_bytes, max_ratio

    async def discover(self, context: dict[str, Any]) -> list[DiscoveredTarget]:
        return [DiscoveredTarget(target=path) for path in context.get("paths", self.paths)]

    def build_fetch_request(self, target: DiscoveredTarget) -> FetchRequest:
        return FetchRequest(url=target.target, fetcher_type="file")

    def safe_zip_members(self, body: bytes) -> list[tuple[str, bytes]]:
        output = []
        with zipfile.ZipFile(io.BytesIO(body)) as archive:
            total = sum(member.file_size for member in archive.infolist())
            if total > self.max_uncompressed_bytes:
                raise PayloadTooLargeError("ZIP expanded size exceeds limit")
            for member in archive.infolist():
                path = PurePosixPath(member.filename)
                if path.is_absolute() or ".." in path.parts:
                    raise AdapterParseError("unsafe ZIP member path")
                suffix = path.suffix.lower()
                if suffix not in ALLOWED:
                    raise UnsupportedContentTypeError(f"ZIP member type not allowed: {suffix}")
                if (
                    member.compress_size
                    and member.file_size / member.compress_size > self.max_ratio
                ):
                    raise PayloadTooLargeError("suspicious ZIP compression ratio")
                output.append((member.filename, archive.read(member)))
        return output

    def _parse(self, name: str, body: bytes) -> dict[str, Any]:
        suffix = PurePosixPath(name).suffix.lower()
        text = body.decode("utf-8", errors="replace")
        if suffix == ".json":
            value = json.loads(text)
            return value[0] if isinstance(value, list) and value else value
        if suffix == ".jsonl":
            return json.loads(next(line for line in text.splitlines() if line.strip()))
        if suffix == ".csv":
            return next(csv.DictReader(io.StringIO(text)))
        if suffix in {".html", ".htm"}:
            from bs4 import BeautifulSoup

            soup = BeautifulSoup(text, "html.parser")
            return {
                "title": soup.title.string if soup.title else None,
                "description": soup.get_text(" ", strip=True),
            }
        if suffix == ".pdf":
            from pypdf import PdfReader

            reader = PdfReader(io.BytesIO(body))
            return {
                "description": "\n".join(page.extract_text() or "" for page in reader.pages),
                "file_type": "pdf",
            }
        return {"description": text}

    async def transform(
        self, target: DiscoveredTarget, result: FetchResult, batch_id: str, raw_payload_uri: str
    ):
        if target.target.lower().endswith(".zip"):
            members = self.safe_zip_members(result.body)
            if not members:
                raise AdapterParseError("empty ZIP archive")
            name, body = members[0]
            data = self._parse(name, body)
        else:
            data = self._parse(target.target, result.body)
        return make_candidate(
            source_name=self.source_name,
            source_type="file",
            batch_id=batch_id,
            adapter_version=self.adapter_version,
            source_job_id=str(data.get("id") or "") or None,
            source_url=None,
            raw_payload_uri=raw_payload_uri,
            title=data.get("title") or data.get("job_title"),
            company=data.get("company"),
            location=data.get("location"),
            salary=data.get("salary"),
            publish_time=data.get("publish_time"),
            full_text=data.get("description") or data.get("full_text") or data.get("text"),
            structured_data=data,
            metadata={"import_name": target.target},
        )
