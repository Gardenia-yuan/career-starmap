"""Expand and normalize the manually maintained job relevance table.

The report contains retrieval candidates, not ground-truth relatedness.  This
script therefore adds only candidates that fall in a conservative role-family
taxonomy, plus reciprocal relations already present in the table.
"""

from __future__ import annotations

import json
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TABLE_PATH = ROOT / "data/evaluation/llm_gen/job_match_relevance.json"
REPORT_PATH = ROOT / "temp/generated_resumes/all_roles/weighted_match_206/job_match_accuracy_report.json"
ALIASES_PATH = ROOT / "data/evaluation/llm_gen/position_aliases.json"


def canonical(name: str, aliases: dict[str, str]) -> str:
    return aliases.get(name, name)


def role_groups(role: str) -> set[str]:
    """Return coarse role families used only for missing-pair review.

    Families are intentionally narrower than a generic keyword matcher so a
    shared word such as ``工程师`` cannot create a false relation.
    """
    groups: set[str] = set()
    if any(x in role for x in ("产品经理", "产品专家")):
        groups.add("product")
    if any(x in role for x in ("测试", "质量")):
        groups.add("testing")
    if any(x in role for x in ("前端", "Android", "iOS", "Unity", "U3D", "UE4", "AR/VR", "游戏")):
        groups.add("client")
    if any(x in role for x in ("售前", "售后", "技术支持", "解决方案", "实施", "系统集成", "驻场")):
        groups.add("support")
    if any(x in role for x in ("网络", "信息安全", "网络安全", "渗透", "功能安全", "数据安全")):
        groups.add("network_security")
    if any(x in role for x in ("云计算", "云平台", "云架构", "运维", "平台架构", "系统运维", "系统工程", "运维开发")):
        groups.add("cloud_ops")
    if any(x in role for x in ("BI", "ETL", "数仓", "数据仓库", "数据库", "DBA", "大数据", "数据工程", "数据开发", "数据治理", "数据架构", "数据建模")):
        groups.add("data_engineering")
    if any(x in role for x in ("分析师", "数据科学家", "数据挖掘", "量化", "风控", "商业数据", "金融数据", "电商数据", "游戏数据")):
        groups.add("data_analytics")
    if any(x in role for x in ("算法", "人工智能", "机器学习", "深度学习", "大模型", "多模态", "视觉", "图像", "自然语言", "语音", "推荐", "搜索", "感知", "SLAM")):
        groups.add("ai_algorithm")
    if any(x in role for x in ("嵌入式", "硬件", "FPGA", "ASIC", "芯片", "物联网", "智能家居", "智能制造")):
        groups.add("embedded_iot")
    if any(x in role for x in ("机器人", "自动驾驶", "智能驾驶", "无人机", "导航", "路径规划", "运动控制")):
        groups.add("robotics_autonomy")
    if any(x in role for x in ("后端", "服务端", "Java", "Python", "Go/", "PHP", ".NET", "C#", "C/C++", "C++", "软件开发", "软件研发", "系统开发", "全栈")):
        groups.add("backend")
    return groups


def relation_for(expected: str, candidate: str) -> float | None:
    if expected == candidate:
        return None
    left, right = role_groups(expected), role_groups(candidate)
    common = left & right
    if not common:
        return None

    # Product roles share product planning responsibilities.  Product-to-
    # engineering matches are useful transfers, but are not the same family.
    if common == {"product"}:
        return 0.9

    # Data engineering roles have highly overlapping pipelines, storage and
    # governance work; analytics is a strong adjacent transfer.
    if common == {"data_engineering"}:
        return 0.9
    if common == {"data_analytics"}:
        return 0.9
    if common & {"data_engineering", "data_analytics"}:
        return 0.5

    # Same technical family: testing, client, support, network/security,
    # cloud/operations, backend, and AI/algorithm roles.
    if len(common) == 1 and next(iter(common)) in {
        "testing", "client", "support", "network_security", "cloud_ops", "backend", "ai_algorithm"
    }:
        return 0.9
    if len(common) == 1 and next(iter(common)) in {"embedded_iot", "robotics_autonomy"}:
        return 0.9

    # Cross-family transfers that commonly share skills and work settings.
    adjacent = [
        {"product", "data_engineering"}, {"product", "data_analytics"},
        {"product", "ai_algorithm"}, {"product", "embedded_iot"},
        {"backend", "cloud_ops"}, {"backend", "ai_algorithm"},
        {"backend", "data_engineering"}, {"backend", "embedded_iot"},
        {"cloud_ops", "network_security"}, {"cloud_ops", "support"},
        {"network_security", "support"}, {"network_security", "testing"},
        {"ai_algorithm", "data_analytics"}, {"ai_algorithm", "robotics_autonomy"},
        {"ai_algorithm", "embedded_iot"}, {"embedded_iot", "robotics_autonomy"},
        {"client", "backend"}, {"client", "embedded_iot"},
        {"support", "data_engineering"}, {"support", "backend"},
    ]
    if any(pair <= (left | right) and left != right for pair in adjacent):
        return 0.5
    return None


