"""MinerU cloud API client for high-accuracy PDF/Markdown extraction.

Replaces local markitdown for better layout/table/image extraction quality.
Uses the MinerU cloud service (https://mineru.net) - no local GPU required.
"""

from __future__ import annotations

import logging
import time
from pathlib import Path
from typing import Any, Optional

import requests

from app.config import settings

logger = logging.getLogger(__name__)

_POLL_INTERVAL = 2.0
_MAX_POLL_ATTEMPTS = 60


class MinerUClient:
    """REST client for the MinerU cloud PDF parsing API.

    API workflow:
        1. POST /file/upload  -> upload PDF, get file_id
        2. POST /pdf/parse    -> start parsing, get task_id
        3. GET  /pdf/result   -> poll until done, get markdown
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        base_url: Optional[str] = None,
        timeout: int = 120,
    ) -> None:
        self.api_key = api_key or settings.mineru_api_key or os.getenv("MINERU_API_KEY")
        self.base_url = (base_url or settings.mineru_base_url or os.getenv("MINERU_BASE_URL")).rstrip("/")
        self.timeout = timeout
        self._session: Optional[requests.Session] = None

    @property
    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.api_key}", "Accept": "application/json"}

    def _get_session(self) -> requests.Session:
        if self._session is None:
            self._session = requests.Session()
        return self._session

    def _upload_file(self, file_path: str | Path) -> str:
        url = f"{self.base_url}/file/upload"
        file_path = Path(file_path)
        with file_path.open("rb") as f:
            resp = self._get_session().post(
                url, headers=self._headers,
                files={"file": (file_path.name, f, "application/pdf")},
                timeout=self.timeout,
            )
        resp.raise_for_status()
        data = resp.json()
        file_id: str = data.get("data", {}).get("file_id", "")
        if not file_id:
            raise RuntimeError(f"MinerU upload: no file_id. {data}")
        logger.info("MinerU upload OK: file_id=%s", file_id)
        return file_id

    def _start_extraction(self, file_id: str) -> str:
        url = f"{self.base_url}/pdf/parse"
        payload = {"file_id": file_id, "ocr": False, "parse_mode": "auto"}
        resp = self._get_session().post(
            url, headers=self._headers, json=payload, timeout=self.timeout,
        )
        resp.raise_for_status()
        data = resp.json()
        task_id: str = data.get("data", {}).get("task_id", "")
        if not task_id:
            raise RuntimeError(f"MinerU parse: no task_id. {data}")
        logger.info("MinerU parse started: task_id=%s", task_id)
        return task_id

    def _poll_result(self, task_id: str) -> dict[str, Any]:
        url = f"{self.base_url}/pdf/result"
        for attempt in range(_MAX_POLL_ATTEMPTS):
            resp = self._get_session().get(
                url, headers=self._headers,
                params={"task_id": task_id},
                timeout=self.timeout,
            )
            resp.raise_for_status()
            body = resp.json()
            status = body.get("data", {}).get("status", "")
            if status == "done":
                logger.info("MinerU done (attempt %d)", attempt + 1)
                return body["data"]["result"]
            elif status in ("failed", "error", "exception"):
                err = body.get("data", {}).get("error") or body.get("msg", "Unknown")
                raise RuntimeError(f"MinerU parse failed: {err}")
            time.sleep(_POLL_INTERVAL)
        raise TimeoutError(f"MinerU timeout after {_MAX_POLL_ATTEMPTS * _POLL_INTERVAL}s")

    def extract(self, file_path: str | Path) -> str:
        """Upload a PDF and extract content as Markdown."""
        file_id = self._upload_file(file_path)
        task_id = self._start_extraction(file_id)
        result = self._poll_result(task_id)
        markdown = (
            result.get("markdown")
            or result.get("md_content")
            or result.get("content")
            or result.get("text")
            or ""
        )
        if not markdown:
            logger.warning("MinerU returned empty markdown: %s", result)
        return markdown

    def close(self) -> None:
        if self._session:
            self._session.close()
            self._session = None

    def __enter__(self) -> "MinerUClient":
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()
