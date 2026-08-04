from typing import Any

from app.adapters.ashby import AshbyAdapter
from app.adapters.base import SourceAdapter
from app.adapters.boss_public import BossPublicPageAdapter
from app.adapters.configurable_html import ConfigurableHTMLAdapter, HTMLAdapterConfig
from app.adapters.file_import import FileImportAdapter
from app.adapters.generic_job_posting import GenericJobPostingAdapter
from app.adapters.github_search import GitHubSearchAdapter
from app.adapters.greenhouse import GreenhouseAdapter
from app.adapters.lever import LeverAdapter
from app.adapters.papers import ArxivAdapter, OpenAlexAdapter
from app.adapters.trend_base import TrendSourceAdapter
from app.core.config import get_settings


def build_adapter(
    source_name: str, adapter_name: str, base_url: str | None, config: dict[str, Any]
) -> SourceAdapter:
    name = adapter_name.lower()
    if name in {"greenhouse", "greenhouseadapter"}:
        return GreenhouseAdapter(
            source_name,
            config.get("api_url") or base_url or "",
            config.get("company"),
            config.get("job_keyword"),
            config.get("category_keywords"),
        )
    if name in {"lever", "leveradapter"}:
        return LeverAdapter(
            source_name,
            config.get("api_url") or base_url or "",
            config.get("team"),
            config.get("job_keyword"),
            config.get("category_keywords"),
        )
    if name in {"ashby", "ashbyadapter"}:
        return AshbyAdapter(
            source_name,
            config.get("api_url") or base_url or "",
            config.get("company"),
            config.get("job_keyword"),
            config.get("category_keywords"),
        )
    if name in {"configurable_html", "configurablehtmladapter"}:
        return ConfigurableHTMLAdapter(
            HTMLAdapterConfig.model_validate({"source_name": source_name, **config})
        )
    if name in {"generic_job_posting", "genericjobpostingadapter"}:
        return GenericJobPostingAdapter(
            source_name,
            config.get("urls") or ([base_url] if base_url else []),
            config.get("content_selectors"),
            config.get("fetcher_type", "http"),
        )
    if name in {"boss_public", "bosspublicpageadapter"}:
        return BossPublicPageAdapter(
            base_url or "",
            config.get("keywords"),
            config.get("city"),
            config.get("max_pages", 1),
            config.get("category_keywords"),
        )
    if name in {"file_import", "fileimportadapter"}:
        return FileImportAdapter(
            source_name, config.get("paths"), config.get("max_uncompressed_bytes", 104857600)
        )
    raise ValueError(f"unsupported adapter_name: {adapter_name}")


def build_trend_adapter(
    source_name: str, adapter_name: str, base_url: str | None, config: dict[str, Any]
) -> TrendSourceAdapter:
    del base_url
    name = adapter_name.lower()
    settings = get_settings()
    if name in {"github_search", "githubsearchadapter"}:
        token = settings.github_token.get_secret_value() if settings.github_token else None
        return GitHubSearchAdapter(source_name, token)
    if name in {"arxiv", "arxivadapter"}:
        return ArxivAdapter(source_name)
    if name in {"openalex", "openalexadapter"}:
        api_key = (
            settings.openalex_api_key.get_secret_value().strip()
            if settings.openalex_api_key
            else None
        )
        return OpenAlexAdapter(
            source_name,
            settings.openalex_mailto or None,
            api_key=api_key or None,
        )
    raise ValueError(f"unsupported trend adapter_name: {adapter_name}")
