"""Base Agent wrapper with JSON output support for LangChain v1.

Adapted from gen-mentor backend base_agent.py to work with LangChain v1 API.
"""

from __future__ import annotations

from typing import Any, Optional

from langchain.agents import create_agent
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import BaseMessage
from langchain_core.tools import BaseTool

from .utils import preprocess_response


class BaseAgent:
    """Agent wrapper using LangChain's create_agent with JSON output support."""

    def __init__(
        self,
        model: BaseChatModel,
        system_prompt: Optional[str] = None,
        tools: Optional[list[BaseTool]] = None,
        **kwargs: Any,
    ) -> None:
        self._model = model
        self._system_prompt = system_prompt
        self._tools = tools or []
        self._agent_kwargs = kwargs
        self._task_prompt: Optional[str] = None
        self._exclude_think = kwargs.get("exclude_think", True)
        self._json_output = kwargs.get("json_output", True)
        self._agent = self._build_agent()

    def _build_agent(self):
        return create_agent(
            model=self._model,
            tools=self._tools if self._tools else None,
            system_prompt=self._system_prompt,
        )

    def set_prompts(
        self, system_prompt: Optional[str] = None, task_prompt: Optional[str] = None
    ) -> None:
        if system_prompt is not None:
            self._system_prompt = system_prompt
        if task_prompt is not None:
            self._task_prompt = task_prompt
        self._agent = self._build_agent()

    def invoke(self, input_dict: dict[str, Any], task_prompt: Optional[str] = None) -> Any:
        effective_task_prompt = task_prompt or self._task_prompt
        if effective_task_prompt:
            formatted_input = effective_task_prompt.format(**input_dict)
        else:
            formatted_input = str(input_dict)

        full_input = {
            "messages": [{"role": "user", "content": formatted_input}],
        }

        raw_output = self._agent.invoke(full_input)

        # Extract text from the last BaseMessage in the result
        if isinstance(raw_output, dict):
            messages = raw_output.get("messages", [])
        elif hasattr(raw_output, "messages"):
            messages = list(raw_output.messages)
        else:
            messages = []

        if messages:
            last_msg = messages[-1]
            if isinstance(last_msg, BaseMessage):
                output_text = last_msg.content
            elif isinstance(last_msg, dict):
                output_text = last_msg.get("content", "")
            else:
                output_text = str(last_msg)
        else:
            output_text = str(raw_output)

        return preprocess_response(
            output_text,
            only_text=True,
            exclude_think=self._exclude_think,
            json_output=self._json_output,
        )
