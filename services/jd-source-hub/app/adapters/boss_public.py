from typing import Any

from bs4 import BeautifulSoup

from app.adapters.base import DiscoveredTarget, FetchRequest, FetchResult, SourceAdapter
from app.adapters.common import make_candidate
from app.domain.errors import (
    AccessDeniedError,
    AdapterParseError,
    AuthenticationRequiredError,
    CaptchaDetectedError,
)


class BossPublicPageAdapter(SourceAdapter):
    source_name, source_type, adapter_version, fetcher_type = (
        "boss_public",
        "browser",
        "1.0",
        "browser",
    )

    def __init__(
        self,
        base_url: str,
        keywords: list[str] | None = None,
        city: str | None = None,
        max_pages: int = 1,
    ) -> None:
        self.base_url, self.keywords, self.city, self.max_pages = (
            base_url,
            keywords or [],
            city,
            max_pages,
        )

    def _check(self, html: str) -> None:
        lowered = html.lower()
        if any(x in lowered for x in ("验证码", "captcha", "人机验证")):
            raise CaptchaDetectedError("captcha detected")
        if any(x in lowered for x in ("请登录", "登录后查看")):
            raise AuthenticationRequiredError("login required")
        if any(x in lowered for x in ("访问异常", "access denied", "forbidden")):
            raise AccessDeniedError("access denied")

    async def discover(self, context: dict[str, Any]) -> list[DiscoveredTarget]:
        html, page_url = context.get("html", ""), context.get("url", self.base_url)
        self._check(html)
        soup = BeautifulSoup(html, "html.parser")
        from urllib.parse import urljoin

        return [
            DiscoveredTarget(
                target=urljoin(page_url, str(node["href"])), source_job_id=node.get("data-job-id")
            )
            for node in soup.select("a.job-card-left, a.job-card-wrapper")
            if node.get("href")
        ]

    def build_fetch_request(self, target: DiscoveredTarget) -> FetchRequest:
        return FetchRequest(
            url=target.target,
            fetcher_type="browser",
            metadata={"wait_for_selector": ".job-detail, .job-sec-text"},
        )

    async def transform(
        self, target: DiscoveredTarget, result: FetchResult, batch_id: str, raw_payload_uri: str
    ):
        html = result.body.decode(errors="replace")
        self._check(html)
        soup = BeautifulSoup(html, "html.parser")

        def pick(selectors: list[str]) -> str | None:
            return next(
                (
                    node.get_text(" ", strip=True)
                    for selector in selectors
                    if (node := soup.select_one(selector))
                ),
                None,
            )

        title = pick(["h1", ".name"])
        description = pick([".job-sec-text", ".job-detail"])
        if not title and not description:
            raise AdapterParseError("BOSS public page structure changed")
        return make_candidate(
            source_name=self.source_name,
            source_type="browser",
            batch_id=batch_id,
            adapter_version=self.adapter_version,
            source_job_id=target.source_job_id,
            source_url=target.target,
            raw_payload_uri=raw_payload_uri,
            title=title,
            company=pick([".company-info .name", ".sider-company .name"]),
            location=pick([".location-address", ".job-address"]),
            salary=pick([".salary"]),
            full_text=description,
            metadata={"public_page": True},
        )
