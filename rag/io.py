"""岗位定义 RAG 的 CSV 建库与交付文件导出。"""

from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any, Iterable, Sequence

from .models import JobDefinition

from datetime import datetime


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
    save_path = Path(r"D:\BUAA\MyCodeFiles\python\挑战杯\PJF_Baseline\data\output\chain.json")
    save_path.parent.mkdir(exist_ok=True)

    # 读取已有日志，不存在则空列表
    logs = []
    if save_path.exists():
        with open(save_path, "r", encoding="utf-8") as f:
            logs = json.load(f)
    
    # 组装单条日志记录
    log_item = {
        "source": agent_name,
        "time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "input": input_data,
        "model_raw_output": model_raw
    }
    logs.append(log_item)

    # 覆盖写回（列表追加，不会丢失历史）
    with open(save_path, "w", encoding="utf-8") as f:
        json.dump(logs, f, ensure_ascii=False, indent=2)
