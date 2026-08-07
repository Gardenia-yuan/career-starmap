from __future__ import annotations

import argparse
import csv
import json
from collections import Counter
from pathlib import Path


NEW_PRIMARY = {
    20: (
        "数字孪生工程师",
        "存在跨企业技能需求，并出现重复的独立岗位名“数字孪生工程师”；职责证据覆盖实时数据管道、仿真逻辑和工业系统集成，已形成区别于普通自动化工程师的闭环。",
        0.86,
    ),
    75: (
        "具身智能算法工程师",
        "岗位标题与证据集中于具身智能、模仿学习、机器人控制和Sim2Real，边界明显超出一般算法工程师或传统机器人工程师。",
        0.83,
    ),
    115: (
        "AIDD算法工程师/科学家",
        "AIDD、分子生成、虚拟筛选和分子动力学构成完整药物研发职责链，且覆盖多家企业，不能由通用算法工程师或生物信息工程师充分表示。",
        0.84,
    ),
}

# These are not additional jobs. They are semantic duplicates of one of the
# primary candidates above and must be merged before counting candidates.
MERGE_TO_NEW = {
    113: 75,
    147: 75,
    159: 75,
}

INDUSTRY_TREND = {
    1, 2, 3, 4, 5, 6, 9, 10, 11, 13, 22, 23, 27, 52, 88, 120, 131, 194, 195,
}

# Incoherent cross-domain clusters, acronym collisions, or evidence too small to
# support either a new role or a reliable existing-role update.
INSUFFICIENT = {
    28, 62, 64, 81, 91, 102, 106, 107, 110, 117, 122, 127, 129, 132, 136,
    145, 146, 149, 156, 162, 163, 165, 168, 173, 174, 175, 176, 179, 180, 181,
    182, 183, 184, 185, 187,
}

TARGET_GROUPS = {
    "算法工程师": {7, 16, 46, 85, 87, 88, 92, 94, 95, 96, 101, 126, 142},
    "AI应用开发工程师": {6, 17, 27, 34, 51, 54, 105, 119, 189, 190, 191, 192, 193},
    "Android开发工程师": {128},
    "编译器工程师": {79, 170},
    "BI工程师": {160},
    "C++开发工程师": {121},
    "DevOps工程师": {108, 134, 143, 188},
    "Java开发工程师": {5, 74, 76, 103, 144},
    "MLOps工程师": {58, 90, 125, 167, 196},
    "NLP算法工程师": {3, 161},
    "SLAM算法工程师": {12, 80, 116, 140},
    "标准化工程师": {97},
    "测试工程师": {60, 164, 171, 177},
    "产品经理": {36, 86, 133, 139},
    "大数据开发工程师": {4, 63, 78},
    "电气工程师": {14, 71},
    "风控建模工程师": {152},
    "感知算法工程师": {49, 56, 67},
    "高性能计算工程师": {43, 155},
    "工业设计师": {45},
    "后端开发工程师": {11, 84, 178},
    "机器人工程师": {65, 69, 82},
    "机器视觉工程师": {19, 31, 39, 48, 70},
    "机械工程师": {37},
    "解决方案工程师": {104},
    "量化研究员": {166},
    "爬虫工程师": {154},
    "前端开发工程师": {21, 53, 59},
    "嵌入式开发工程师": {8, 18, 38, 41, 47, 93, 109, 135},
    "软件开发工程师": {120, 131, 186, 194},
    "数据仓库工程师": {66},
    "数据分析师": {13, 24, 61},
    "数据治理工程师": {40, 57, 138, 141},
    "生物信息工程师": {68},
    "推荐算法工程师": {157, 169},
    "图像算法工程师": {15, 30, 44, 77, 101, 124, 130, 137, 153},
    "网络工程师": {72, 83, 112, 123},
    "物联网开发工程师": {26},
    "系统架构师": {25, 73, 89, 98},
    "系统集成工程师": {33, 42, 148, 150},
    "信息安全工程师": {9, 123, 138, 141},
    "新媒体运营": {100},
    "硬件工程师": {38, 158, 172},
    "语音算法工程师": {50, 118, 178},
    "云计算工程师": {22, 29, 32, 99, 114, 150, 151, 155},
    "自动化工程师": {20, 69, 71},
}


