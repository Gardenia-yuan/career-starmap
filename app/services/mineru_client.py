"""MinerU agent API client using signed local-file uploads.

The documented workflow is:
1. POST /parse/file to create a task and receive an OSS signed URL.
2. PUT the local file bytes to that signed URL.
3. GET /parse/{task_id} until the task reaches done.
4. GET markdown_url and return the Markdown text.

The agent endpoint shown in mineru_api.md does not require an API key.
"""

from __future__ import annotations

import logging
from pathlib import Path
import time
from typing import Any, Optional
from urllib.parse import urlsplit, urlunsplit

import requests

from app.config import settings

logger = logging.getLogger(__name__)

DEFAULT_BASE_URL = "https://mineru.net/api/v1/agent"
POLL_INTERVAL_SECONDS = 3.0
MAX_POLL_ATTEMPTS = 100


class MinerUClient:
    """Client for MinerU signed-upload parsing tasks."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: int = 120,
        poll_interval: float = POLL_INTERVAL_SECONDS,
        max_poll_attempts: int = MAX_POLL_ATTEMPTS,
    ) -> None:
        # Kept only for backwards-compatible construction. The v1 agent API
        # documented for this project does not include an Authorization header.
        self.api_key = api_key or settings.mineru_api_key
        configured_base = base_url or settings.mineru_base_url or DEFAULT_BASE_URL
        self.base_url = self._normalise_base_url(configured_base)
        self.timeout = timeout
        self.poll_interval = poll_interval
        self.max_poll_attempts = max_poll_attempts
        self._session: Optional[requests.Session] = None

    @staticmethod
    def _normalise_base_url(base_url: str) -> str:
        """Accept host, v1 root, v1 agent root, or legacy v4 configuration."""
        base_url = base_url.rstrip("/")
        if base_url.endswith("/api/v1/agent"):
            return base_url
        if base_url.endswith("/api/v1"):
            return f"{base_url}/agent"

        parsed = urlsplit(base_url)
        if "/api/v4" in parsed.path:
            # Previous project configuration pointed to v4. The signed upload
            # API is on the same host under the documented v1 agent path.
            return urlunsplit((parsed.scheme, parsed.netloc, "/api/v1/agent", "", ""))
        return f"{base_url}/api/v1/agent"

    @property
    def _parse_file_url(self) -> str:
        return f"{self.base_url}/parse/file"

    @property
    def _headers(self) -> dict[str, str]:
        return {"Accept": "application/json"}

    def _get_session(self) -> requests.Session:
        if self._session is None:
            self._session = requests.Session()
        return self._session

    @staticmethod
    def _response_data(response: requests.Response, operation: str) -> dict[str, Any]:
        response.raise_for_status()
        try:
            payload = response.json()
        except ValueError as exc:
            raise RuntimeError(f"MinerU {operation}: response is not JSON") from exc
        if not isinstance(payload, dict):
            raise RuntimeError(f"MinerU {operation}: unexpected response type")
        if payload.get("code") != 0:
            raise RuntimeError(
                f"MinerU {operation}: {payload.get('msg') or payload.get('err_msg') or payload}"
            )
        data = payload.get("data")
        if not isinstance(data, dict):
            raise RuntimeError(f"MinerU {operation}: missing data object")
        return data

    def submit_file(
        self,
        file_path: str | Path,
        language: str = "ch",
        page_range: Optional[str] = None,
        enable_table: bool = True,
        is_ocr: bool = False,
        enable_formula: bool = True,
    ) -> dict[str, Any]:
        """Create a task and upload one local file to the supplied signed URL."""
        path = Path(file_path)
        if not path.is_file():
            raise FileNotFoundError(f"MinerU input file does not exist: {path}")

        payload: dict[str, Any] = {
            "file_name": path.name,
            "language": language,
            "enable_table": enable_table,
            "is_ocr": is_ocr,
            "enable_formula": enable_formula,
        }
        if page_range:
            payload["page_range"] = page_range

        response = self._get_session().post(
            self._parse_file_url,
            headers=self._headers,
            json=payload,
            timeout=self.timeout,
        )
        task = self._response_data(response, "task submission")
        task_id = task.get("task_id")
        file_url = task.get("file_url")
        if not task_id or not file_url:
            raise RuntimeError(f"MinerU task submission: missing task_id or file_url in {task}")

        with path.open("rb") as handle:
            upload_response = self._get_session().put(
                str(file_url),
                data=handle,
                timeout=self.timeout,
            )
        if upload_response.status_code not in {200, 201}:
            raise RuntimeError(
                f"MinerU signed upload failed with HTTP {upload_response.status_code}."
            )
        logger.info("MinerU upload completed: task_id=%s, file=%s", task_id, path.name)
        return task

    def get_task(self, task_id: str) -> dict[str, Any]:
        """Read the current parse state for one task."""
        response = self._get_session().get(
            f"{self.base_url}/parse/{task_id}",
            headers=self._headers,
            timeout=self.timeout,
        )
        return self._response_data(response, "task query")

    def wait_for_task(self, task_id: str) -> dict[str, Any]:
        """Poll the task until completion, failure, or configured timeout."""
        for attempt in range(self.max_poll_attempts):
            task = self.get_task(task_id)
            state = str(task.get("state", "")).lower()
            if state == "done":
                return task
            if state == "failed":
                raise RuntimeError(
                    f"MinerU extraction failed: {task.get('err_msg') or 'unknown error'}"
                )
            if attempt < self.max_poll_attempts - 1:
                time.sleep(self.poll_interval)
        raise TimeoutError(
            f"MinerU extraction did not finish after "
            f"{self.max_poll_attempts * self.poll_interval:.0f}s"
        )

    def _download_markdown(self, markdown_url: str) -> str:
        """Fetch the completed Markdown output from MinerU."""
        response = self._get_session().get(markdown_url, timeout=self.timeout)
        response.raise_for_status()
        markdown = response.text
        if not markdown.strip():
            raise RuntimeError("MinerU returned empty Markdown.")
        return markdown

    def extract(
        self,
        file_path: str | Path,
        language: str = "ch",
        page_range: Optional[str] = None,
        enable_table: bool = True,
        is_ocr: bool = False,
        enable_formula: bool = True,
    ) -> str:
        """Upload a local file to MinerU and return the parsed Markdown."""
        task = self.submit_file(
            file_path,
            language=language,
            page_range=page_range,
            enable_table=enable_table,
            is_ocr=is_ocr,
            enable_formula=enable_formula,
        )
        completed_task = self.wait_for_task(str(task["task_id"]))
        markdown_url = completed_task.get("markdown_url")
        if not markdown_url:
            raise RuntimeError(
                f"MinerU completed task has no markdown_url: {completed_task}"
            )
        return self._download_markdown(str(markdown_url))

    def close(self) -> None:
        if self._session:
            self._session.close()
            self._session = None

    def __enter__(self) -> "MinerUClient":
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()
