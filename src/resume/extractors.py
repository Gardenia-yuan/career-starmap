"""Optional document-to-text extractors used before resume field extraction.

MinerU is deliberately integrated over its HTTP API instead of being imported
into the platform process.  This keeps its model/runtime dependencies out of
the lightweight API image and makes transmission of resume files an explicit
deployment choice.
"""

from __future__ import annotations

import ipaddress
import json
import math
import mimetypes
import os
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol
from urllib.parse import urlsplit

MAX_MINERU_RESPONSE_BYTES = 16 * 1024 * 1024
SUPPORTED_MINERU_BACKENDS = {"pipeline", "hybrid-engine", "vlm-engine"}
SUPPORTED_MINERU_EFFORTS = {"medium", "high"}
LOCAL_MINERU_HOSTS = {
    "localhost",
    "127.0.0.1",
    "::1",
    "mineru",
    "mineru-api",
    "host.docker.internal",
}
PRIVATE_MINERU_NETWORKS = tuple(
    ipaddress.ip_network(cidr)
    for cidr in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")
)


class DocumentExtractionError(RuntimeError):
    """A document service failed without exposing its response or URL."""


@dataclass(frozen=True)
class ExtractedDocument:
    text: str
    parser: str
    parser_version: str | None = None


class DocumentExtractor(Protocol):
    name: str

    def extract(
        self, payload: bytes, *, filename: str, max_pages: int
    ) -> ExtractedDocument:
        """Return document text without persisting the original resume."""


