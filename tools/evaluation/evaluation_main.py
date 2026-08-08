#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""统一评估入口；默认只列出或展示命令，不自动运行评测。"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any, Mapping, Sequence


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_CONFIG = ROOT / "config" / "evaluation_main_v1.json"


def load_registry(path: Path) -> Mapping[str, Any]:
    payload = json.loads(path.read_text(encoding="utf-8"))
    tasks = payload.get("tasks")
    if not isinstance(tasks, dict) or not tasks:
        raise ValueError(f"评估任务登记为空: {path}")
    return payload


def command_for(task: Mapping[str, Any], passthrough: Sequence[str]) -> list[str]:
    entry = str(task["entry"])
    if task.get("entry_type") == "module":
        return [sys.executable, "-m", entry, *passthrough]
    if task.get("entry_type") == "script":
        script = (ROOT / entry).resolve()
        if ROOT not in script.parents:
            raise ValueError(f"脚本越出项目目录: {script}")
        return [sys.executable, str(script), *passthrough]
    raise ValueError(f"未知入口类型: {task.get('entry_type')}")


def print_tasks(registry: Mapping[str, Any]) -> None:
    for name, task in registry["tasks"].items():
        gates = []
        if task.get("requires_restricted_input_flag"):
            gates.append("revealed-set-confirmation")
        if task.get("requires_large_run_flag"):
            gates.append("large-run-confirmation")
        print(f"{name}\t{task['role']}\t{','.join(gates) or 'normal'}")


def parse_args(argv: Sequence[str] | None = None) -> tuple[argparse.Namespace, list[str]]:
    parser = argparse.ArgumentParser(description="统一评估入口（默认不执行）")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG))
    parser.add_argument("--list", action="store_true", help="列出保留的评估任务")
    parser.add_argument("--task", help="选择一个登记任务")
    parser.add_argument("--execute", action="store_true", help="显式执行选定任务")
    parser.add_argument("--allow-restricted-input", action="store_true")
    parser.add_argument("--allow-large-run", action="store_true")
    parser.add_argument(
        "task_args",
        nargs=argparse.REMAINDER,
        help="传给具体任务的参数；建议先用 --task <名称> -- --help",
    )
    args = parser.parse_args(argv)
    passthrough = list(args.task_args)
    if passthrough[:1] == ["--"]:
        passthrough = passthrough[1:]
    return args, passthrough


def main(argv: Sequence[str] | None = None) -> int:
    args, passthrough = parse_args(argv)
    registry = load_registry(Path(args.config).resolve())
    if args.list or not args.task:
        print_tasks(registry)
        return 0
    task = registry["tasks"].get(args.task)
    if task is None:
        raise SystemExit(f"未知评估任务: {args.task}")
    command = command_for(task, passthrough)
    plan = {
        "task": args.task,
        "role": task["role"],
        "command": command,
        "execute": bool(args.execute),
        "external_api_allowed": False,
    }
    print(json.dumps(plan, ensure_ascii=False, indent=2))
    if not args.execute:
        return 0
    if task.get("requires_restricted_input_flag") and not args.allow_restricted_input:
        raise SystemExit("该任务涉及已揭示/受限评测数据，执行时必须增加 --allow-restricted-input")
    if task.get("requires_large_run_flag") and not args.allow_large_run:
        raise SystemExit("该任务可能触发较大规模计算，执行时必须增加 --allow-large-run")
    return subprocess.run(command, cwd=ROOT, check=False).returncode


if __name__ == "__main__":
    raise SystemExit(main())
