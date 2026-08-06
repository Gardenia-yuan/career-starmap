#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""用人工标注集重新运行当前冻结字典，避免把旧CSV的预计算列当成当前准确率。"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Sequence, Set, Tuple


SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# ── 内联自 prepare_2026_full_data（避免跨文件依赖）──────────────────────


def normalized_key(value: str) -> str:
    """去空白标点、小写化，用于字典键匹配。"""
    return re.sub(r"[\s\-_/（）()【】\[\]·]+", "", value.lower())


class PositionMatcher:
    """岗位名称归一化匹配器。"""

    def __init__(self, data: Dict[str, Any]) -> None:
        standards = data.get("position_standard", {})
        self.standard_names = set(standards)
        self.exact: Dict[str, str] = {}
        aliases = []
        for standard, values in standards.items():
            for alias in [standard] + list(values):
                key = normalized_key(str(alias))
                if key:
                    self.exact.setdefault(key, standard)
                    aliases.append((key, standard))
        self.aliases = sorted(set(aliases), key=lambda item: (-len(item[0]), item[0]))

    def match(self, raw_title: str, supplied_standard: str) -> Dict[str, Any]:
        for source in (supplied_standard, raw_title):
            key = normalized_key(source)
            if key in self.exact:
                name = self.exact[key]
                return {"name": name, "confidence": 0.96, "pending": False, "method": "dictionary_exact"}
        for source in (supplied_standard, raw_title):
            key = normalized_key(source)
            for alias, standard in self.aliases:
                if len(alias) >= 3 and alias in key:
                    return {"name": standard, "confidence": 0.82, "pending": False, "method": "dictionary_substring"}
        fallback = supplied_standard or raw_title or "待归一化岗位"
        return {"name": fallback, "confidence": 0.62, "pending": True, "method": "source_fallback"}


from src.preprocessing.prepare_cross_year_data import (  # noqa: E402
    SkillMatcher,
    clean_description,
    position_family,
)
from src.common.dictionary_paths import dictionary_paths  # noqa: E402


DEFAULT_LABELS = ROOT / "data" / "evaluation" / "development" / "legacy_2026_150.csv"
PRODUCTION_DICTIONARIES = dictionary_paths("production")
DEFAULT_POSITION_DICT = PRODUCTION_DICTIONARIES["position"]
DEFAULT_SKILL_DICT = PRODUCTION_DICTIONARIES["skill"]
DEFAULT_OUTPUT = ROOT / "outputs" / "evaluation" / "current_extraction"


def split_labels(value: Any) -> List[str]:
    source = str(value or "").replace("，", ",").replace("、", ",").replace(";", ",").replace("；", ",")
    result = []
    for item in source.split(","):
        item = re.sub(
            r":(?:familiar|proficient|expert|skilled|beginner)$",
            "",
            item.strip(),
            flags=re.IGNORECASE,
        )
        if item:
            result.append(item)
    return result


