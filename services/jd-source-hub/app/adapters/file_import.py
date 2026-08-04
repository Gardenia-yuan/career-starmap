import csv
import hashlib
import io
import json
import zipfile
from pathlib import PurePosixPath
from typing import Any

from app.adapters.base import DiscoveredTarget, FetchRequest, FetchResult, SourceAdapter
from app.adapters.common import make_candidate
from app.domain.errors import AdapterParseError, PayloadTooLargeError, UnsupportedContentTypeError
from app.domain.jd_record import JD_ZH_TO_EN
from app.services.hashing import stable_json
from app.services.lightweight_mapping import build_business_fields, classify_configured_themes

ALLOWED = {".csv", ".xlsx", ".json", ".jsonl"}


class FileImportAdapter(SourceAdapter):
    source_type, adapter_version, fetcher_type = "file", "2.0", "file"

    def __init__(
        self,
        source_name: str = "file_import",
        paths: list[str] | None = None,
        max_uncompressed_bytes: int = 100 * 1024 * 1024,
        max_ratio: int = 100,
        max_file_count: int = 100,
        max_zip_depth: int = 3,
    ) -> None:
        self.source_name, self.paths = source_name, paths or []
        self.max_uncompressed_bytes, self.max_ratio = max_uncompressed_bytes, max_ratio
        self.max_file_count, self.max_zip_depth = max_file_count, max_zip_depth

    async def discover(self, context: dict[str, Any]) -> list[DiscoveredTarget]:
        return [DiscoveredTarget(target=path) for path in context.get("paths", self.paths)]

    def build_fetch_request(self, target: DiscoveredTarget) -> FetchRequest:
        return FetchRequest(url=target.target, fetcher_type="file")

    def safe_zip_members(self, body: bytes) -> list[tuple[str, bytes]]:
        output: list[tuple[str, bytes]] = []
        try:
            archive = zipfile.ZipFile(io.BytesIO(body))
        except zipfile.BadZipFile as exc:
            raise AdapterParseError("invalid ZIP archive") from exc
        with archive:
            members = [member for member in archive.infolist() if not member.is_dir()]
            if len(members) > self.max_file_count:
                raise AdapterParseError("ZIP contains too many files")
            total = sum(member.file_size for member in members)
            if total > self.max_uncompressed_bytes:
                raise PayloadTooLargeError("ZIP expanded size exceeds limit")
            for member in members:
                path = PurePosixPath(member.filename)
                if path.is_absolute() or ".." in path.parts:
                    raise AdapterParseError("unsafe ZIP member path")
                if len(path.parts) > self.max_zip_depth:
                    raise AdapterParseError("ZIP nesting depth exceeds limit")
                if member.flag_bits & 0x1:
                    raise AdapterParseError("encrypted ZIP members are not allowed")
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

    @staticmethod
    def _dict_records(values: Any, name: str) -> list[dict[str, Any]]:
        records = values if isinstance(values, list) else [values]
        if not all(isinstance(item, dict) for item in records):
            raise AdapterParseError(f"{name} must contain JSON objects")
        return records

    def _parse_file(
        self, name: str, body: bytes, *, allow_legacy: bool = False
    ) -> list[dict[str, Any]]:
        suffix = PurePosixPath(name).suffix.lower()
        if suffix not in ALLOWED and not (allow_legacy and suffix in {".html", ".htm", ".txt"}):
            raise UnsupportedContentTypeError(f"unsupported upload type: {suffix or 'none'}")
        if len(body) > self.max_uncompressed_bytes:
            raise PayloadTooLargeError("uploaded file exceeds size limit")
        try:
            if suffix in {".html", ".htm"}:
                from bs4 import BeautifulSoup

                soup = BeautifulSoup(body.decode("utf-8", errors="replace"), "html.parser")
                return [
                    {
                        "title": soup.title.string if soup.title else None,
                        "description": soup.get_text(" ", strip=True),
                    }
                ]
            if suffix == ".txt":
                return [{"description": body.decode("utf-8", errors="replace")}]
            if suffix == ".json":
                return self._dict_records(json.loads(body.decode("utf-8-sig")), name)
            if suffix == ".jsonl":
                return self._dict_records(
                    [
                        json.loads(line)
                        for line in body.decode("utf-8-sig").splitlines()
                        if line.strip()
                    ],
                    name,
                )
            if suffix == ".csv":
                return self._dict_records(
                    list(csv.DictReader(io.StringIO(body.decode("utf-8-sig")))), name
                )
            from openpyxl import load_workbook  # type: ignore[import-untyped]

            workbook = load_workbook(io.BytesIO(body), read_only=True, data_only=True)
            records: list[dict[str, Any]] = []
            for sheet in workbook.worksheets:
                rows = sheet.iter_rows(values_only=True)
                headers = next(rows, None)
                if not headers:
                    continue
                names = [str(value).strip() if value is not None else "" for value in headers]
                if not all(names):
                    raise AdapterParseError(f"{name} contains a blank XLSX header")
                records.extend(
                    {header: value for header, value in zip(names, row, strict=False)}
                    for row in rows
                    if any(value is not None for value in row)
                )
            return records
        except (UnicodeDecodeError, json.JSONDecodeError, csv.Error, ValueError) as exc:
            raise AdapterParseError(f"could not parse {name}") from exc

    def parse_records(self, name: str, body: bytes) -> list[dict[str, Any]]:
        if PurePosixPath(name).suffix.lower() == ".zip":
            records: list[dict[str, Any]] = []
            for member_name, member_body in self.safe_zip_members(body):
                records.extend(self._parse_file(member_name, member_body))
            if not records:
                raise AdapterParseError("empty ZIP archive")
            return records
        return self._parse_file(name, body)

    def candidate_from_record(
        self,
        data: dict[str, Any],
        *,
        batch_id: str,
        raw_payload_uri: str,
        import_name: str,
    ):
        translated = {JD_ZH_TO_EN.get(key, key): value for key, value in data.items()}
        compatibility = {
            "job_title": translated.get("title"),
            "company_name": translated.get("company"),
            "work_location": translated.get("location"),
            "job_description": translated.get("description")
            or translated.get("full_text")
            or translated.get("text"),
            "published_date": translated.get("publish_time"),
        }
        for key, value in compatibility.items():
            if translated.get(key) in (None, ""):
                translated[key] = value
        translated = {key: None if value == "" else value for key, value in translated.items()}
        translated["source"] = self.source_name
        fields = build_business_fields(translated)
        matched, primary = classify_configured_themes(fields.job_title, fields.job_description)
        if fields.primary_category:
            matched = [fields.primary_category]
        elif primary:
            fields = fields.model_copy(update={"primary_category": primary})
        source_job_id = translated.get("source_job_id") or translated.get("id")
        source_job_id = str(source_job_id or hashlib.sha256(stable_json(data).encode()).hexdigest())
        return make_candidate(
            source_name=self.source_name,
            source_type="file",
            batch_id=batch_id,
            adapter_version=self.adapter_version,
            source_job_id=source_job_id,
            source_url=None,
            raw_payload_uri=raw_payload_uri,
            title=fields.job_title,
            company=fields.company_name,
            location=fields.work_location,
            salary=translated.get("salary"),
            publish_time=str(fields.published_date) if fields.published_date else None,
            full_text=fields.job_description,
            structured_data=data,
            metadata={"import_name": import_name},
            business_fields=fields,
            salary_currency=translated.get("salary_currency"),
            salary_interval=translated.get("salary_interval"),
            matched_categories=matched,
        )

    async def transform(
        self, target: DiscoveredTarget, result: FetchResult, batch_id: str, raw_payload_uri: str
    ):
        if PurePosixPath(target.target).suffix.lower() in {".html", ".htm", ".txt"}:
            records = self._parse_file(target.target, result.body, allow_legacy=True)
        else:
            records = self.parse_records(target.target, result.body)
        return self.candidate_from_record(
            records[0],
            batch_id=batch_id,
            raw_payload_uri=raw_payload_uri,
            import_name=target.target,
        )
