"""LLM response preprocessing utilities.

Adapted from gen-mentor backend utils.py to work with LangChain v1 output format.
"""

from __future__ import annotations

import json
import re
from typing import Any


def extract_text_from_response(response: dict[str, Any] | str) -> str:
    """Extract plain text from a LangChain agent response (dict or string)."""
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
    """Separate thinking content from final result in LLM output."""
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
    """Parse JSON from LLM output, handling markdown code fences and partial JSON."""
    output = output.strip()

    # Remove markdown code fences
    if output.startswith("```json"):
        output = output[7:].strip()
    if output.startswith("```"):
        output = output[3:].strip()
    if output.endswith("```"):
        output = output[:-3].strip()

    # Try direct parse
    try:
        return json.loads(output)
    except json.JSONDecodeError:
        pass

    # Try extracting first { ... } block
    start = output.find("{")
    end = output.rfind("}")
    if start != -1 and end > start:
        try:
            return json.loads(output[start : end + 1])
        except json.JSONDecodeError:
            pass

    # Try extracting first [ ... ] block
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
    """Preprocess LangChain response: text extraction, think removal, JSON parsing."""
    if only_text or exclude_think or json_output:
        response = extract_text_from_response(response)

    if exclude_think:
        _, response = extract_think_and_result(response)
    elif isinstance(response, str):
        response = response.strip()

    if json_output:
        response = convert_json_output(response)

    return response


__all__ = [
    "preprocess_response",
    "extract_text_from_response",
    "extract_think_and_result",
    "convert_json_output",
]
