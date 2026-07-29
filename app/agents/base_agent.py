"""Base Agent wrapper with JSON output and validation.

Adapted from gen-mentor backend base_agent.py.
"""

from __future__ import annotations

from typing import Any, Optional

from langchain.agents import create_react_agent
from langchain_core.language_models import BaseChatModel
from langchain_core.prompts import ChatPromptTemplate, MessagesPlaceholder
from langchain_core.tools import BaseTool

from .utils import preprocess_response

_VALID_AGENT_KWARGS = frozenset({
    "max_iterations",
    "early_stopping_method",
    "handle_parsing_errors",
    "return_intermediate_steps",
    "verbose",
})


class BaseAgent:
    """ReAct agent with structured JSON output and Pydantic validation."""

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
        self._agent_kwargs = {k: v for k, v in kwargs.items() if k in _VALID_AGENT_KWARGS}
        self._task_prompt: Optional[str] = None
        self._exclude_think = kwargs.get("exclude_think", True)
        self._json_output = kwargs.get("json_output", True)
        self._agent = self._build_agent()

    def _build_agent(self):
        prompt = ChatPromptTemplate.from_messages([
            ("system", self._system_prompt or ""),
            ("human", "{input}"),
            MessagesPlaceholder(variable_name="agent_scratchpad", optional=True),
        ])
        return create_react_agent(
            llm=self._model,
            tools=self._tools,
            prompt=prompt,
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
            "input": formatted_input,
        }

        raw_output = self._agent.invoke(full_input)

        if isinstance(raw_output, dict):
            output_text = raw_output.get("output", "")
        else:
            output_text = str(raw_output)

        return preprocess_response(
            output_text,
            only_text=True,
            exclude_think=self._exclude_think,
            json_output=self._json_output,
        )
