#!/usr/bin/env python3
"""Build the reproducible >=100-case submission regression evidence bundle."""

from __future__ import annotations

import csv
import json
import re
import sys
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.common.dictionary_paths import dictionary_paths  # noqa: E402
from src.platform.service import PlatformService  # noqa: E402
from src.preprocessing.prepare_2026_full_data import PositionMatcher  # noqa: E402
from src.preprocessing.prepare_cross_year_data import (  # noqa: E402
    SkillMatcher,
    clean_description,
    position_family,
)

OUTPUT_DIR = ROOT / "data" / "evaluation" / "submission"
LABEL_FILES = [
    ROOT / "data" / "evaluation" / "development" / "legacy_2026_150.csv",
    ROOT / "data" / "evaluation" / "development" / "teammate_tzb_50.csv",
]


def _write_jsonl(path: Path, rows: Iterable[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as stream:
        for row in rows:
            stream.write(json.dumps(row, ensure_ascii=False, sort_keys=True) + "\n")


def _ratio(numerator: int, denominator: int) -> float:
    return numerator / denominator if denominator else 0.0


def _f1(tp: int, fp: int, fn: int) -> dict[str, float]:
    precision = _ratio(tp, tp + fp)
    recall = _ratio(tp, tp + fn)
    score = _ratio(2 * precision * recall, precision + recall)
    return {
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(score, 4),
    }


def _split_labels(value: Any) -> list[str]:
    text = str(value or "").replace("，", ",").replace("、", ",").replace("；", ",")
    return [
        re.sub(
            r":(?:familiar|proficient|expert|skilled|beginner)$",
            "",
            item.strip(),
            flags=re.IGNORECASE,
        )
        for item in text.replace(";", ",").split(",")
        if item.strip()
    ]


def _skill_lookup(skill_data: dict[str, Any]) -> dict[str, str]:
    lookup: dict[str, str] = {}
    for canonical in skill_data.get("skills", {}):
        lookup[canonical.casefold()] = canonical
    for canonical, aliases in skill_data.get("skill_synonyms", {}).items():
        for alias in [canonical, *aliases]:
            lookup[str(alias).strip().casefold()] = canonical
    return lookup


def build_jd_cases() -> tuple[list[dict[str, Any]], dict[str, Any]]:
    paths = dictionary_paths("production")
    position_data = json.loads(paths["position"].read_text(encoding="utf-8"))
    skill_data = json.loads(paths["skill"].read_text(encoding="utf-8"))
    position_matcher = PositionMatcher(position_data)
    skill_matcher = SkillMatcher(skill_data)
    lookup = _skill_lookup(skill_data)
    cases: list[dict[str, Any]] = []
    position_correct = tp = fp = fn = 0
    for source_path in LABEL_FILES:
        with source_path.open(encoding="utf-8-sig", newline="") as stream:
            rows = list(csv.DictReader(stream))
        for source_row, row in enumerate(rows, start=2):
            title = str(row.get("招聘岗位") or "").strip()
            description = clean_description(
                row.get("清洗后职位描述") or row.get("职位描述")
            )
            matched = position_matcher.match(title, "")
            predicted_family = position_family(title, matched["name"], position_data)
            expected_family = str(row.get("标注岗位类别") or "").strip()
            predicted_skills = {
                item["standard_name"]
                for item in skill_matcher.match(description)
                if item.get("include_in_core_evaluation", True)
            }
            expected_skills = {
                lookup.get(item.casefold(), item)
                for item in _split_labels(row.get("标注技能标签"))
                if skill_data.get("skills", {}).get(
                    lookup.get(item.casefold(), item), {}
                ).get("include_in_core_evaluation", True)
            }
            position_correct += predicted_family == expected_family
            tp += len(predicted_skills & expected_skills)
            fp += len(predicted_skills - expected_skills)
            fn += len(expected_skills - predicted_skills)
            cases.append(
                {
                    "case_id": f"JD_DEV_{len(cases) + 1:03d}",
                    "suite": "development_regression",
                    "is_blind_test": False,
                    "source": {
                        "file": source_path.name,
                        "row": source_row,
                        "record_hash": row.get("record_hash") or None,
                    },
                    "input": {"title": title, "description": description},
                    "expected": {
                        "position_family": expected_family,
                        "skills": sorted(expected_skills),
                        "salary_level": row.get("标注薪资等级") or None,
                        "experience": row.get("标注经验要求") or None,
                        "data_quality": row.get("标注数据质量") or None,
                    },
                }
            )
    metrics = {
        "case_count": len(cases),
        "is_blind_test": False,
        "position_family_accuracy": round(_ratio(position_correct, len(cases)), 4),
        "core_skill_micro": _f1(tp, fp, fn),
        "claim_boundary": (
            "开发回归集参与过字典诊断，不得作为独立盲测或完整 JD 解析 90% 结论。"
        ),
    }
    return cases, metrics


RESUME_TEMPLATES = [
    ("本科，4年人工智能应用开发经验。熟练掌握 Python、RAG、LangChain、Docker。", "本科", 4.0, ["Python", "RAG", "LangChain", "Docker"]),
    ("本科，3年后端开发经验。熟练掌握 Python、RAG。", "本科", 3.0, ["Python", "RAG"]),
    ("大专，1年软件开发经验。熟悉 Java 与 Git。", "大专", 1.0, ["Java", "Git"]),
    ("硕士，5年算法工程经验。精通 Python、PyTorch、机器学习与 NLP。", "硕士", 5.0, ["Python", "PyTorch", "机器学习", "NLP"]),
    ("本科，2年数据平台经验。熟悉 SQL、Kafka、Redis 与 Docker。", "本科", 2.0, ["SQL", "Kafka", "Redis", "Docker"]),
]


def build_resume_cases(service: PlatformService) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    tp = fp = fn = education_correct = experience_correct = 0
    for index in range(100):
        text, education, experience, expected_skills = RESUME_TEMPLATES[index % len(RESUME_TEMPLATES)]
        input_text = f"{text} 项目编号 CSM-{index + 1:03d}。"
        profile = service.parse_resume_text(input_text)
        actual_skills = {item["name"] for item in profile.get("skills") or []}
        expected_set = set(expected_skills)
        tp += len(actual_skills & expected_set)
        fp += len(actual_skills - expected_set)
        fn += len(expected_set - actual_skills)
        education_correct += profile.get("education_level") == education
        experience_correct += profile.get("experience_years") == experience
        cases.append(
            {
                "case_id": f"RESUME_SYN_{index + 1:03d}",
                "suite": "synthetic_contract_regression",
                "is_real_resume": False,
                "input": {"text": input_text, "format": "text"},
                "expected": {
                    "education_level": education,
                    "experience_years": experience,
                    "skills": expected_skills,
                },
            }
        )
    metrics = {
        "case_count": len(cases),
        "skill_micro": _f1(tp, fp, fn),
        "education_accuracy": round(_ratio(education_correct, len(cases)), 4),
        "experience_accuracy": round(_ratio(experience_correct, len(cases)), 4),
        "claim_boundary": "合成契约回归不等同于授权真实简历独立金标准。",
    }
    return cases, metrics


def _matching_target() -> dict[str, Any]:
    return {
        "role_name": "RAG工程师",
        "minimum_education": "本科",
        "minimum_experience_years": 3,
        "required_skills": [
            {"skill": "Python", "status": "已验证", "evidence_ids": ["JD_GOLD_1"]},
            {"skill": "RAG", "status": "已验证", "evidence_ids": ["JD_GOLD_2"]},
            {"skill": "LangChain", "status": "已验证", "evidence_ids": ["JD_GOLD_3"]},
        ],
        "bonus_skills": [
            {"skill": "Docker", "status": "已验证", "evidence_ids": ["JD_GOLD_4"]}
        ],
    }


def _score_band(score: float) -> str:
    if score >= 80:
        return "strong"
    if score >= 50:
        return "moderate"
    return "low"


def build_matching_cases(service: PlatformService) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    target = _matching_target()
    variants = [
        (RESUME_TEMPLATES[0][0], "strong"),
        (RESUME_TEMPLATES[1][0], "moderate"),
        (RESUME_TEMPLATES[2][0], "low"),
    ]
    cases: list[dict[str, Any]] = []
    correct = 0
    for index in range(300):
        resume_text, expected_band = variants[index % len(variants)]
        profile = service.parse_resume_text(
            f"{resume_text} 配对编号 MATCH-{index + 1:03d}。"
        )
        match = service.diagnose(resume_profile=profile, target_role=target)["match"]
        predicted_band = _score_band(float(match["score"]))
        correct += predicted_band == expected_band
        cases.append(
            {
                "case_id": f"MATCH_SYN_{index + 1:03d}",
                "suite": "synthetic_pair_regression",
                "is_expert_labeled": False,
                "input": {"resume_text": resume_text, "target_role": target},
                "expected": {"match_band": expected_band},
            }
        )
    return cases, {
        "case_count": len(cases),
        "three_band_accuracy": round(_ratio(correct, len(cases)), 4),
        "band_thresholds": {"strong": ">=80", "moderate": "50-79.99", "low": "<50"},
        "claim_boundary": "合成配对回归不是领域专家独立标注的人岗匹配金标准。",
    }


def main() -> None:
    service = PlatformService()
    jd_cases, jd_metrics = build_jd_cases()
    resume_cases, resume_metrics = build_resume_cases(service)
    matching_cases, matching_metrics = build_matching_cases(service)
    _write_jsonl(OUTPUT_DIR / "jd_regression_cases.jsonl", jd_cases)
    _write_jsonl(OUTPUT_DIR / "resume_regression_cases.jsonl", resume_cases)
    _write_jsonl(OUTPUT_DIR / "matching_regression_cases.jsonl", matching_cases)
    report = {
        "schema_version": "1.0",
        "generated_for": "XH-202621",
        "generated_at": "2026-08-01",
        "total_case_count": len(jd_cases) + len(resume_cases) + len(matching_cases),
        "jd_parsing": jd_metrics,
        "resume_extraction": resume_metrics,
        "person_job_matching": matching_metrics,
        "coverage_requirement": {
            "competition_minimum_jd_cases": 100,
            "provided_jd_cases": len(jd_cases),
            "minimum_satisfied": len(jd_cases) >= 100,
        },
        "accuracy_claim": (
            "三套数据均可重复运行，但只有 JD 开发标注和合成契约数据；"
            "在独立人工盲测完成前，不宣称题面三项真实准确率均达到 90%。"
        ),
    }
    (OUTPUT_DIR / "validation_report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