def load_csv(path: Path) -> List[Dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def canonical_skill_lookup(data: Dict[str, Any]) -> Dict[str, str]:
    lookup: Dict[str, str] = {}
    for canonical in data.get("skills", {}):
        lookup.setdefault(str(canonical).strip().lower(), str(canonical))
    for canonical, aliases in data.get("skill_synonyms", {}).items():
        for alias in [canonical] + list(aliases):
            lookup.setdefault(str(alias).strip().lower(), str(canonical))
    return lookup


def canonicalize(values: Sequence[str], lookup: Dict[str, str]) -> Set[str]:
    return {lookup.get(value.lower(), value) for value in values if value}


def safe_ratio(numerator: int, denominator: int) -> float:
    return numerator / denominator if denominator else 0.0


def run_evaluation(
    labels_path: Path,
    position_dict_path: Path,
    skill_dict_path: Path,
    output_dir: Path,
) -> Dict[str, Any]:
    rows = load_csv(labels_path)
    position_data = json.loads(position_dict_path.read_text(encoding="utf-8"))
    skill_data = json.loads(skill_dict_path.read_text(encoding="utf-8"))
    position_matcher = PositionMatcher(position_data)
    skill_matcher = SkillMatcher(skill_data)
    skill_lookup = canonical_skill_lookup(skill_data)

    tp = fp = fn = all_tp = all_fp = all_fn = position_correct = 0
    concept_extractions = 0
    skill_tp: Counter[str] = Counter()
    skill_fp: Counter[str] = Counter()
    skill_fn: Counter[str] = Counter()
    error_rows = []
    for index, row in enumerate(rows, start=1):
        title = str(row.get("招聘岗位") or "")
        description = clean_description(row.get("清洗后职位描述") or row.get("职位描述"))
        matched_job = position_matcher.match(title, "")
        predicted_family = position_family(title, matched_job["name"], position_data)
        actual_family = str(row.get("标注岗位类别") or "").strip()
        position_correct += predicted_family == actual_family

        matched_skills = skill_matcher.match(description)
        predicted_all = {item["standard_name"] for item in matched_skills}
        predicted = {
            item["standard_name"] for item in matched_skills
            if item.get("include_in_core_evaluation", True)
        }
        actual_all = canonicalize(split_labels(row.get("标注技能标签")), skill_lookup)
        actual = {
            name for name in actual_all
            if skill_data.get("skills", {}).get(name, {}).get("include_in_core_evaluation", True)
        }
        concept_extractions += len(predicted_all - predicted)
        all_tp += len(predicted_all & actual_all)
        all_fp += len(predicted_all - actual_all)
        all_fn += len(actual_all - predicted_all)
        row_tp = predicted & actual
        row_fp = predicted - actual
        row_fn = actual - predicted
        tp += len(row_tp)
        fp += len(row_fp)
        fn += len(row_fn)
        skill_tp.update(row_tp)
        skill_fp.update(row_fp)
        skill_fn.update(row_fn)
        if row_fp or row_fn or predicted_family != actual_family:
            error_rows.append({
                "row_number": index + 1,
                "raw_job_title": title,
                "actual_position_family": actual_family,
                "predicted_position_family": predicted_family,
                "true_positive_skills": sorted(row_tp),
                "false_positive_skills": sorted(row_fp),
                "false_negative_skills": sorted(row_fn),
            })

    precision = safe_ratio(tp, tp + fp)
    recall = safe_ratio(tp, tp + fn)
    f1 = safe_ratio(2 * precision * recall, precision + recall)
    all_precision = safe_ratio(all_tp, all_tp + all_fp)
    all_recall = safe_ratio(all_tp, all_tp + all_fn)
    all_f1 = safe_ratio(2 * all_precision * all_recall, all_precision + all_recall)
    metrics = {
        "evaluation_scope": "已用当前指定岗位/技能字典重新运行人工标注集",
        "is_current_pipeline_evaluation": True,
        "label_file": str(labels_path.resolve()),
        "position_dictionary": str(position_dict_path.resolve()),
        "skill_dictionary": str(skill_dict_path.resolve()),
        "labeled_row_count": len(rows),
        "position_family_accuracy": round(safe_ratio(position_correct, len(rows)), 4),
        "skill_micro_precision": round(precision, 4),
        "skill_micro_recall": round(recall, 4),
        "skill_micro_f1": round(f1, 4),
        "skill_true_positive": tp,
        "skill_false_positive": fp,
        "skill_false_negative": fn,
        "core_metric_definition": "仅评估当前人工集所采用的具体技术/工具标签；能力方法概念单列",
        "all_layer_skill_precision": round(all_precision, 4),
        "all_layer_skill_recall": round(all_recall, 4),
        "all_layer_skill_f1": round(all_f1, 4),
        "capability_concept_extractions": concept_extractions,
        "top_false_positive_skills": skill_fp.most_common(20),
        "top_false_negative_skills": skill_fn.most_common(20),
        "known_limitations": [
            "当前150条标注不是与字典构建过程严格隔离的盲测集，可能存在数据泄漏。",
            "技能是多标签任务；标注必须穷尽JD中所有技能，否则系统正确命中也会被记为假阳性。",
            "本报告尚未评估职责和应用场景，二者需要单独的人工金标准。",
        ],
    }
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "当前抽取评测.json").write_text(
        json.dumps(metrics, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    with (output_dir / "逐条误差明细.csv").open("w", encoding="utf-8-sig", newline="") as handle:
        fields = [
            "row_number", "raw_job_title", "actual_position_family", "predicted_position_family",
            "true_positive_skills", "false_positive_skills", "false_negative_skills",
        ]
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in error_rows:
            writer.writerow({key: "、".join(value) if isinstance(value, list) else value for key, value in row.items()})
    return metrics


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="重新运行当前冻结字典并评估人工标注集")
    parser.add_argument("--labels", default=str(DEFAULT_LABELS))
    parser.add_argument("--position-dict", default=str(DEFAULT_POSITION_DICT))
    parser.add_argument("--skill-dict", default=str(DEFAULT_SKILL_DICT))
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT))
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    metrics = run_evaluation(
        Path(args.labels), Path(args.position_dict), Path(args.skill_dict), Path(args.output_dir)
    )
    print(json.dumps(metrics, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
