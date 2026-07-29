"""LLM output pre-processing utilities."""

from __future__ import annotations

import json
import re
from typing import Any


def extract_text_from_response(response: dict[str, Any] | str) -> str:
    """Extract text content from a LangChain agent response."""
    if isinstance(response, str):
        return response
    if isinstance(response, dict):
        if "messages" in response and response["messages"]:
            last = response["messages"][-1]
            if hasattr(last, "content"):
                return last.content
            if isinstance(last, dict):
                return last.get("content", "")
        choices = response.get("choices", [])
        if choices:
            msg = choices[0].get("message", {})
            if msg.get("content"):
                return msg["content"]
            return choices[0].get("text", "")
    return str(response)


def extract_think_and_result(text: str) -> tuple[str, str]:
    """Separate thinking tags from main content."""
    think_match = re.search(
        r"<thinking>(.*?)</thinking>", text, re.DOTALL
    ) or re.search(r"<Thought>(.*?)</Thought>", text, re.DOTALL)
    think_content = think_match.group(1).strip() if think_match else ""
    result_content = re.sub(
        r"<thinking>.*?</thinking>|<Thought>.*?</Thought>",
        "",
        text,
        flags=re.DOTALL,
    ).strip()
    return think_content, result_content


def convert_json_output(output: str) -> dict[str, Any]:
    """Convert raw LLM output to structured JSON."""
    output = output.strip()
    if output.startswith("```json"):
        output = output[7:].strip()
    if output.startswith("```"):
        output = output[3:].strip()
    if output.endswith("```"):
        output = output[:-3].strip()

    try:
        return json.loads(output)
    except json.JSONDecodeError:
        pass

    start = output.find("{")
    end = output.rfind("}")
    if start != -1 and end > start:
        try:
            return json.loads(output[start : end + 1])
        except json.JSONDecodeError:
            pass

    start = output.find("[")
    end = output.rfind("]")
    if start != -1 and end > start:
        try:
            result = json.loads(output[start : end + 1])
            return {"result": result}
        except json.JSONDecodeError:
            pass

    raise json.JSONDecodeError("No valid JSON found in response", output, 0)


def preprocess_response(
    response: dict[str, Any] | str,
    only_text: bool = True,
    exclude_think: bool = False,
    json_output: bool = False,
) -> Any:
    """Process raw agent response into usable format."""
    if only_text or exclude_think or json_output:
        response = extract_text_from_response(response)

    if exclude_think:
        _, response = extract_think_and_result(response)

    if json_output:
        response = convert_json_output(response)

    return response
