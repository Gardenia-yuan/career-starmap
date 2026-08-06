#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""受预算、缓存和显式开关保护的 DeepSeek JSON 客户端。"""

from __future__ import annotations

import hashlib
import json
import os
import re
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Tuple


DEFAULT_PRICES_USD_PER_MILLION = {
    "deepseek-v4-flash": {"cache_hit_input": 0.0028, "cache_miss_input": 0.14, "output": 0.28},
    "deepseek-v4-pro": {"cache_hit_input": 0.003625, "cache_miss_input": 0.435, "output": 0.87},
}


def windows_user_environment(name: str) -> str:
    if os.name != "nt":
        return ""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
            value, _ = winreg.QueryValueEx(key, name)
        return str(value)
    except (FileNotFoundError, OSError):
        return ""


def parse_json_content(content: str) -> Dict[str, Any]:
    value = content.strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", value, flags=re.DOTALL | re.IGNORECASE)
    if fenced:
        value = fenced.group(1)
    parsed = json.loads(value)
    if not isinstance(parsed, dict):
        raise ValueError("模型输出必须是 JSON 对象")
    return parsed


def estimate_tokens(value: str) -> int:
    """按 DeepSeek 官方近似规则估算；最终以 API usage 为准。"""
    chinese = sum("\u4e00" <= char <= "\u9fff" for char in value)
    ascii_nonspace = sum(ord(char) < 128 and not char.isspace() for char in value)
    other = sum(ord(char) >= 128 and not ("\u4e00" <= char <= "\u9fff") and not char.isspace() for char in value)
    return max(1, round(chinese * 0.6 + ascii_nonspace * 0.3 + other * 0.6))


@dataclass(frozen=True)
class DeepSeekConfig:
    endpoint: str
    model: str
    api_key_env: str
    thinking: str = "disabled"
    timeout: int = 60
    retries: int = 2
    max_tokens: int = 800
    usd_to_cny: float = 6.8

    @classmethod
    def load(cls, path: Path) -> "DeepSeekConfig":
        data = json.loads(path.read_text(encoding="utf-8"))
        return cls(
            endpoint=str(data["endpoint"]),
            model=str(data["model"]),
            api_key_env=str(data["api_key_env"]),
            thinking=str(data.get("thinking", "disabled")),
            timeout=int(data.get("timeout", 60)),
            retries=int(data.get("retries", 2)),
            max_tokens=int(data.get("max_tokens", 800)),
            usd_to_cny=float(data.get("usd_to_cny", 6.8)),
        )

    def api_key(self) -> str:
        return os.environ.get(self.api_key_env) or windows_user_environment(self.api_key_env)


def usage_cost_usd(model: str, usage: Dict[str, Any]) -> float:
    prices = DEFAULT_PRICES_USD_PER_MILLION.get(model, DEFAULT_PRICES_USD_PER_MILLION["deepseek-v4-flash"])
    hit = int(usage.get("prompt_cache_hit_tokens") or 0)
    miss = usage.get("prompt_cache_miss_tokens")
    prompt = int(usage.get("prompt_tokens") or 0)
    miss = int(miss if miss is not None else max(prompt - hit, 0))
    output = int(usage.get("completion_tokens") or 0)
    return (
        hit * prices["cache_hit_input"]
        + miss * prices["cache_miss_input"]
        + output * prices["output"]
    ) / 1_000_000


