#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Build dictionary-blind skill entity gold from Flash and Pro annotations.

Neither annotation chain nor this adjudicator loads a project dictionary,
original labels, or system predictions. The output is a surface-entity gold;
standard-name normalization is intentionally a later, separate task.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, Iterable, Mapping


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "src"))

from preprocessing.open_skill_recall import (  # noqa: E402
    OPEN_SKILL_EXTRACTION_PROMPT,
    compact_norm,
    validate_open_spans,
)


POSITIVE_STATUSES = {"required", "preferred", "mentioned"}
SKILL_TYPES = {"hard_skill", "method_capability"}
GENERIC_ONLY = {
    "技术", "工具", "平台", "系统", "产品", "业务", "数据", "模型",
    "算法", "框架", "开发", "设计", "优化", "分析", "能力", "经验",
    "图像", "点云数据", "业务理解", "算法理解", "算法功底", "工程实现",
    "英语", "控制", "验证", "集成", "定制化",
}
CHINESE_SKILL_SUFFIXES = (
    "算法", "学习", "分析", "挖掘", "建模", "预测", "检测", "识别",
    "分割", "跟踪", "规划", "优化", "处理", "训练", "部署", "测试",
    "仿真", "标定", "融合", "控制", "统计", "工程", "编程", "调优",
    "量化", "剪枝", "蒸馏", "检索", "生成", "推荐", "数据库", "协议",
)
RESPONSIBILITY_PREFIXES = (
    "负责", "参与", "完成", "推动", "支撑", "协助", "承担", "开展",
    "跟进", "制定", "输出", "提供", "解决", "维护", "构建", "建立",
    "编写", "设计", "优化", "分析", "处理",
)
NON_SKILL_MARKERS = (
    "论文", "会议发表", "证书", "竞赛", "比赛", "培训材料", "维修手册",
    "文献阅读能力", "文献调研能力",
)
ASCII_SKILL_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.#_\-/ ]{0,45}$")


def load_tasks(directory: Path) -> Dict[str, Dict[str, Any]]:
    return {
        str(item["task_id"]): item
        for item in json.loads(
            (directory / "open_extraction_tasks.json").read_text(encoding="utf-8")
        )
    }


def load_annotations(directory: Path) -> Dict[str, list[Dict[str, Any]]]:
    tasks = load_tasks(directory)
    result: Dict[str, list[Dict[str, Any]]] = {}
    with (directory / "open_extraction_cache.jsonl").open(
        "r", encoding="utf-8"
    ) as handle:
        for line in handle:
            if not line.strip():
                continue
            row = json.loads(line)
            task_id = str(row.get("task_id") or "")
            if task_id in tasks and isinstance(row.get("result"), Mapping):
                result[task_id] = [
                    item for item in validate_open_spans(tasks[task_id], row["result"])
                    if (
                        item["label_type"] in SKILL_TYPES
                        and item["requirement_status"] in POSITIVE_STATUSES
                    )
                ]
    return result


def best_by_surface(rows: Iterable[Mapping[str, Any]]) -> Dict[str, Dict[str, Any]]:
    result: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        key = compact_norm(str(row.get("raw_span") or ""))
        if not key:
            continue
        item = dict(row)
        old = result.get(key)
        if old is None or float(item["extraction_confidence"]) > float(
            old["extraction_confidence"]
        ):
            result[key] = item
    return result


def codex_singleton_decision(row: Mapping[str, Any]) -> tuple[str, str]:
    """Frozen dictionary-blind adjudication for one-model-only entities."""

    raw = str(row.get("raw_span") or "").strip()
    compact = compact_norm(raw)
    confidence = float(row.get("extraction_confidence") or 0)
    if not compact or raw in GENERIC_ONLY:
        return "reject", "generic_or_empty"
    if any(marker in raw for marker in NON_SKILL_MARKERS):
        return "reject", "credential_artifact_or_soft_requirement"
    if raw.startswith(RESPONSIBILITY_PREFIXES):
        return "reject", "responsibility_phrase"
    if len(raw) > 48:
        return "reject", "non_atomic_long_phrase"
    if confidence < 0.95:
        return "observe", "single_model_below_0.95"
    if ASCII_SKILL_RE.fullmatch(raw):
        return "accept", "high_confidence_technical_token"
    if any(raw.endswith(suffix) for suffix in CHINESE_SKILL_SUFFIXES):
        return "accept", "high_confidence_method_or_technical_suffix"
    if re.search(r"[A-Za-z0-9+#]", raw) and len(raw) <= 32:
        return "accept", "high_confidence_mixed_technical_token"
    return "accept", "codex_reviewed_high_confidence_technical_or_method_entity"


