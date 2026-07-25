"""岗位定义 RAG 的 CSV 建库与交付文件导出。"""

from __future__ import annotations

import csv
import json
import os
from pathlib import Path
from typing import TYPE_CHECKING, Any, Iterable, Sequence

from .models import JobDefinition

if TYPE_CHECKING:
    from .evidence_store import EvidenceStore

from datetime import datetime

import re


def _debug_log_path(filename: str) -> Path | None:
    """Return an explicitly configured debug path; logging is off by default."""

    directory = os.getenv("RAG_DEBUG_LOG_DIR", "").strip()
    if not directory:
        return None
    path = Path(directory).expanduser().resolve() / filename
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


def build_evidence_store_from_csv(
    paths: Sequence[str | Path],
    *,
    max_rows: int | None = 5000,
    years: Iterable[str] | None = None,
    **store_kwargs: Any
) -> EvidenceStore:
    from loader.csv_loader import CSVJobLoader
    from .evidence_store import EvidenceStore

    return EvidenceStore(CSVJobLoader().iter_records(paths, max_rows=max_rows, years=set(years) if years else None), **store_kwargs)


def export_definition(
    definition: JobDefinition,
    json_path: str | Path,
    csv_path: str | Path | None = None
) -> None:
    output = Path(json_path)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(definition.to_dict(), ensure_ascii=False, indent=2), encoding="utf-8")
    if csv_path is None:
        return
    csv_output = Path(csv_path)
    csv_output.parent.mkdir(parents=True, exist_ok=True)
    fields = ["role_name", "skill", "category", "status", "confidence", "evidence_count", "provider_count", "company_count", "source_type_count", "consistency_score", "verifier_verdict", "verifier_reason", "required_signal_count", "evidence_ids", "snippets"]
    with csv_output.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for category, items in (("必备技能", definition.required_skills), ("加分技能", definition.bonus_skills)):
            for item in items:
                writer.writerow(
                    {
                        "role_name": definition.role_name,
                        "skill": item.skill,
                        "category": category,
                        "status": item.status,
                        "confidence": item.confidence,
                        "evidence_count": item.evidence_count,
                        "provider_count": item.provider_count,
                        "company_count": item.company_count,
                        "source_type_count": item.source_type_count,
                        "consistency_score": item.consistency_score,
                        "verifier_verdict": item.verifier_verdict,
                        "verifier_reason": item.verifier_reason,
                        "required_signal_count": item.required_signal_count,
                        "evidence_ids": ";".join(item.evidence_ids),
                        "snippets": " | ".join(item.snippets),
                }
            )


def write_chain_log(agent_name: str, input_data: dict[str, Any], model_raw: str):
    """
    全局通用：将大模型输出追加写入 chain.json
    :param agent_name: 区分智能体，extract_agent / verify_agent
    :param input_data: 当前方法入参
    :param model_raw: 大模型原始返回文本
    """
    save_path = _debug_log_path("chain.json")
    if save_path is None:
        return

    # 读取已有日志，不存在则空列表
    logs = []
    if save_path.exists():
        with open(save_path, "r", encoding="utf-8") as f:
            logs = json.load(f)

    # 转为字符串并去除首尾空白
    raw_text = str(model_raw).strip()

    # 找到 </think> 结束标记位置
    think_suffix = "</think>"
    think_pos = raw_text.find(think_suffix)
    if think_pos != -1:
        # 只取 </think> 后面的内容，丢弃前面所有思考过程
        text = raw_text[think_pos + len(think_suffix):].strip()
    else:
        # 无思考标签，使用全文
        text = raw_text

    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text, flags=re.I)
    start, end = text.find("{"), text.rfind("}")
    model_raw_cut = text[start : end + 1]
    parsed_data = None
    try:
        parsed_data = json.loads(model_raw_cut)
    except json.JSONDecodeError:
        parsed_data = {"error": "JSONDecodeError", "raw": model_raw}
        pass

    # 组装单条日志记录
    log_item = {
        "source": agent_name,
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "input": input_data,
        "model_output": parsed_data
    }
    logs.append(log_item)

    # 覆盖写回（列表追加，不会丢失历史）
    with open(save_path, "w", encoding="utf-8") as f:
        json.dump(logs, f, ensure_ascii=False, indent=2)

def write_agent_log(agent_name: str, model_raw: str):
    """
    全局通用：将智能体输出追加写入 agent.txt
    :param agent_name: 智能体名称
    :param model_raw: 大模型原始返回文本
    """
    save_path = _debug_log_path("agent.txt")
    if save_path is None:
        return

    existing_content = ""
    if save_path.exists():
        with open(save_path, "r", encoding="utf-8") as f:
            existing_content = f.read()

    existing_content += f"\n[{datetime.now().strftime('%Y-%m-%d %H:%M:%S')}] {agent_name}:\n{model_raw}\n{'-'*80}\n\n"
    with open(save_path, "w", encoding="utf-8") as f:
        f.write(existing_content)