def candidate_number(candidate_id: str) -> int:
    return int(candidate_id.rsplit("_", 1)[-1])


def target_for(number: int, fallback: str) -> str:
    for target, numbers in TARGET_GROUPS.items():
        if number in numbers:
            return target
    return fallback or "待人工指定既有岗位"


def adjudicate(item: dict) -> dict:
    number = candidate_number(item["candidate_id"])
    title_evidence = item.get("role_title_evidence") or {}
    repeated_titles = title_evidence.get("repeated_cross_company_titles") or []
    support = item.get("window_support") or {}

    if number in NEW_PRIMARY:
        target, reason, confidence = NEW_PRIMARY[number]
        classification = "潜在独立岗位候选"
        merge_target = ""
        existing_target = ""
        priority = "高"
    elif number in MERGE_TO_NEW:
        primary_number = MERGE_TO_NEW[number]
        target = NEW_PRIMARY[primary_number][0]
        classification = "重复候选（合并入新岗位主候选）"
        merge_target = f"CAND_AUTO_{primary_number:03d}"
        existing_target = ""
        confidence = 0.86
        priority = "高"
        reason = f"与主候选“{target}”描述的是同一岗位边界，只是技能切片不同；合并后不得重复计数。"
    elif number in INDUSTRY_TREND:
        target = target_for(number, item.get("nearest_existing_job", ""))
        classification = "行业普遍能力趋势"
        merge_target = ""
        existing_target = target
        confidence = 0.90
        priority = "低"
        reason = "技能在多个岗位族中广泛共现，代表工具栈或通用技术趋势，不能据此定义独立岗位。"
    elif number in INSUFFICIENT:
        target = ""
        classification = "证据不足/观察中"
        merge_target = ""
        existing_target = ""
        confidence = 0.88
        priority = "低"
        reason = "现有证据量、岗位名称稳定性或技能簇内聚性不足；部分条目存在跨域混簇或缩写碰撞，不宜进入岗位字典。"
    else:
        target = target_for(number, item.get("nearest_existing_job", ""))
        classification = "既有岗位能力更新"
        merge_target = ""
        existing_target = target
        confidence = 0.80 if repeated_titles else 0.76
        priority = "中"
        reason = f"技能组合可解释为“{target}”的工具、方法或行业方向升级，尚未显示稳定且独立于该岗位的职责闭环。"

    return {
        "candidate_id": item["candidate_id"],
        "source_cluster_id": item.get("source_cluster_id", ""),
        "original_tentative_name": item.get("tentative_name", ""),
        "internal_model_classification": classification,
        "suggested_role_name": target,
        "suggested_existing_job": existing_target,
        "merge_target_candidate_id": merge_target,
        "confidence": confidence,
        "review_priority": priority,
        "reason": reason,
        "required_skills": item.get("required_skills") or [],
        "aliases": item.get("aliases") or [],
        "support_jd_count": support.get("support_jd_count", 0),
        "support_company_count": support.get("support_company_count", 0),
        "repeated_cross_company_titles": repeated_titles,
        "original_classification": item.get("classification", ""),
        "candidate_gate_passed": item.get("candidate_gate_passed", False),
        "external_api_called": False,
        "review_method": "Codex内部模型离线语义审核；未调用DeepSeek或其他外部API",
    }