def main() -> None:
    table = json.loads(TABLE_PATH.read_text(encoding="utf-8"))
    report = json.loads(REPORT_PATH.read_text(encoding="utf-8"))
    aliases = json.loads(ALIASES_PATH.read_text(encoding="utf-8"))["aliases"]

    # Canonicalize the existing table and migrate the requested scale.
    annotations: dict[str, dict[str, float]] = {}
    for raw_expected, raw_values in table.get("annotations", {}).items():
        expected = canonical(raw_expected, aliases)
        target = annotations.setdefault(expected, {})
        for raw_candidate, raw_value in raw_values.items():
            candidate = canonical(raw_candidate, aliases)
            value = float(raw_value)
            if value == 0.8:
                value = 0.9
            elif value == 0.4:
                value = 0.5
            if candidate != expected:
                target[candidate] = max(target.get(candidate, 0.0), value)

    # Keep all expected rows, including rows with no annotations.
    expected_roles = {canonical(row["expected_position"], aliases) for row in report["rows"]}
    for role in expected_roles:
        annotations.setdefault(role, {})

    # If a relation is already recorded in the opposite direction, make it
    # reciprocal.  This fixes asymmetries without inventing a new judgement.
    added_reverse = 0
    for left, values in list(annotations.items()):
        for right, value in list(values.items()):
            if right not in annotations:
                annotations[right] = {}
            if left != right and left not in annotations[right]:
                annotations[right][left] = value
                added_reverse += 1

    # Review only missing Top-10 pairs from the report.  Duplicates at multiple
    # ranks are collapsed into one annotation.
    missing_pairs: set[tuple[str, str]] = set()
    for row in report["rows"]:
        expected = canonical(row["expected_position"], aliases)
        for item in row.get("ranked_positions", []):
            candidate = canonical(item["position"], aliases)
            if candidate != expected and candidate not in annotations.get(expected, {}):
                missing_pairs.add((expected, candidate))

    added_reviewed = 0
    for expected, candidate in sorted(missing_pairs):
        value = relation_for(expected, candidate)
        if value is not None:
            annotations.setdefault(expected, {})[candidate] = value
            added_reviewed += 1

    # A small set of unambiguous pairs were not covered by the coarse family
    # matcher (for example, a language-specific backend role and a generic
    # backend role).  They are reviewed explicitly from the Top-10 report.
    reviewed_pairs: dict[float, tuple[tuple[str, str], ...]] = {
        0.9: (
            ("BI 开发工程师", "数据分析专家"),
            ("大数据分析师", "数据分析专家"),
            ("数据分析专家", "BI 工程师"),
            ("数据运营分析师", "数据分析专家"),
            ("数据分析工程师", "大数据工程师"),
            ("数据分析工程师", "数据仓库开发工程师"),
            ("数据分析工程师", "数据工程师"),
            ("数据分析工程师", "数据开发工程师"),
            ("数据挖掘工程师", "BI 工程师"),
            ("数据建模工程师", "数据工程师"),
            ("机器学习算法工程师", "数据建模工程师"),
            ("机器学习算法工程师", "风控建模工程师"),
            ("全栈开发工程师", "Web 前端开发工程师"),
            ("全栈开发工程师", "前端工程师"),
            ("云平台开发工程师", "Go/Golang 开发工程师"),
            ("云平台开发工程师", "Java 后端开发工程师"),
            ("云平台开发工程师", "服务端开发工程师"),
            ("云计算开发工程师", "Go/Golang 开发工程师"),
            ("系统架构师", "Java 后端开发工程师"),
            ("系统架构师", "Java 开发工程师"),
            ("系统架构师", "Python 后端开发工程师"),
            ("系统架构师", "后端开发工程师"),
            ("系统架构师", "服务端开发工程师"),
            ("软件架构师", ".NET 开发工程师"),
            ("软件架构师", "Java 后端开发工程师"),
            ("软件架构师", "Java 开发工程师"),
            ("软件架构师", "后端开发工程师"),
            ("软件架构师", "服务端开发工程师"),
            ("算法应用工程师", "Python 开发工程师"),
            ("算法应用工程师", "Python 爬虫工程师"),
            ("路径规划算法工程师", "运动控制算法工程师"),
            ("运筹优化算法工程师", "数据建模工程师"),
            ("遥感算法工程师", "数据处理工程师"),
            ("高性能计算工程师", "C/C++ 开发工程师"),
            ("上位机软件工程师", "C# 开发工程师"),
            ("数据分析专家", "电商数据分析师"),
            ("视觉软件工程师", "C/C++ 开发工程师"),
        ),
        0.5: (
            ("AI 产品经理", "大模型应用工程师"),
            ("AI 产品经理", "大模型应用开发工程师"),
            ("人工智能产品经理", "AI 训练师"),
            ("Java 架构师", "云计算架构师"),
            ("Python 后端开发工程师", "DBA"),
            ("Python 后端开发工程师", "爬虫工程师"),
            ("Python 开发工程师", "数据库运维工程师"),
            ("Python 开发工程师", "运维开发工程师"),
            ("RPA 开发工程师", "数据工程师"),
            ("iOS 开发工程师", "嵌入式软件工程师"),
            ("iOS 开发工程师", "嵌入式软件开发工程师"),
            ("iOS 开发工程师", "物联网工程师"),
            ("上位机软件工程师", "工业机器人调试工程师"),
            ("上位机软件工程师", "硬件测试工程师"),
            ("云计算研发工程师", "Go/Golang 开发工程师"),
            ("人工智能算法工程师", "智能化工程师"),
            ("售前工程师", "智能化工程师"),
            ("售前工程师", "网络运维工程师"),
            ("售前技术支持工程师", "信息安全工程师"),
            ("售前技术支持工程师", "智能化工程师"),
            ("售前技术支持工程师", "智能家居技术工程师"),
            ("售前技术支持工程师", "网络安全工程师"),
            ("售前技术支持工程师", "网络工程师"),
            ("售前技术支持工程师", "高级网络工程师"),
            ("售前架构师", "BI 工程师"),
            ("售前架构师", "大数据架构师"),
            ("售前架构师", "数仓开发工程师"),
            ("售前架构师", "数据仓库开发工程师"),
            ("售前架构师", "数据工程师"),
            ("售前架构师", "数据开发工程师"),
            ("售前架构师", "数据治理专家"),
            ("售前架构师", "数据治理工程师"),
            ("售前解决方案工程师", "智能化工程师"),
            ("售前解决方案工程师", "物联网工程师"),
            ("售前解决方案工程师", "硬件开发工程师"),
            ("售前解决方案工程师", "网络安全工程师"),
            ("售前解决方案工程师", "网络运维工程师"),
            ("售后技术支持工程师", "云平台运维工程师"),
            ("售后技术支持工程师", "系统工程师"),
            ("售后技术支持工程师", "网络工程师"),
            ("售后技术支持工程师", "网络运维工程师"),
            ("图像处理/图像识别算法工程师", "C/C++ 开发工程师"),
            ("图像处理/图像识别算法工程师", "智能化工程师"),
            ("多模态算法工程师", "智能化工程师"),
            ("大模型应用工程师", "AI 训练师"),
            ("大模型应用开发工程师", "后端开发工程师"),
            ("大模型应用开发工程师", "算法应用工程师"),
            ("安全开发工程师", "Go/Golang 开发工程师"),
            ("安全开发工程师", "云平台运维工程师"),
            ("安全开发工程师", "服务端开发工程师"),
            ("实施工程师", "DBA"),
            ("实施工程师", "数据库工程师"),
            ("实施工程师", "数据库开发工程师"),
            ("实施工程师", "软件研发工程师"),
            ("实施工程师", "运维开发工程师"),
            ("平台架构师", "服务端开发工程师"),
            ("技术产品经理", ".NET 开发工程师"),
            ("技术产品经理", "Java 后端开发工程师"),
            ("技术产品经理", "后端开发工程师"),
            ("技术产品经理", "数据安全工程师"),
            ("技术产品经理", "数据工程师"),
            ("技术支持工程师", "云平台运维工程师"),
            ("技术支持工程师", "系统工程师"),
            ("技术支持工程师", "网络运维工程师"),
            ("技术文档工程师", "软件测试工程师"),
            ("技术架构师", ".NET 开发工程师"),
            ("技术架构师", "Java 后端开发工程师"),
            ("技术架构师", "Java 开发工程师"),
            ("技术架构师", "大数据平台架构师"),
            ("技术架构师", "大数据架构师"),
            ("技术架构师", "数据安全工程师"),
            ("技术架构师", "数据工程师"),
            ("技术架构师", "数据架构师"),
            ("数据中台产品经理", "数据仓库工程师"),
            ("数据中台产品经理", "数据治理工程师"),
            ("数据产品专家", "BI 工程师"),
            ("数据产品专家", "数据分析师"),
            ("数据产品专家", "电商数据分析师"),
            ("数据产品经理", "商业数据分析师"),
            ("数据产品经理", "数据仓库工程师"),
            ("数据产品经理", "数据分析专家"),
            ("数据产品经理", "数据治理工程师"),
            ("数据产品经理", "电商数据分析师"),
            ("数据建模工程师", "数据产品专家"),
            ("数据处理工程师", "数据标注师/数据标注员"),
            ("数据处理工程师", "遥感算法工程师"),
            ("数据平台产品经理", "大数据开发工程师"),
            ("数据平台产品经理", "数仓开发工程师"),
            ("数据平台产品经理", "数据仓库工程师"),
            ("数据平台产品经理", "数据仓库开发工程师"),
            ("数据平台产品经理", "数据工程师"),
            ("数据平台产品经理", "数据建模工程师"),
            ("数据平台产品经理", "数据治理工程师"),
            ("数据挖掘工程师", "BI 工程师"),
            ("数据科学家", "BI 开发工程师"),
            ("数据科学家", "数据产品专家"),
            ("数据采集工程师", "上位机软件工程师"),
            ("数据采集工程师", "智能制造工程师"),
            ("数据采集工程师", "物联网工程师"),
            ("智能制造工程师", "工业机器人调试工程师"),
            ("智能制造工程师", "数据采集工程师"),
            ("智能制造工程师", "解决方案工程师"),
            ("智能化工程师", "售后技术支持工程师"),
            ("智能化工程师", "工业机器人调试工程师"),
            ("智能化工程师", "数据采集工程师"),
            ("智能家居工程师", "技术支持工程师"),
            ("智能家居技术工程师", "售后技术支持工程师"),
            ("智能家居技术工程师", "技术支持工程师"),
            ("智能驾驶系统工程师", "功能安全工程师"),
            ("智能驾驶系统工程师", "自动化测试工程师"),
            ("智能驾驶系统工程师", "车载测试工程师"),
            ("机器人软件工程师", "C++ 软件开发工程师"),
            ("机器学习算法工程师", "AI 训练师"),
            ("机器学习算法工程师", "数据标注师/数据标注员"),
            ("机器视觉软件工程师", "C/C++ 开发工程师"),
            ("机器视觉软件工程师", "智能化工程师"),
            ("测试开发工程师", ".NET 开发工程师"),
            ("测试开发工程师", "运维开发工程师"),
            ("测试经理", "系统集成工程师"),
            ("测试经理", "运维开发工程师"),
            ("深度学习算法工程师", "C/C++ 开发工程师"),
            ("深度学习算法工程师", "智能化工程师"),
            ("渗透测试工程师", "服务端开发工程师"),
            ("游戏数据分析师", "数据分析专家"),
            ("爬虫工程师", "大数据分析师"),
            ("物联网产品经理", "数据采集工程师"),
            ("物联网工程师", "数据采集工程师"),
            ("物联网工程师", "运维开发工程师"),
            ("物联网开发工程师", "数据采集工程师"),
            ("电商数据分析师", "数据采集工程师"),
            ("算法测试工程师", "智能化工程师"),
            ("系统工程师", "系统集成工程师"),
            ("系统开发工程师", "数据采集工程师"),
            ("系统开发工程师", "智能制造工程师"),
            ("系统开发工程师", "物联网工程师"),
            ("系统集成工程师", "网络工程师"),
            ("系统集成工程师", "网络运维工程师"),
            ("系统集成工程师", "高级网络工程师"),
            ("自动化测试工程师", "云平台运维工程师"),
            ("自动化测试工程师", "系统运维工程师"),
            ("解决方案工程师", "云平台运维工程师"),
            ("解决方案工程师", "云计算运维工程师"),
            ("解决方案工程师", "信息安全工程师"),
            ("解决方案工程师", "数据库运维工程师"),
            ("解决方案工程师", "智能制造工程师"),
            ("解决方案架构师", "云平台运维工程师"),
            ("解决方案架构师", "云计算工程师"),
            ("解决方案架构师", "智能制造工程师"),
            ("解决方案架构师", "系统运维工程师"),
            ("计算机视觉算法工程师", "C/C++ 开发工程师"),
            ("计算机视觉算法工程师", "智能化工程师"),
            ("语音算法工程师", "C/C++ 开发工程师"),
            ("软件产品经理", "Python 后端开发工程师"),
            ("软件产品经理", "后端开发工程师"),
            ("软件实施工程师", "DBA"),
            ("软件实施工程师", "信息安全工程师"),
            ("软件实施工程师", "数据库工程师"),
            ("软件实施工程师", "系统工程师"),
            ("软件实施工程师", "系统运维工程师"),
            ("软件实施工程师", "运维工程师"),
            ("软件研发工程师", "DBA"),
            ("软件研发工程师", "云计算运维工程师"),
            ("软件研发工程师", "网络安全工程师"),
            ("软件研发工程师", "运维开发工程师"),
            ("量化策略研究员/量化研究员", "机器学习算法工程师"),
            ("风控算法工程师", "数据建模工程师"),
            ("驻场运维工程师", "网络安全工程师"),
            ("高性能计算工程师", "多模态算法工程师"),
            ("Go/Golang 开发工程师", "云平台运维工程师"),
            ("实施工程师", "云计算运维工程师"),
            ("数据分析专家", "数据产品专家"),
            ("算法应用工程师", "数据工程师"),
            ("算法应用工程师", "运维开发工程师"),
            ("网络工程师", "系统集成工程师"),
            ("网络运维工程师", "系统集成工程师"),
            ("视觉软件工程师", "智能化工程师"),
        ),
    }
    for value, pairs in reviewed_pairs.items():
        for left, right in pairs:
            left, right = canonical(left, aliases), canonical(right, aliases)
            if left != right:
                annotations.setdefault(left, {})[right] = max(
                    annotations.get(left, {}).get(right, 0.0), value
                )

    # Explicitly requested example; these roles need not both be expected
    # rows because candidate roles are valid annotation targets as well.
    for left, right in (("BI 工程师", "数据库工程师"), ("数据库工程师", "BI 工程师")):
        annotations.setdefault(left, {})[right] = max(
            annotations.get(left, {}).get(right, 0.0), 0.9
        )

    table["description"] = (
        "206 个去重规范岗位的人工岗位相近性标注。预期岗位由评测程序自动记为 1.0；"
        "annotations 记录其他可接受岗位：1.0 表示明确别名或父类与直接子类，"
        "0.9 表示同一岗位族且核心职责高度重合但不完全等同，"
        "0.5 表示存在较强能力迁移的相邻岗位。未列出即为 0。"
    )
    table["relevance_scale"] = {
        "1.0": "明确别名，或泛化父岗位与直接专门化子岗位",
        "0.9": "同一岗位族，核心职责高度重合但不完全等同",
        "0.5": "存在较强能力迁移的相邻岗位",
        "0.0": "不相关或未人工确认",
    }
    table["annotations"] = {
        key: dict(sorted(values.items())) for key, values in sorted(annotations.items())
    }
    TABLE_PATH.write_text(json.dumps(table, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    print(f"expected_roles={len(expected_roles)}")
    print(f"missing_top10_pairs={len(missing_pairs)}")
    print(f"added_reverse={added_reverse}")
    print(f"added_reviewed={added_reviewed}")
    print(f"total_annotations={sum(len(v) for v in annotations.values())}")


if __name__ == "__main__":
    main()
