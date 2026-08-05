import json
from collections.abc import Mapping, Sequence
from datetime import UTC, datetime
from typing import Any

from app.adapters.base import DiscoveredTarget, FetchRequest, FetchResult, SourceAdapter
from app.adapters.common import make_candidate, text_from_html
from app.services.lightweight_mapping import (
    classify_configured_themes,
    normalize_monthly_salary,
)


class LeverAdapter(SourceAdapter):
    source_type, adapter_version, fetcher_type = "api", "2.0", "http"

    def __init__(
        self,
        source_name: str,
        api_url: str,
        team: str | None = None,
        job_keyword: str | None = None,
        category_keywords: Mapping[str, Sequence[str]] | None = None,
    ) -> None:
        self.source_name, self.api_url, self.team = source_name, api_url.rstrip("/"), team
        self.job_keyword = job_keyword
        self.category_keywords = category_keywords

    async def discover(self, context: dict[str, Any]) -> list[DiscoveredTarget]:
        data = context.get("discovery_data", context) if isinstance(context, dict) else context
        jobs = data if isinstance(data, list) else data.get("data", [])
        return [
            DiscoveredTarget(
                target=str(job.get("hostedUrl") or f"{self.api_url}/{job['id']}"),
                source_job_id=str(job["id"]),
                metadata={"summary": job},
            )
            for job in jobs
        ]

    def build_discovery_page_request(
        self, *, offset: int = 0, limit: int = 100
    ) -> FetchRequest:
        return FetchRequest(
            url=self.api_url,
            fetcher_type="http",
            params={"mode": "json", "skip": offset, "limit": limit},
        )

    def build_fetch_request(self, target: DiscoveredTarget) -> FetchRequest:
        return FetchRequest(
            url=f"{self.api_url}/{target.source_job_id}",
            fetcher_type="http",
            metadata={"public_url": target.target},
        )

    async def transform(
        self, target: DiscoveredTarget, result: FetchResult, batch_id: str, raw_payload_uri: str
    ):
        job = json.loads(result.body)
        categories = job.get("categories") or {}
        parts = [job.get("descriptionPlain") or text_from_html(job.get("description"))]
        parts.extend(text_from_html(item.get("content")) for item in job.get("lists", []))
        description = "\n".join(filter(None, parts))
        created_at = job.get("createdAt")
        if isinstance(created_at, (int, float)):
            created_at = datetime.fromtimestamp(created_at / 1000, tz=UTC).isoformat()
        salary = job.get("salaryRange") or {}
        interval = salary.get("interval") if isinstance(salary, dict) else None
        currency = salary.get("currency") if isinstance(salary, dict) else None
        monthly_min, monthly_max = normalize_monthly_salary(
            salary.get("min") if isinstance(salary, dict) else None,
            salary.get("max") if isinstance(salary, dict) else None,
            interval,
        )
        matched, primary = classify_configured_themes(
            job.get("text"), description, keyword_groups=self.category_keywords
        )
        return make_candidate(
            source_name=self.source_name,
            source_type="api",
            batch_id=batch_id,
            adapter_version=self.adapter_version,
            source_job_id=str(job.get("id") or target.source_job_id),
            source_url=job.get("hostedUrl") or target.target,
            raw_payload_uri=raw_payload_uri,
            title=job.get("text"),
            company=self.team,
            location=categories.get("location"),
            publish_time=created_at,
            full_text=description,
            structured_data=job,
            metadata={
                "commitment": categories.get("commitment"),
                "http_status": result.status_code,
            },
            business_fields={
                "job_keyword": self.job_keyword,
                "company_name": self.team,
                "job_title": job.get("text"),
                "work_city": categories.get("city"),
                "work_district": categories.get("district"),
                "salary_min_monthly": monthly_min,
                "salary_max_monthly": monthly_max,
                "job_description": description,
                "education_required": categories.get("education"),
                "experience_required": categories.get("experience"),
                "headcount": job.get("headcount"),
                "recruitment_type": categories.get("commitment"),
                "primary_category": primary,
                "company_location": job.get("companyLocation"),
                "work_location": categories.get("location"),
                "published_date": created_at,
                "closing_date": job.get("closingAt"),
                "source": self.source_name,
            },
            salary_currency=currency,
            salary_interval=interval,
            matched_categories=matched,
        )
