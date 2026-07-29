"""LLM factory for creating model instances.

Adapted from gen-mentor backend, simplified with no Hydra dependency.
"""

from __future__ import annotations

import logging
import os
from typing import Any, Optional

from dotenv import load_dotenv
from langchain.chat_models import init_chat_model
from langchain_core.language_models import BaseChatModel

from app.config import settings

load_dotenv(override=True)

logger = logging.getLogger(__name__)


class LLMFactory:
    """Factory for creating LangChain chat model instances."""

    @staticmethod
    def create(
        model: Optional[str] = None,
        model_provider: Optional[str] = None,
        temperature: float = 0.0,
        base_url: Optional[str] = None,
        api_key: Optional[str] = None,
        **kwargs: Any,
    ) -> BaseChatModel:
        model = model or settings.chat_model
        model_provider = model_provider or "openai"
        base_url = base_url or settings.openai_base_url or os.getenv("OPENAI_BASE_URL")
        api_key = api_key or settings.openai_api_key or os.getenv("OPENAI_API_KEY")

        config_kwargs: dict[str, Any] = {
            "model": model,
            "model_provider": model_provider,
            "temperature": temperature,
            **kwargs,
        }

        if base_url:
            config_kwargs["base_url"] = base_url
        if api_key:
            config_kwargs["api_key"] = api_key
        elif base_url:
            config_kwargs["api_key"] = "dummy-key-for-local"

        return init_chat_model(**config_kwargs)