def environment_flag(name: str, *, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    normalized = raw.strip().lower()
    if normalized in {"1", "true", "yes", "on"}:
        return True
    if normalized in {"0", "false", "no", "off", ""}:
        return False
    raise ValueError(f"{name} must be true or false")


def _is_private_mineru_host(hostname: str) -> bool:
    normalized = hostname.rstrip(".").lower()
    if normalized in LOCAL_MINERU_HOSTS:
        return True
    try:
        address = ipaddress.ip_address(normalized)
    except ValueError:
        return False
    return address.is_loopback or any(
        address in network for network in PRIVATE_MINERU_NETWORKS
    )


class MinerUDocumentExtractor:
    """Small, bounded client for MinerU's synchronous ``/file_parse`` API."""

    name = "mineru"

    def __init__(
        self,
        base_url: str,
        *,
        backend: str = "pipeline",
        effort: str = "medium",
        timeout_seconds: float = 120.0,
        allow_remote: bool = False,
        transport: Any | None = None,
    ) -> None:
        self.base_url = self._validated_base_url(base_url, allow_remote=allow_remote)
        if backend not in SUPPORTED_MINERU_BACKENDS:
            allowed = ", ".join(sorted(SUPPORTED_MINERU_BACKENDS))
            raise ValueError(f"CAREER_MINERU_BACKEND must be one of: {allowed}")
        if effort not in SUPPORTED_MINERU_EFFORTS:
            raise ValueError("CAREER_MINERU_EFFORT must be medium or high")
        if (
            not math.isfinite(timeout_seconds)
            or timeout_seconds <= 0
            or timeout_seconds > 3600
        ):
            raise ValueError("CAREER_MINERU_TIMEOUT_SECONDS must be between 0 and 3600")
        self.backend = backend
        self.effort = effort
        self.timeout_seconds = timeout_seconds
        self.transport = transport

    @classmethod
    def from_environment(cls) -> MinerUDocumentExtractor | None:
        base_url = os.getenv("CAREER_MINERU_API_URL", "").strip()
        if not base_url:
            return None
        try:
            timeout_seconds = float(os.getenv("CAREER_MINERU_TIMEOUT_SECONDS", "120"))
        except ValueError as exc:
            raise ValueError("CAREER_MINERU_TIMEOUT_SECONDS must be numeric") from exc
        return cls(
            base_url,
            backend=os.getenv("CAREER_MINERU_BACKEND", "pipeline").strip(),
            effort=os.getenv("CAREER_MINERU_EFFORT", "medium").strip(),
            timeout_seconds=timeout_seconds,
            allow_remote=environment_flag("CAREER_MINERU_ALLOW_REMOTE"),
        )

    @staticmethod
    def _validated_base_url(base_url: str, *, allow_remote: bool) -> str:
        normalized_url = base_url.strip().rstrip("/")
        parsed = urlsplit(normalized_url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("CAREER_MINERU_API_URL must be an http(s) service URL")
        if parsed.username or parsed.password or parsed.query or parsed.fragment:
            raise ValueError(
                "CAREER_MINERU_API_URL must not contain credentials, query or fragment"
            )
        try:
            port = parsed.port
        except ValueError as exc:
            raise ValueError("CAREER_MINERU_API_URL contains an invalid port") from exc
        if port == 0:
            raise ValueError("CAREER_MINERU_API_URL contains an invalid port")
        if not allow_remote and not _is_private_mineru_host(parsed.hostname):
            raise ValueError(
                "public MinerU hosts are blocked; set CAREER_MINERU_ALLOW_REMOTE=true only "
                "after completing resume privacy review"
            )
        if (
            allow_remote
            and not _is_private_mineru_host(parsed.hostname)
            and parsed.scheme != "https"
        ):
            raise ValueError("public MinerU services must use https")
        return normalized_url

    def extract(
        self, payload: bytes, *, filename: str, max_pages: int
    ) -> ExtractedDocument:
        try:
            import httpx
        except ImportError as exc:  # pragma: no cover - guarded by runtime lockfile
            raise DocumentExtractionError(
                "MinerU HTTP client dependency is unavailable"
            ) from exc

        supplied_name = filename.replace("\x00", "").replace("\\", "/")
        suffix = Path(supplied_name).suffix.lower()
        safe_filename = (
            f"resume{suffix}" if suffix in {".pdf", ".docx"} else "resume.pdf"
        )
        mime_type = mimetypes.guess_type(safe_filename)[0] or "application/octet-stream"
        request_data = {
            "lang_list": "ch",
            "backend": self.backend,
            "effort": self.effort,
            "parse_method": "auto",
            "formula_enable": "false",
            "table_enable": "true",
            "image_analysis": "false",
            "return_md": "true",
            "return_middle_json": "false",
            "return_model_output": "false",
            "return_content_list": "true",
            "return_images": "false",
            "response_format_zip": "false",
            "return_original_file": "false",
            "client_side_output_generation": "false",
            "start_page_id": "0",
            "end_page_id": str(max(0, max_pages - 1)),
        }
        timeout = httpx.Timeout(
            self.timeout_seconds,
            connect=min(5.0, self.timeout_seconds),
        )
        try:
            with (
                httpx.Client(
                    timeout=timeout,
                    follow_redirects=False,
                    trust_env=False,
                    transport=self.transport,
                ) as client,
                client.stream(
                    "POST",
                    f"{self.base_url}/file_parse",
                    data=request_data,
                    files={"files": (safe_filename, payload, mime_type)},
                    headers={"Accept": "application/json"},
                ) as response,
            ):
                body = self._read_bounded_response(response)
                status_code = response.status_code
        except (httpx.HTTPError, httpx.InvalidURL) as exc:
            raise DocumentExtractionError("MinerU service request failed") from exc

        if status_code != 200:
            raise DocumentExtractionError(f"MinerU service returned HTTP {status_code}")
        try:
            result = json.loads(body)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise DocumentExtractionError(
                "MinerU service returned invalid JSON"
            ) from exc
        if not isinstance(result, Mapping):
            raise DocumentExtractionError(
                "MinerU service returned an invalid result envelope"
            )

        text = self._document_text(result, safe_filename).strip()
        if not text:
            raise DocumentExtractionError(
                "MinerU service returned no usable document text"
            )
        version = self._find_version(result)
        return ExtractedDocument(text=text, parser=self.name, parser_version=version)

    @staticmethod
    def _read_bounded_response(response: Any) -> bytes:
        chunks: list[bytes] = []
        total = 0
        for chunk in response.iter_bytes():
            total += len(chunk)
            if total > MAX_MINERU_RESPONSE_BYTES:
                raise DocumentExtractionError("MinerU response exceeded the size limit")
            chunks.append(chunk)
        return b"".join(chunks)

    @classmethod
    def _document_text(cls, payload: Mapping[str, Any], filename: str) -> str:
        candidates: list[Any] = [payload]
        for container_name in ("results", "result", "data", "files", "outputs"):
            container = payload.get(container_name)
            if isinstance(container, Mapping):
                for key in (filename, Path(filename).stem):
                    if key in container:
                        candidates.insert(0, container[key])
                candidates.extend(container.values())
            elif container is not None:
                candidates.append(container)

        for candidate in candidates:
            text = cls._text_from_candidate(candidate)
            if text:
                return text
        return ""

    @classmethod
    def _text_from_candidate(cls, candidate: Any) -> str:
        if not isinstance(candidate, Mapping):
            return ""
        for key in ("md_content", "markdown", "markdown_content", "text"):
            value = candidate.get(key)
            if isinstance(value, str) and value.strip():
                return value
        content_list = candidate.get("content_list")
        if isinstance(content_list, str):
            try:
                content_list = json.loads(content_list)
            except json.JSONDecodeError:
                return ""
        if isinstance(content_list, list):
            return "\n".join(
                cls._content_block_text(item) for item in content_list
            ).strip()
        return ""

    @classmethod
    def _content_block_text(cls, block: Any) -> str:
        if isinstance(block, str):
            return block.strip()
        if not isinstance(block, Mapping):
            return ""
        parts: list[str] = []
        for key in ("text", "content", "markdown", "html", "table_body"):
            value = block.get(key)
            if isinstance(value, str) and value.strip():
                parts.append(value.strip())
                break
        for key in (
            "blocks",
            "children",
            "items",
            "table_caption",
            "table_footnote",
            "image_caption",
            "image_footnote",
        ):
            nested = block.get(key)
            if isinstance(nested, list):
                parts.extend(cls._content_block_text(item) for item in nested)
        return "\n".join(part for part in parts if part)

    @staticmethod
    def _find_version(payload: Mapping[str, Any]) -> str | None:
        for key in ("version", "mineru_version", "_version_name"):
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                return (
                    "".join(
                        character for character in value if character.isprintable()
                    )[:80].strip()
                    or None
                )
        return None
