"""Streamlit frontend configuration."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass
class FrontendConfig:
    api_base_url: str = "http://127.0.0.1:8000"
    page_title: str = "人岗匹配与差距分析系统"
    page_icon: str = "🎯"
    layout: str = "wide"


config = FrontendConfig()