class JsonlCache:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.rows: Dict[str, Dict[str, Any]] = {}
        if path.exists():
            with path.open("r", encoding="utf-8") as handle:
                for line in handle:
                    if not line.strip():
                        continue
                    row = json.loads(line)
                    if isinstance(row, dict) and row.get("task_hash"):
                        self.rows[str(row["task_hash"])] = row

    def get(self, task_hash: str) -> Optional[Dict[str, Any]]:
        return self.rows.get(task_hash)

    def append(self, row: Dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self.path.open("a", encoding="utf-8", newline="\n") as handle:
            handle.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
        self.rows[str(row["task_hash"])] = row


class DeepSeekJsonClient:
    def __init__(self, config: DeepSeekConfig) -> None:
        self.config = config

    def task_hash(self, system_prompt: str, task: Dict[str, Any]) -> str:
        payload = json.dumps(
            {"model": self.config.model, "system": system_prompt, "task": task},
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        return hashlib.sha256(payload.encode("utf-8")).hexdigest()

    def estimate_request_cost_cny(self, system_prompt: str, task: Dict[str, Any], expected_output_tokens: int) -> float:
        prices = DEFAULT_PRICES_USD_PER_MILLION.get(
            self.config.model, DEFAULT_PRICES_USD_PER_MILLION["deepseek-v4-flash"]
        )
        prompt = system_prompt + json.dumps(task, ensure_ascii=False, separators=(",", ":"))
        usd = (
            estimate_tokens(prompt) * prices["cache_miss_input"]
            + expected_output_tokens * prices["output"]
        ) / 1_000_000
        return usd * self.config.usd_to_cny

    def call_json(
        self,
        system_prompt: str,
        task: Dict[str, Any],
        max_tokens: Optional[int] = None,
    ) -> Tuple[Dict[str, Any], Dict[str, Any]]:
        api_key = self.config.api_key()
        if not api_key:
            raise RuntimeError(f"环境变量 {self.config.api_key_env} 未设置")
        payload = {
            "model": self.config.model,
            "temperature": 0,
            "thinking": {"type": self.config.thinking},
            "max_tokens": int(max_tokens or self.config.max_tokens),
            "response_format": {"type": "json_object"},
            "messages": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": json.dumps(task, ensure_ascii=False)},
            ],
        }
        request = urllib.request.Request(
            self.config.endpoint,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
            method="POST",
        )
        last_error: Optional[Exception] = None
        for attempt in range(self.config.retries + 1):
            try:
                with urllib.request.urlopen(request, timeout=self.config.timeout) as response:
                    raw = json.loads(response.read().decode("utf-8"))
                parsed = parse_json_content(raw["choices"][0]["message"]["content"])
                usage = dict(raw.get("usage") or {})
                usage["estimated_cost_usd"] = round(usage_cost_usd(self.config.model, usage), 8)
                usage["estimated_cost_cny"] = round(usage["estimated_cost_usd"] * self.config.usd_to_cny, 8)
                return parsed, usage
            except (KeyError, ValueError, json.JSONDecodeError, urllib.error.URLError) as exc:
                last_error = exc
                if attempt >= self.config.retries:
                    break
        raise RuntimeError(f"DeepSeek 请求失败：{last_error}")


def run_cached_tasks(
    client: DeepSeekJsonClient,
    system_prompt: str,
    tasks: Iterable[Dict[str, Any]],
    cache_path: Path,
    execute: bool,
    max_tasks: int,
    budget_cny: float,
    expected_output_tokens: int,
    concurrency: int = 1,
) -> Dict[str, Any]:
    cache = JsonlCache(cache_path)
    results: List[Dict[str, Any]] = []
    spent = 0.0
    called = cached = skipped_budget = 0
    pending: List[Tuple[Dict[str, Any], str, float]] = []
    reserved = 0.0
    for task in tasks:
        if len(results) + len(pending) >= max_tasks:
            break
        task_hash = client.task_hash(system_prompt, task)
        previous = cache.get(task_hash)
        if previous and not previous.get("error"):
            results.append(previous)
            cached += 1
            continue
        estimate = client.estimate_request_cost_cny(system_prompt, task, expected_output_tokens)
        if reserved + estimate > budget_cny:
            skipped_budget += 1
            break
        if not execute:
            results.append({"task_hash": task_hash, "task": task, "dry_run": True, "estimated_cost_cny": estimate})
            spent += estimate
            reserved += estimate
            continue
        pending.append((task, task_hash, estimate))
        reserved += estimate

    def execute_one(item: Tuple[Dict[str, Any], str, float]) -> Tuple[Dict[str, Any], float, bool]:
        task, task_hash, estimate = item
        try:
            result, usage = client.call_json(system_prompt, task, max_tokens=expected_output_tokens)
            row = {"task_hash": task_hash, "task_id": task.get("task_id"), "result": result, "usage": usage}
            return row, float(usage.get("estimated_cost_cny") or estimate), True
        except Exception as exc:  # 单条失败不应中断整个批次
            # API可能已经生成并计费但输出未通过JSON解析；至少按单次预估计入报告。
            row = {
                "task_hash": task_hash,
                "task_id": task.get("task_id"),
                "error": f"{type(exc).__name__}: {exc}",
                "estimated_cost_cny": estimate,
            }
            return row, estimate, False

    if execute and pending:
        workers = max(1, min(int(concurrency), 32, len(pending)))
        with ThreadPoolExecutor(max_workers=workers) as executor:
            executed = executor.map(execute_one, pending)
            for row, cost, succeeded in executed:
                spent += cost
                called += int(succeeded)
                cache.append(row)
                results.append(row)
    return {
        "results": results,
        "called_count": called,
        "cached_count": cached,
        "skipped_due_to_budget": skipped_budget,
        "estimated_or_actual_spent_cny": round(spent, 6),
        "execute": execute,
        "concurrency": max(1, int(concurrency)) if execute else 0,
    }
