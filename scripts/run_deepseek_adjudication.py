#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""运行 DeepSeek 三分类并将通过证据校验的结果回填主流程。"""

from __future__ import annotations

import os
import argparse
import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
def windows_user_environment(name: str) -> str:
    if os.name != "nt":
        return ""
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, "Environment") as key:
            value, _ = winreg.QueryValueEx(key, name)
            return str(value)
    except FileNotFoundError:
        return ""


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="运行 DeepSeek 三分类并回填候选结果")
    parser.add_argument("--scope", choices=["sample_2022_2026", "full_2026"], default="sample_2022_2026")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    env = os.environ.copy()
    api_key = env.get("DEEPSEEK_API_KEY") or windows_user_environment("DEEPSEEK_API_KEY")
    if not api_key:
        raise SystemExit("Windows 用户环境变量 DEEPSEEK_API_KEY 尚未配置。")
    env["DEEPSEEK_API_KEY"] = api_key

    if args.scope == "full_2026":
        input_path = ROOT / "data" / "processed" / "full_2026" / "normalized_jds_2026.json"
        output_dir = ROOT / "outputs" / "full_2026" / "new_job_discovery"
        discovery_options = [
            "--target-year", "2026",
            "--min-skill-df", "20",
            "--min-edge-cooccurrence", "10",
            "--min-cluster-support", "30",
            "--min-candidate-support", "50",
        ]
    else:
        input_path = ROOT / "data" / "processed" / "sample_2022_2026" / "normalized_jds_2022_2026.json"
        output_dir = ROOT / "outputs" / "sample_2022_2026" / "new_job_discovery"
        discovery_options = []
    tasks = output_dir / "LLM语义判定任务.json"
    decisions = output_dir / "LLM语义判定结果.json"

    subprocess.run([
        sys.executable,
        str(ROOT / "src" / "discovery" / "llm_workflow.py"),
        "--tasks", str(tasks),
        "--output", str(decisions),
    ], cwd=ROOT, env=env, check=True)

    subprocess.run([
        sys.executable,
        str(ROOT / "src" / "discovery" / "new_job_discovery.py"),
        "--input", str(input_path),
        "--output-dir", str(output_dir),
        "--llm-decisions", str(decisions),
        *discovery_options,
    ], cwd=ROOT, env=env, check=True)

    print(f"完成：{args.scope} 的 DeepSeek 三分类已通过证据校验并回填候选结果。")


if __name__ == "__main__":
    main()