def write_csv(path: Path, rows: list[dict]) -> None:
    fields = [
        "candidate_id",
        "source_cluster_id",
        "original_tentative_name",
        "internal_model_classification",
        "suggested_role_name",
        "suggested_existing_job",
        "merge_target_candidate_id",
        "confidence",
        "review_priority",
        "reason",
        "required_skills",
        "aliases",
        "support_jd_count",
        "support_company_count",
        "repeated_cross_company_titles",
        "original_classification",
        "candidate_gate_passed",
        "external_api_called",
        "review_method",
    ]
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            output = dict(row)
            output["required_skills"] = "；".join(row["required_skills"])
            output["aliases"] = "；".join(row["aliases"])
            output["repeated_cross_company_titles"] = "；".join(
                f"{entry.get('title', '')}({entry.get('support_jd_count', 0)}JD/{entry.get('support_company_count', 0)}企业)"
                for entry in row["repeated_cross_company_titles"]
            )
            writer.writerow(output)


def write_report(path: Path, rows: list[dict]) -> None:
    counts = Counter(row["internal_model_classification"] for row in rows)
    new_rows = [row for row in rows if row["internal_model_classification"] == "潜在独立岗位候选"]
    merged_rows = [row for row in rows if row["internal_model_classification"].startswith("重复候选")]
    lines = [
        "# 新岗位候选内部模型语义审核",
        "",
        "本次审核未调用 DeepSeek 或其他外部 API，也未修改原始候选结果和岗位字典。职责抽取在全量流程中关闭，因此结论属于保守的候选级审核，不等同于最终岗位字典入库审批。",
        "",
        "## 审核结论",
        "",
    ]
    for label in [
        "潜在独立岗位候选",
        "重复候选（合并入新岗位主候选）",
        "既有岗位能力更新",
        "行业普遍能力趋势",
        "证据不足/观察中",
    ]:
        lines.append(f"- {label}：{counts.get(label, 0)} 条")
    lines.extend(["", f"合并重复技能簇后，保留 {len(new_rows)} 个潜在独立岗位候选。", "", "## 保留的新岗位候选", ""])
    for row in sorted(new_rows, key=lambda value: value["candidate_id"]):
        lines.append(
            f"- {row['candidate_id']}｜{row['suggested_role_name']}｜置信度 {row['confidence']:.2f}：{row['reason']}"
        )
    lines.extend(["", "## 合并关系", ""])
    for row in sorted(merged_rows, key=lambda value: value["candidate_id"]):
        lines.append(
            f"- {row['candidate_id']} → {row['merge_target_candidate_id']}（{row['suggested_role_name']}）"
        )
    lines.extend(
        [
            "",
            "## 使用边界",
            "",
            "- 这是一轮无需外部 API 的语义初审，可直接用于压缩人工审核队列。",
            "- 保留的新岗位仍需恢复职责抽取或抽查完整 JD，确认职责闭环后才能写入正式岗位字典。",
            "- “证据不足/观察中”不等于否定，只表示当前全量结果不足以支持岗位级结论。",
            "",
        ]
    )
    path.write_text("\n".join(lines), encoding="utf-8")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--input",
        type=Path,
        default=Path(
            "outputs/current/full_run_zero_llm_20220807/"
            "new_job_discovery_v2_guarded/候选新岗位发现结果表.json"
        ),
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path(
            "outputs/current/full_run_zero_llm_20220807/new_job_internal_review_v2"
        ),
    )
    args = parser.parse_args()

    candidates = json.loads(args.input.read_text(encoding="utf-8-sig"))
    rows = [adjudicate(item) for item in candidates]
    numbers = {candidate_number(row["candidate_id"]) for row in rows}
    if len(rows) != 196 or numbers != set(range(1, 197)):
        raise ValueError(f"Expected candidates 001..196 exactly once, got {len(rows)} rows")

    args.output_dir.mkdir(parents=True, exist_ok=True)
    (args.output_dir / "自主模型语义审核结果.json").write_text(
        json.dumps(rows, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    write_csv(args.output_dir / "自主模型语义审核结果.csv", rows)
    write_report(args.output_dir / "自主模型语义审核说明.md", rows)
    print(json.dumps(Counter(row["internal_model_classification"] for row in rows), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
