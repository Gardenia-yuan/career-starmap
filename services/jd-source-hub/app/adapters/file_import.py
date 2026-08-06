import csv
import hashlib
import io
import json
import zipfile
from collections.abc import Iterator
from pathlib import Path, PurePosixPath
from typing import Any

from app.adapters.base import DiscoveredTarget, FetchRequest, FetchResult, SourceAdapter
from app.adapters.common import make_candidate
from app.domain.errors import AdapterParseError, PayloadTooLargeError, UnsupportedContentTypeError
from app.domain.jd_record import JD_ZH_TO_EN
from app.services.hashing import stable_json
from app.services.lightweight_mapping import build_business_fields, classify_configured_themes

ALLOWED = {".csv", ".xlsx", ".json", ".jsonl"}
ImportValue = dict[str, Any] | AdapterParseError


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
    def _json_records(value: Any, name: str) -> list[dict[str, Any]]:
        records = value if isinstance(value, list) else [value]
        if not all(isinstance(item, dict) for item in records):
            raise AdapterParseError(f"{name} must contain JSON objects")
        return records

    def _iter_file(
        self, name: str, body: bytes, *, allow_legacy: bool = False
    ) -> Iterator[tuple[int, ImportValue]]:
        suffix = PurePosixPath(name).suffix.lower()
        if suffix not in ALLOWED and not (allow_legacy and suffix in {".html", ".htm", ".txt"}):
            raise UnsupportedContentTypeError(f"unsupported upload type: {suffix or 'none'}")
        if len(body) > self.max_uncompressed_bytes:
            raise PayloadTooLargeError("uploaded file exceeds size limit")
        if suffix in {".html", ".htm"}:
            from bs4 import BeautifulSoup

            soup = BeautifulSoup(body.decode("utf-8", errors="replace"), "html.parser")
            yield (
                1,
                {
                    "title": soup.title.string if soup.title else None,
                    "description": soup.get_text(" ", strip=True),
                },
            )
            return
        if suffix == ".txt":
            yield 1, {"description": body.decode("utf-8", errors="replace")}
            return
        if suffix == ".jsonl":
            try:
                text = body.decode("utf-8-sig")
            except UnicodeDecodeError:
                yield 1, AdapterParseError(f"could not decode {name}")
                return
            for row_number, line in enumerate(io.StringIO(text), start=1):
                if not line.strip():
                    continue
                try:
                    value = json.loads(line)
                    if not isinstance(value, dict):
                        raise ValueError("JSONL row must be an object")
                    yield row_number, value
                except (json.JSONDecodeError, ValueError):
                    yield row_number, AdapterParseError(f"could not parse {name} row")
            return
        if suffix == ".csv":
            try:
                reader = csv.DictReader(io.StringIO(body.decode("utf-8-sig")))
                for row_number, value in enumerate(reader, start=2):
                    yield row_number, dict(value)
            except (UnicodeDecodeError, csv.Error):
                yield 1, AdapterParseError(f"could not parse {name}")
            return
        if suffix == ".json":
            try:
                values = self._json_records(json.loads(body.decode("utf-8-sig")), name)
            except (UnicodeDecodeError, json.JSONDecodeError, ValueError, AdapterParseError):
                yield 1, AdapterParseError(f"could not parse {name}")
                return
            for row_number, value in enumerate(values, start=1):
                yield row_number, value
            return
        from openpyxl import load_workbook  # type: ignore[import-untyped]

        try:
            workbook = load_workbook(io.BytesIO(body), read_only=True, data_only=True)
            output_row = 1
            for sheet in workbook.worksheets:
                rows = sheet.iter_rows(values_only=True)
                headers = next(rows, None)
                if not headers:
                    continue
                names = [str(value).strip() if value is not None else "" for value in headers]
                if not all(names):
                    raise ValueError("blank XLSX header")
                for row in rows:
                    if not any(value is not None for value in row):
                        continue
                    output_row += 1
                    yield (
                        output_row,
                        {header: value for header, value in zip(names, row, strict=False)},
                    )
        except ValueError:
            yield 1, AdapterParseError(f"could not parse {name}")

    def iter_records(self, name: str, body: bytes) -> Iterator[tuple[int, ImportValue]]:
        if PurePosixPath(name).suffix.lower() != ".zip":
            yield from self._iter_file(name, body)
            return
        output_row = 0
        for member_name, member_body in self.safe_zip_members(body):
            for _, value in self._iter_file(member_name, member_body):
                output_row += 1
                yield output_row, value
        if output_row == 0:
            raise AdapterParseError("empty ZIP archive")

    def iter_records_path(
        self, name: str, path: Path, start_after: int = 0
    ) -> Iterator[tuple[int, ImportValue]]:
        suffix = PurePosixPath(name).suffix.lower()
        committed = max(0, start_after)
        if suffix == ".csv":
            reader = None
            try:
                with path.open("r", encoding="utf-8-sig", newline="") as input_file:
                    reader = csv.DictReader(input_file)
                    for record_index, value in enumerate(reader, start=1):
                        if record_index <= committed:
                            continue
                        yield reader.line_num, dict(value)
            except (UnicodeDecodeError, csv.Error):
                yield (
                    reader.line_num if reader is not None else 1,
                    AdapterParseError(f"could not parse {name}"),
                )
            return
        if suffix == ".jsonl":
            row_number = 0
            record_index = 0
            try:
                with path.open("r", encoding="utf-8-sig") as input_file:
                    for row_number, line in enumerate(input_file, start=1):
                        if not line.strip():
                            continue
                        record_index += 1
                        if record_index <= committed:
                            continue
                        try:
                            value = json.loads(line)
                            if not isinstance(value, dict):
                                raise ValueError("JSONL row must be an object")
                            yield row_number, value
                        except (json.JSONDecodeError, ValueError):
                            yield row_number, AdapterParseError(f"could not parse {name} row")
            except UnicodeDecodeError:
                yield row_number or 1, AdapterParseError(f"could not decode {name}")
            return
        if path.stat().st_size > self.max_uncompressed_bytes:
            raise PayloadTooLargeError("uploaded file exceeds size limit")
        for record_index, item in enumerate(self.iter_records(name, path.read_bytes()), start=1):
            if record_index > committed:
                yield item

    def parse_records(self, name: str, body: bytes) -> list[dict[str, Any]]:
        records: list[dict[str, Any]] = []
        for _, value in self.iter_records(name, body):
            if isinstance(value, AdapterParseError):
                raise value
            records.append(value)
        return records

    def candidate_from_record(
        self,
        data: dict[str, Any],
        *,
        batch_id: str,
        raw_payload_uri: str,
        import_name: str,
        row_number: int = 1,
        dataset_id: str = "legacy",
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
        provided_id = translated.get("source_job_id") or translated.get("id")
        fallback = hashlib.sha256(
            stable_json(
                {
                    "company": fields.company_name,
                    "title": fields.job_title,
                    "location": fields.work_location,
                    "published_date": fields.published_date,
                    "row_number": row_number,
                }
            ).encode()
        ).hexdigest()
        source_job_id = f"{dataset_id}:{provided_id or fallback}"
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
            metadata={
                "import_name": import_name,
                "dataset_id": dataset_id,
                "row_number": row_number,
            },
            business_fields=fields,
            salary_currency=translated.get("salary_currency"),
            salary_interval=translated.get("salary_interval"),
            matched_categories=matched,
        )

    async def transform(
        self, target: DiscoveredTarget, result: FetchResult, batch_id: str, raw_payload_uri: str
    ):
        if PurePosixPath(target.target).suffix.lower() in {".html", ".htm", ".txt"}:
            records = list(self._iter_file(target.target, result.body, allow_legacy=True))
        else:
            records = list(self.iter_records(target.target, result.body))
        if not records or isinstance(records[0][1], AdapterParseError):
            raise AdapterParseError(f"could not parse {target.target}")
        row_number, record = records[0]
        assert isinstance(record, dict)
        return self.candidate_from_record(
            record,
            batch_id=batch_id,
            raw_payload_uri=raw_payload_uri,
            import_name=target.target,
            row_number=row_number,
        )
