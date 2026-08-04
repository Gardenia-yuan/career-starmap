import json
from collections.abc import Mapping, Sequence
from typing import Any

from app.adapters.base import DiscoveredTarget, FetchRequest, FetchResult, SourceAdapter
from app.adapters.common import make_candidate, text_from_html
from app.services.lightweight_mapping import (
    classify_configured_themes,
    normalize_monthly_salary,
)


class GreenhouseAdapter(SourceAdapter):
    source_type, adapter_version, fetcher_type = "api", "2.0", "http"

    def __init__(
        self,
        source_name: str,
        api_url: str,
        company: str | None = None,
        job_keyword: str | None = None,
        category_keywords: Mapping[str, Sequence[str]] | None = None,
    ) -> None:
        self.source_name, self.api_url, self.company = source_name, api_url.rstrip("/"), company
        self.job_keyword = job_keyword
        self.category_keywords = category_keywords

    async def discover(self, context: dict[str, Any]) -> list[DiscoveredTarget]:
        data = context.get("discovery_data", context)
        jobs = data.get("jobs", []) if isinstance(data, dict) else []
        return [
            DiscoveredTarget(
                target=str(job.get("absolute_url") or f"{self.api_url}/{job['id']}"),
                source_job_id=str(job["id"]),
                metadata={"summary": job},
            )
            for job in jobs
        ]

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
        location = (
            job.get("location", {}).get("name")
            if isinstance(job.get("location"), dict)
            else job.get("location")
        )
        description = text_from_html(job.get("content"))
        metadata_values = {
            str(item.get("name", "")).strip().casefold(): item.get("value")
            for item in (job.get("metadata") or [])
            if isinstance(item, dict) and item.get("name")
        }

        def metadata_value(*names: str) -> Any:
            return next(
                (
                    metadata_values[name.casefold()]
                    for name in names
                    if name.casefold() in metadata_values
                ),
                None,
            )

        salary = job.get("salary_range") or {}
        interval = salary.get("interval") if isinstance(salary, dict) else None
        currency = salary.get("currency") if isinstance(salary, dict) else None
        monthly_min, monthly_max = normalize_monthly_salary(
            salary.get("min") if isinstance(salary, dict) else None,
            salary.get("max") if isinstance(salary, dict) else None,
            interval,
        )
        matched, primary = classify_configured_themes(
            job.get("title"), description, keyword_groups=self.category_keywords
        )
        return make_candidate(
            source_name=self.source_name,
            source_type="api",
            batch_id=batch_id,
            adapter_version=self.adapter_version,
            source_job_id=str(job.get("id") or target.source_job_id),
            source_url=job.get("absolute_url") or target.target,
            raw_payload_uri=raw_payload_uri,
            title=job.get("title"),
            company=self.company,
            location=location,
            publish_time=job.get("created_at"),
            full_text=description,
            structured_data=job,
            metadata={"http_status": result.status_code},
            business_fields={
                "job_keyword": self.job_keyword,
                "company_name": self.company,
                "job_title": job.get("title"),
                "work_city": metadata_value("work city", "city"),
                "work_district": metadata_value("work district", "district"),
                "salary_min_monthly": monthly_min,
                "salary_max_monthly": monthly_max,
                "job_description": description,
                "education_required": metadata_value("education", "学历要求"),
                "experience_required": metadata_value("experience", "要求经验"),
                "headcount": metadata_value("headcount", "招聘人数"),
                "recruitment_type": metadata_value(
                    "employment type", "recruitment type", "招聘类别"
                ),
                "primary_category": primary,
                "company_location": metadata_value("company location", "公司地点"),
                "work_location": location,
                "published_date": job.get("created_at"),
                "closing_date": job.get("close_date"),
                "source": self.source_name,
            },
            salary_currency=currency,
            salary_interval=interval,
            matched_categories=matched,
        )
