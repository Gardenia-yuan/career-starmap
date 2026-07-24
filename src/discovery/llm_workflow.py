#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""执行新岗位 Workflow 中的可选 LLM 语义任务。

支持 OpenAI-compatible ``/chat/completions`` 接口。主算法默认只生成任务，不调用网络；
配置模型后可用本脚本处理 ``LLM语义判定任务.json`` 或 ``LLM岗位定义任务.json``。
"""

from __future__ import annotations

import argparse
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List


SCRIPT_DIR = Path(__file__).resolve().parent
WORKSPACE_ROOT = SCRIPT_DIR.parents[1]
DEFAULT_CONFIG = WORKSPACE_ROOT / "config" / "llm.deepseek.json"

SYSTEM_PROMPT = """你是招聘岗位能力分析助手。你只能依据输入的结构化能力项和JD证据作答。
不得新增证据中不存在的技能、职责、场景或统计数字。输出必须是单个合法JSON对象，不要输出Markdown。"""


def load_tasks(path: Path) -> List[Dict[str, Any]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list):
        raise ValueError("任务文件必须是 JSON 数组")
    return [row for row in data if isinstance(row, dict)]


def parse_json_content(content: str) -> Dict[str, Any]:
    text = content.strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    if fenced:
        text = fenced.group(1)
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("模型输出必须是 JSON 对象")
    return data


def call_chat_completion(
    endpoint: str,
    api_key: str,
    model: str,
    task: Dict[str, Any],
    timeout: int,
    thinking: str,
    max_tokens: int,
) -> Dict[str, Any]:
    payload = {
        "model": model,
        "temperature": 0,
        "thinking": {"type": thinking},
        "max_tokens": max_tokens,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": json.dumps(task, ensure_ascii=False)},
        ],
    }
    request = urllib.request.Request(
        endpoint,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=timeout) as response:
        result = json.loads(response.read().decode("utf-8"))
    content = result["choices"][0]["message"]["content"]
    parsed = parse_json_content(content)
    parsed.setdefault("candidate_id", task.get("candidate_id"))
    parsed.setdefault("model", model)
    return parsed


def run_tasks(
    tasks: List[Dict[str, Any]],
    endpoint: str,
    api_key: str,
    model: str,
    timeout: int = 60,
    retries: int = 2,
    thinking: str = "disabled",
    max_tokens: int = 4096,
) -> List[Dict[str, Any]]:
    results = []
    for task in tasks:
        last_error: Exception | None = None
        for attempt in range(retries + 1):
            try:
                results.append(call_chat_completion(endpoint, api_key, model, task, timeout, thinking, max_tokens))
                last_error = None
                break
            except (KeyError, ValueError, json.JSONDecodeError, urllib.error.URLError) as exc:
                last_error = exc
                if attempt < retries:
                    time.sleep(1 + attempt)
        if last_error is not None:
            results.append({
                "candidate_id": task.get("candidate_id"),
                "error": f"{type(last_error).__name__}: {last_error}",
                "model": model,
            })
    return results


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="执行可选的新岗位 LLM 语义任务")
    parser.add_argument("--tasks", required=True, help="LLM 任务 JSON 文件")
    parser.add_argument("--output", required=True, help="LLM 结果 JSON 文件")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG), help="无密钥 LLM 配置 JSON")
    parser.add_argument("--endpoint", help="覆盖配置中的 chat/completions 地址")
    parser.add_argument("--model", help="覆盖配置中的模型名称")
    parser.add_argument("--api-key-env", help="覆盖保存 API Key 的环境变量名")
    parser.add_argument("--timeout", type=int, help="覆盖请求超时秒数")
    parser.add_argument("--retries", type=int, help="覆盖失败重试次数")
    return parser.parse_args()


def load_runtime_config(path: Path) -> Dict[str, Any]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("LLM 配置文件必须是 JSON 对象")
    required = {"endpoint", "model", "api_key_env"}
    missing = required - set(data)
    if missing:
        raise ValueError(f"LLM 配置缺少字段：{sorted(missing)}")
    return data


def main() -> None:
    args = parse_args()
    config = load_runtime_config(Path(args.config))
    endpoint = args.endpoint or str(config["endpoint"])
    model = args.model or str(config["model"])
    api_key_env = args.api_key_env or str(config["api_key_env"])
    timeout = args.timeout if args.timeout is not None else int(config.get("timeout", 60))
    retries = args.retries if args.retries is not None else int(config.get("retries", 2))
    thinking = str(config.get("thinking", "disabled"))
    max_tokens = int(config.get("max_tokens", 4096))
    api_key = os.environ.get(api_key_env)
    if not api_key:
        raise SystemExit(f"环境变量 {api_key_env} 未设置")
    tasks = load_tasks(Path(args.tasks))
    results = run_tasks(tasks, endpoint, api_key, model, timeout, retries, thinking, max_tokens)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"task_count": len(tasks), "result_count": len(results), "output": str(output)}, ensure_ascii=False))


if __name__ == "__main__":
    main()
