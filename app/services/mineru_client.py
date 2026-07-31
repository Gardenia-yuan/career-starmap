"""MinerU v4 cloud task client.

MinerU v4 receives a public source URL, creates an asynchronous extraction
task, and publishes its Markdown as full.md inside the returned ZIP archive.
It does not expose the upload/parse/result endpoints used by the former
client implementation.
"""

from __future__ import annotations

from io import BytesIO
import logging
import os
from pathlib import Path
import time
from typing import Any, Optional
from urllib.parse import urlparse
from zipfile import ZipFile

import requests

from app.config import settings

logger = logging.getLogger(__name__)

DEFAULT_BASE_URL = "https://mineru.net/api/v4"
POLL_INTERVAL_SECONDS = 2.0
MAX_POLL_ATTEMPTS = 60


class MinerUClient:
    """Client for the documented MinerU v4 extraction task API."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: int = 120,
        poll_interval: float = POLL_INTERVAL_SECONDS,
        max_poll_attempts: int = MAX_POLL_ATTEMPTS,
    ) -> None:
        self.api_key = api_key or settings.mineru_api_key or os.getenv("MINERU_API_KEY", "")
        configured_base = base_url or settings.mineru_base_url or os.getenv("MINERU_BASE_URL")
        self.base_url = self._normalise_base_url(configured_base or DEFAULT_BASE_URL)
        self.timeout = timeout
        self.poll_interval = poll_interval
        self.max_poll_attempts = max_poll_attempts
        self._session: Optional[requests.Session] = None

    @staticmethod
    def _normalise_base_url(base_url: str) -> str:
        """Accept the host, API root, or full task endpoint in configuration."""
        base_url = base_url.rstrip("/")
        task_suffix = "/extract/task"
        if base_url.endswith(task_suffix):
            return base_url[: -len(task_suffix)]
        return base_url if base_url.endswith("/api/v4") else f"{base_url}/api/v4"

    @property
    def _task_url(self) -> str:
        return f"{self.base_url}/extract/task"

    @property
    def _headers(self) -> dict[str, str]:
        if not self.api_key:
            raise RuntimeError("MinerU API key is not configured.")
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Accept": "application/json",
        }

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
        if payload.get("code", 0) != 0:
            raise RuntimeError(
                f"MinerU {operation}: {payload.get('msg') or payload.get('err_msg') or payload}"
            )
        data = payload.get("data")
        if not isinstance(data, dict):
            raise RuntimeError(f"MinerU {operation}: missing data object")
        return data

    def submit_url(self, source_url: str, model_version: str = "vlm") -> dict[str, Any]:
        """Create an extraction task for a public HTTP(S) file URL."""
        parsed = urlparse(source_url)
        if parsed.scheme not in {"http", "https"} or not parsed.netloc:
            raise ValueError("MinerU requires a public HTTP(S) source URL.")

        response = self._get_session().post(
            self._task_url,
            headers=self._headers,
            json={"url": source_url, "model_version": model_version},
            timeout=self.timeout,
        )
        data = self._response_data(response, "task submission")
        if not data.get("task_id"):
            raise RuntimeError(f"MinerU task submission: no task_id in {data}")
        return data

    def get_task(self, task_id: str) -> dict[str, Any]:
        """Read the current state of a previously submitted extraction task."""
        response = self._get_session().get(
            f"{self._task_url}/{task_id}",
            headers=self._headers,
            timeout=self.timeout,
        )
        data = self._response_data(response, "task query")
        if data.get("task_id") and data["task_id"] != task_id:
            raise RuntimeError("MinerU task query returned a mismatched task_id.")
        return data

    def wait_for_task(self, task_id: str, initial_data: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        """Poll until the task is done or reports a terminal failure."""
        data = initial_data or {}
        for attempt in range(self.max_poll_attempts):
            state = str(data.get("state", "")).lower()
            if state == "done":
                return data
            if state in {"failed", "error", "exception"}:
                raise RuntimeError(
                    f"MinerU extraction failed: {data.get('err_msg') or data.get('msg') or data}"
                )
            if attempt:
                time.sleep(self.poll_interval)
            data = self.get_task(task_id)
        raise TimeoutError(
            f"MinerU extraction did not finish after "
            f"{self.max_poll_attempts * self.poll_interval:.0f}s"
        )

    def _download_markdown(self, full_zip_url: str) -> str:
        """Download the task archive and return its full.md payload."""
        response = self._get_session().get(full_zip_url, timeout=self.timeout)
        response.raise_for_status()
        try:
            with ZipFile(BytesIO(response.content)) as archive:
                markdown_name = next(
                    (name for name in archive.namelist() if name.endswith("/full.md") or name == "full.md"),
                    None,
                )
                if markdown_name is None:
                    raise RuntimeError("MinerU result archive does not contain full.md.")
                return archive.read(markdown_name).decode("utf-8-sig")
        except RuntimeError:
            raise
        except Exception as exc:
            raise RuntimeError("MinerU result archive is invalid.") from exc

    def extract_url(self, source_url: str, model_version: str = "vlm") -> str:
        """Extract Markdown from one public document URL."""
        initial_data = self.submit_url(source_url, model_version=model_version)
        task = self.wait_for_task(initial_data["task_id"], initial_data)
        full_zip_url = task.get("full_zip_url")
        if not full_zip_url:
            raise RuntimeError(f"MinerU completed task has no full_zip_url: {task}")
        markdown = self._download_markdown(str(full_zip_url))
        if not markdown.strip():
            raise RuntimeError("MinerU result full.md is empty.")
        return markdown

    def extract(self, source: str | Path) -> str:
        """Extract a public URL; local paths require an object-storage upload first."""
        source_value = str(source)
        parsed = urlparse(source_value)
        if parsed.scheme in {"http", "https"} and parsed.netloc:
            return self.extract_url(source_value)
        raise ValueError(
            "MinerU v4 requires a public HTTP(S) URL. "
            "A local uploaded file must be stored in object storage before using MinerU."
        )

    def close(self) -> None:
        if self._session:
            self._session.close()
            self._session = None

    def __enter__(self) -> "MinerUClient":
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()
