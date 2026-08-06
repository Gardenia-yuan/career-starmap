import json
from collections.abc import Mapping, Sequence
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
from app.services.lightweight_mapping import classify_configured_themes, parse_salary_range


class BossPublicPageAdapter(SourceAdapter):
    source_name, source_type, adapter_version, fetcher_type = (
        "boss_public",
        "html",
        "2.0",
        "scrapling",
    )

    def __init__(
        self,
        base_url: str,
        keywords: list[str] | None = None,
        city: str | None = None,
        max_pages: int = 1,
        category_keywords: Mapping[str, Sequence[str]] | None = None,
    ) -> None:
        self.base_url, self.keywords, self.city, self.max_pages = (
            base_url,
            keywords or [],
            city,
            max_pages,
        )
        self.category_keywords = category_keywords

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
            fetcher_type="scrapling",
            metadata={"public_page": True, "robots_policy": "respect"},
        )

    async def transform(
        self, target: DiscoveredTarget, result: FetchResult, batch_id: str, raw_payload_uri: str
    ):
        if result.status_code == 401:
            raise AuthenticationRequiredError("login required")
        if result.status_code == 403:
            raise AccessDeniedError("access denied")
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
        structured_data: dict[str, Any] = {}
        for node in soup.select('script[type="application/ld+json"]'):
            try:
                value = json.loads(node.get_text(strip=True))
            except (TypeError, json.JSONDecodeError):
                continue
            if isinstance(value, dict) and value.get("@type") == "JobPosting":
                structured_data = value
                break

        company = pick([".company-info .name", ".sider-company .name"])
        location = pick([".location-address", ".job-address"])
        salary_text = pick([".salary"])
        salary_min, salary_max, currency, interval = parse_salary_range(salary_text)
        education = pick([".education", ".job-info .text-orange + span"])
        experience = pick([".experience", ".job-info .text-orange"])
        matched, primary = classify_configured_themes(
            title, description, keyword_groups=self.category_keywords
        )
        return make_candidate(
            source_name=self.source_name,
            source_type="html",
            batch_id=batch_id,
            adapter_version=self.adapter_version,
            source_job_id=target.source_job_id,
            source_url=target.target,
            raw_payload_uri=raw_payload_uri,
            title=title,
            company=company,
            location=location,
            salary=salary_text,
            full_text=description,
            structured_data=structured_data,
            metadata={"public_page": True},
            business_fields={
                "job_keyword": ", ".join(self.keywords) or None,
                "company_name": company,
                "job_title": title,
                "work_city": pick([".job-city", "[data-city-name]"]),
                "work_district": pick([".job-district", "[data-district-name]"]),
                "salary_min_monthly": salary_min,
                "salary_max_monthly": salary_max,
                "job_description": description,
                "education_required": education,
                "experience_required": experience,
                "headcount": pick([".headcount", ".recruit-number"]),
                "recruitment_type": pick([".job-type", ".employment-type"]),
                "primary_category": primary,
                "company_location": pick([".company-address"]),
                "work_location": location,
                "published_date": pick(["time.published", ".job-publish-time"]),
                "closing_date": pick(["time.closing", ".job-closing-time"]),
                "source": self.source_name,
            },
            salary_currency=currency,
            salary_interval=interval,
            matched_categories=matched,
        )
