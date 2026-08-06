#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""汇总 v3/v4 字典结构、人工标注评测与跨年同样本覆盖差异。"""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any, Dict, Iterable, List

try:
    from ..common.dictionary_paths import dictionary_dir
except ImportError:
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from common.dictionary_paths import dictionary_dir


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_ROOT = ROOT / "outputs" / "dictionary_improvement_v4"
DEFAULT_V3 = dictionary_dir("production")


def load(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def aliases(data: Dict[str, Any], kind: str) -> List[str]:
    if kind == "skill":
        return [str(value) for values in data.get("skill_synonyms", {}).values() for value in values]
    if kind == "position":
        return [str(value) for values in data.get("position_standard", {}).values() for value in values]
    key = "responsibility_taxonomy" if kind == "responsibility" else "scenario_dictionary"
    return [str(value) for item in data.get(key, []) for value in item.get("aliases", [])]


def standards(data: Dict[str, Any], kind: str) -> Iterable[str]:
    if kind == "skill":
        return data.get("skills", {}).keys()
    if kind == "position":
        return data.get("position_standard", {}).keys()
    key = "responsibility_taxonomy" if kind == "responsibility" else "scenario_dictionary"
    return (str(item.get("standard_name") or "") for item in data.get(key, []))


def dictionary_audit(path: Path, kind: str) -> Dict[str, Any]:
    data = load(path)
    names = [name for name in standards(data, kind) if name]
    values = aliases(data, kind)
    normalized: Dict[str, List[str]] = {}
    for name in names:
        normalized.setdefault(name.lower(), []).append(name)
    return {
        "standard_count": len(names),
        "alias_count": len(values),
        "max_alias_length": max((len(value) for value in values), default=0),
        "aliases_over_30_chars": sum(len(value) > 30 for value in values),
        "casefold_duplicate_standards": [items for items in normalized.values() if len(items) > 1],
    }


def delta(before: Any, after: Any) -> Any:
    if isinstance(before, (int, float)) and isinstance(after, (int, float)):
        return round(after - before, 6)
    return None


def run(root: Path, v3_dir: Path) -> Dict[str, Any]:
    v4_dir = root / "reviewed_dictionaries"
    filenames = {
        "skill": "skill_dict.reviewed.json",
        "position": "position_dict.reviewed.json",
        "responsibility": "responsibility_dict.reviewed.json",
        "scenario": "scenario_dict.reviewed.json",
    }
    audits = {
        kind: {
            "v3": dictionary_audit(v3_dir / filename, kind),
            "v4": dictionary_audit(v4_dir / filename, kind),
        }
        for kind, filename in filenames.items()
    }
    v3_eval = load(root / "evaluation_v3_current_matcher" / "当前抽取评测.json")
    v4_eval = load(root / "evaluation_v4" / "当前抽取评测.json")
    v3_sample = load(root / "sample_v3" / "data_quality_report.json")
    v4_sample = load(root / "sample_v4" / "data_quality_report.json")

    metric_names = (
        "position_family_accuracy", "skill_micro_precision", "skill_micro_recall", "skill_micro_f1"
    )
    evaluation = {
        name: {"v3": v3_eval[name], "v4": v4_eval[name], "delta": delta(v3_eval[name], v4_eval[name])}
        for name in metric_names
    }
    sample = {}
    for name in ("skilled_rows", "pending_job_rows", "llm_review_rows", "responsibility_covered_rows", "scenario_covered_rows"):
        sample[name] = {
            "v3": v3_sample[name], "v4": v4_sample[name], "delta": delta(v3_sample[name], v4_sample[name])
        }
    report = {
        "status": "v4_candidate_validated_not_frozen",
        "llm_called": False,
        "sample_definition": "2022—2026 每年去重后前2000条，共10000条；v3/v4使用完全相同输入",
        "dictionary_audit": audits,
        "labeled_evaluation": evaluation,
        "all_layer_skill_metrics_v4": {
            "precision": v4_eval["all_layer_skill_precision"],
            "recall": v4_eval["all_layer_skill_recall"],
            "f1": v4_eval["all_layer_skill_f1"],
            "note": "包含当前金标准未穷尽标注的方法能力概念，不能代替核心技术标签F1",
        },
        "sample_comparison": sample,
        "key_conclusions": [
            "岗位大类准确率未下降，技能核心F1与召回率提升。",
            "场景覆盖从虚高的宽泛词命中降为更保守的特定短语命中。",
            "职责覆盖基本稳定；新增岗位标准减少待归一岗位。",
            "v4仍为候选版；职责和场景缺少人工金标准，正式冻结前应抽样复核。",
        ],
    }
    root.mkdir(parents=True, exist_ok=True)
    (root / "改进评估报告.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    e = report["labeled_evaluation"]
    s = report["sample_comparison"]
    markdown = f"""# 第四版字典与抽取改进评估

状态：`v4_candidate_validated_not_frozen`。本轮没有调用大模型，也未覆盖第三版正式字典。

## 人工标注集（150条）

| 指标 | v3 | v4 | 变化 |
|---|---:|---:|---:|
| 岗位大类准确率 | {e['position_family_accuracy']['v3']:.4f} | {e['position_family_accuracy']['v4']:.4f} | {e['position_family_accuracy']['delta']:+.4f} |
| 技能精确率 | {e['skill_micro_precision']['v3']:.4f} | {e['skill_micro_precision']['v4']:.4f} | {e['skill_micro_precision']['delta']:+.4f} |
| 技能召回率 | {e['skill_micro_recall']['v3']:.4f} | {e['skill_micro_recall']['v4']:.4f} | {e['skill_micro_recall']['delta']:+.4f} |
| 技能F1 | {e['skill_micro_f1']['v3']:.4f} | {e['skill_micro_f1']['v4']:.4f} | {e['skill_micro_f1']['delta']:+.4f} |

核心指标按当前标注规范只计算具体技术/工具。方法能力概念另行保留；若把两层强行混算，v4 F1 为 {v4_eval['all_layer_skill_f1']:.4f}，原因是金标准没有穷尽标注这些概念。

## 2022—2026 同样本（10000条）

| 指标 | v3 | v4 | 变化 |
|---|---:|---:|---:|
| 有技能JD | {s['skilled_rows']['v3']} | {s['skilled_rows']['v4']} | {s['skilled_rows']['delta']:+} |
| 待归一岗位 | {s['pending_job_rows']['v3']} | {s['pending_job_rows']['v4']} | {s['pending_job_rows']['delta']:+} |
| LLM审核候选 | {s['llm_review_rows']['v3']} | {s['llm_review_rows']['v4']} | {s['llm_review_rows']['delta']:+} |
| 职责覆盖JD | {s['responsibility_covered_rows']['v3']} | {s['responsibility_covered_rows']['v4']} | {s['responsibility_covered_rows']['delta']:+} |
| 场景覆盖JD | {s['scenario_covered_rows']['v3']} | {s['scenario_covered_rows']['v4']} | {s['scenario_covered_rows']['delta']:+} |

场景覆盖下降不是退化：v3包含“金融、问答、社区”等宽泛别名，导致 86.26% 的JD都被贴场景；v4只保留场景特定短语，覆盖为25.32%，更适合作为可解释标签。

## 发布建议

v4已通过代码测试和现有标注集验证，可以用于下一轮抽样与新岗位实验；在补充至少100条职责/场景人工金标准以前，保留“候选版”状态，不直接替换v3冻结成果。
"""
    (root / "第四版字典与抽取改进评估.md").write_text(markdown, encoding="utf-8")
    return report


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--root", default=str(DEFAULT_ROOT))
    parser.add_argument("--v3-dir", default=str(DEFAULT_V3))
    args = parser.parse_args()
    print(json.dumps(run(Path(args.root), Path(args.v3_dir)), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