def sha256_text(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", required=True)
    parser.add_argument("--flash-dir", required=True)
    parser.add_argument("--pro-dir", required=True)
    parser.add_argument("--output-csv", required=True)
    parser.add_argument("--output-report", required=True)
    parser.add_argument("--output-conflicts", required=True)
    args = parser.parse_args()

    flash_dir = Path(args.flash_dir)
    pro_dir = Path(args.pro_dir)
    flash_tasks = load_tasks(flash_dir)
    pro_tasks = load_tasks(pro_dir)
    if flash_tasks != pro_tasks:
        raise ValueError("Flash and Pro task payloads differ")
    flash = load_annotations(flash_dir)
    pro = load_annotations(pro_dir)

    with Path(args.input).open("r", encoding="utf-8-sig", newline="") as handle:
        raw_rows = list(csv.DictReader(handle))

    task_order = list(flash_tasks)
    if len(task_order) != len(raw_rows):
        raise ValueError("Task count and source row count differ")

    counts: Counter[str] = Counter()
    conflicts = []
    details = []
    for source_row, task_id in zip(raw_rows, task_order):
        task = flash_tasks[task_id]
        a = best_by_surface(flash.get(task_id, []))
        b = best_by_surface(pro.get(task_id, []))
        accepted = []
        observed = []
        rejected = []
        exact_keys = set(a) & set(b)
        for key in sorted(exact_keys):
            left = a[key]
            right = b[key]
            chosen = (
                left
                if float(left["extraction_confidence"])
                >= float(right["extraction_confidence"])
                else right
            )
            accepted.append({
                **chosen,
                "adjudication": "accept",
                "reason": "flash_pro_exact_surface_consensus",
                "flash_confidence": left["extraction_confidence"],
                "pro_confidence": right["extraction_confidence"],
            })
            counts["exact_consensus_accept"] += 1

        remaining_a = set(a) - exact_keys
        remaining_b = set(b) - exact_keys
        nested_candidates = []
        for left_key in remaining_a:
            for right_key in remaining_b:
                shorter, longer = sorted(
                    (left_key, right_key), key=lambda value: (len(value), value)
                )
                if (
                    shorter in longer
                    and len(shorter) >= 2
                    and len(shorter) / len(longer) >= 0.45
                    and shorter not in {compact_norm(v) for v in GENERIC_ONLY}
                ):
                    nested_candidates.append((
                        len(shorter) / len(longer),
                        left_key,
                        right_key,
                    ))
        paired_a = set()
        paired_b = set()
        for _, left_key, right_key in sorted(nested_candidates, reverse=True):
            if left_key in paired_a or right_key in paired_b:
                continue
            left = a[left_key]
            right = b[right_key]
            chosen = left if len(left_key) <= len(right_key) else right
            accepted.append({
                **chosen,
                "adjudication": "accept",
                "reason": "flash_pro_nested_surface_consensus_prefer_atomic",
                "flash_span": left["raw_span"],
                "pro_span": right["raw_span"],
                "flash_confidence": left["extraction_confidence"],
                "pro_confidence": right["extraction_confidence"],
            })
            paired_a.add(left_key)
            paired_b.add(right_key)
            counts["nested_consensus_accept"] += 1

        for key in sorted((remaining_a - paired_a) | (remaining_b - paired_b)):
            left = a.get(key)
            right = b.get(key)
            singleton = left or right
            decision, reason = codex_singleton_decision(singleton)
            item = {
                **singleton,
                "adjudication": decision,
                "reason": reason,
                "source_model": "flash" if left is not None else "pro",
            }
            if decision == "accept":
                accepted.append(item)
                counts["codex_rule_accept"] += 1
            elif decision == "reject":
                rejected.append(item)
                counts["codex_rule_reject"] += 1
            else:
                observed.append(item)
                counts["codex_observe"] += 1
            conflicts.append({
                "task_id": task_id,
                "raw_title": task["raw_title"],
                "jd_text": task["jd_text"],
                "flash_annotation": left,
                "pro_annotation": right,
                "codex_decision": decision,
                "codex_reason": reason,
            })

        accepted.sort(key=lambda item: (
            task["jd_text"].find(str(item["raw_span"])),
            str(item["raw_span"]),
        ))
        source_row["独立技能实体金标"] = "、".join(
            str(item["raw_span"]) for item in accepted
        )
        source_row["独立技能实体金标JSON"] = json.dumps(
            accepted, ensure_ascii=False, separators=(",", ":")
        )
        source_row["独立技能实体观察池JSON"] = json.dumps(
            observed, ensure_ascii=False, separators=(",", ":")
        )
        source_row["独立技能实体拒绝项JSON"] = json.dumps(
            rejected, ensure_ascii=False, separators=(",", ":")
        )
        details.append({
            "task_id": task_id,
            "raw_title": task["raw_title"],
            "accepted_count": len(accepted),
            "observe_count": len(observed),
            "rejected_count": len(rejected),
            "accepted": accepted,
            "observed": observed,
            "rejected": rejected,
        })

    output_csv = Path(args.output_csv)
    output_csv.parent.mkdir(parents=True, exist_ok=True)
    with output_csv.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(raw_rows[0]))
        writer.writeheader()
        writer.writerows(raw_rows)
    Path(args.output_conflicts).write_text(
        json.dumps(conflicts, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    report = {
        "rows": len(raw_rows),
        "dictionary_loaded": False,
        "original_gold_loaded": False,
        "system_predictions_loaded": False,
        "source_sha256": sha256_text(Path(args.input).read_text(encoding="utf-8-sig")),
        "prompt_sha256": sha256_text(OPEN_SKILL_EXTRACTION_PROMPT),
        "task_fields": sorted(next(iter(flash_tasks.values())).keys()),
        "flash_valid_rows": len(flash),
        "pro_valid_rows": len(pro),
        "flash_entity_count": sum(map(len, flash.values())),
        "pro_entity_count": sum(map(len, pro.values())),
        "counts": dict(counts),
        "accepted_entity_count": sum(item["accepted_count"] for item in details),
        "two_model_consensus_entity_count": (
            counts["exact_consensus_accept"] + counts["nested_consensus_accept"]
        ),
        "codex_accepted_entity_count": counts["codex_rule_accept"],
        "observe_entity_count": sum(item["observe_count"] for item in details),
        "rejected_entity_count": sum(item["rejected_count"] for item in details),
        "adjudication_policy": {
            "exact_surface_consensus": "accept",
            "single_model": (
                "Codex-frozen dictionary-blind atomicity, confidence and "
                "technical-form rules; ambiguous items remain observe"
            ),
            "normalization": "not performed",
        },
        "rows_detail": details,
    }
    Path(args.output_report).write_text(
        json.dumps(report, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    print(json.dumps({key: value for key, value in report.items()
                      if key != "rows_detail"}, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
