import json
from collections.abc import Mapping, Sequence
from typing import Any
from urllib.parse import urlsplit, urlunsplit

from app.adapters.base import DiscoveredTarget, FetchRequest, FetchResult, SourceAdapter
from app.adapters.common import make_candidate, text_from_html
from app.domain.errors import AdapterParseError
from app.services.lightweight_mapping import (
    classify_configured_themes,
    normalize_monthly_salary,
)


class AshbyAdapter(SourceAdapter):
    source_type, adapter_version, fetcher_type = "api", "2.0", "http"

    def __init__(
        self,
        source_name: str,
        api_url: str,
        company: str | None = None,
        job_keyword: str | None = None,
        category_keywords: Mapping[str, Sequence[str]] | None = None,
    ) -> None:
        self.source_name = source_name
        self.api_url = self._validate_api_url(api_url)
        self.company = company
        self.job_keyword = job_keyword
        self.category_keywords = category_keywords

    @staticmethod
    def _validate_api_url(value: str) -> str:
        parsed = urlsplit(value)
        if parsed.scheme != "https" or parsed.hostname != "api.ashbyhq.com":
            raise ValueError("Ashby api_url must use the official public api.ashbyhq.com endpoint")
        prefix = "/posting-api/job-board/"
        board = parsed.path.removeprefix(prefix).strip("/")
        if not parsed.path.startswith(prefix) or not board or "/" in board:
            raise ValueError("Ashby api_url must end with one public job-board identifier")
        return urlunsplit((parsed.scheme, parsed.netloc, f"{prefix}{board}", "", ""))

    async def discover(self, context: dict[str, Any]) -> list[DiscoveredTarget]:
        data = context.get("discovery_data", context)
        jobs = data.get("jobs", []) if isinstance(data, dict) else []
        return [
            DiscoveredTarget(
                target=str(job.get("jobUrl") or job.get("applyUrl") or self.api_url),
                source_job_id=str(job["id"]),
                metadata={"summary": job},
            )
            for job in jobs
            if job.get("id")
        ]

    def build_discovery_request(self, url: str) -> FetchRequest:
        return FetchRequest(
            url=url,
            fetcher_type="http",
            params={"includeCompensation": "true"},
        )

    def build_fetch_request(self, target: DiscoveredTarget) -> FetchRequest:
        return FetchRequest(
            url=f"{self.api_url}?includeCompensation=true",
            fetcher_type="http",
            metadata={"public_url": target.target, "source_job_id": target.source_job_id},
        )

    @staticmethod
    def _compensation(job: dict[str, Any]) -> tuple[Any, Any, str | None, str | None, Any]:
        compensation = job.get("compensation") or {}
        candidates: list[dict[str, Any]] = []
        if isinstance(compensation, dict):
            candidates.append(compensation)
            for key in ("summaryComponents", "compensationTiers"):
                items = compensation.get(key) or []
                if isinstance(items, list):
                    candidates.extend(item for item in items if isinstance(item, dict))
        salary = next(
            (
                item
                for item in candidates
                if str(item.get("compensationType", "salary")).lower() == "salary"
                and (item.get("minValue") is not None or item.get("maxValue") is not None)
            ),
            {},
        )
        return (
            salary.get("minValue"),
            salary.get("maxValue"),
            salary.get("currencyCode") or salary.get("currency"),
            str(salary.get("interval") or salary.get("period") or "").lower() or None,
            compensation,
        )

    async def transform(
        self, target: DiscoveredTarget, result: FetchResult, batch_id: str, raw_payload_uri: str
    ):
        data = json.loads(result.body)
        jobs = data.get("jobs", []) if isinstance(data, dict) else []
        job = (
            data
            if isinstance(data, dict) and data.get("id")
            else next(
                (item for item in jobs if str(item.get("id")) == str(target.source_job_id)),
                target.metadata.get("summary"),
            )
        )
        if not isinstance(job, dict):
            raise AdapterParseError("Ashby job was not present in the public board response")
        description = job.get("descriptionPlain") or text_from_html(job.get("descriptionHtml"))
        minimum, maximum, currency, interval, compensation = self._compensation(job)
        monthly_min, monthly_max = normalize_monthly_salary(minimum, maximum, interval)
        matched, primary = classify_configured_themes(
            job.get("title"),
            description,
            keyword_groups=self.category_keywords,
        )
        return make_candidate(
            source_name=self.source_name,
            source_type="api",
            batch_id=batch_id,
            adapter_version=self.adapter_version,
            source_job_id=str(job.get("id") or target.source_job_id),
            source_url=job.get("jobUrl") or job.get("applyUrl") or target.target,
            raw_payload_uri=raw_payload_uri,
            title=job.get("title"),
            company=self.company,
            location=job.get("location"),
            salary=str(compensation) if compensation else None,
            publish_time=job.get("publishedAt"),
            full_text=description,
            structured_data=job,
            metadata={"http_status": result.status_code},
            business_fields={
                "job_keyword": self.job_keyword,
                "company_name": self.company,
                "job_title": job.get("title"),
                "work_city": job.get("locationCity"),
                "work_district": job.get("locationRegion"),
                "salary_min_monthly": monthly_min,
                "salary_max_monthly": monthly_max,
                "job_description": description,
                "recruitment_type": job.get("employmentType"),
                "primary_category": primary,
                "company_location": job.get("companyLocation"),
                "work_location": job.get("location"),
                "published_date": job.get("publishedAt"),
                "closing_date": job.get("closeDate"),
                "source": self.source_name,
            },
            salary_currency=currency,
            salary_interval=interval,
            matched_categories=matched,
        )
