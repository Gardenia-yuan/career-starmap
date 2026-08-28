"""Audit every annotation in job_match_relevance.json.

The output is a review document, not an automatic rewrite of the relevance
table.  Ambiguous relations are deliberately reported as ``需人工复核``.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
TABLE_PATH = ROOT / "data/evaluation/llm_gen/job_match_relevance.json"
ALIASES_PATH = ROOT / "data/evaluation/llm_gen/position_aliases.json"
OUTPUT_PATH = ROOT / "data/evaluation/llm_gen/job_match_relevance_validation.md"


def canon(name: str, aliases: dict[str, str]) -> str:
    return aliases.get(name, name)


def groups(role: str) -> set[str]:
    result: set[str] = set()
    if any(x in role for x in ("产品经理", "产品专家")):
        result.add("product")
    if any(x in role for x in ("测试", "质量")):
        result.add("testing")
    if any(x in role for x in ("前端", "Android", "iOS", "Unity", "U3D", "UE4", "AR/VR", "游戏")):
        result.add("client")
    if any(x in role for x in ("售前", "售后", "技术支持", "解决方案", "实施", "系统集成", "驻场")):
        result.add("support")
    if any(x in role for x in ("网络", "信息安全", "网络安全", "渗透", "功能安全", "数据安全")):
        result.add("security")
    if any(x in role for x in ("云计算", "云平台", "云架构", "运维", "平台架构", "系统运维", "系统工程", "运维开发")):
        result.add("cloud_ops")
    if any(x in role for x in ("BI", "ETL", "数仓", "数据仓库", "数据库", "DBA", "大数据", "数据工程", "数据开发", "数据治理", "数据架构", "数据建模")):
        result.add("data_engineering")
    if any(x in role for x in ("分析师", "数据科学家", "数据挖掘", "量化", "风控", "商业数据", "金融数据", "电商数据", "游戏数据")):
        result.add("data_analytics")
    if any(x in role for x in ("算法", "人工智能", "机器学习", "深度学习", "大模型", "多模态", "视觉", "图像", "自然语言", "语音", "推荐", "搜索", "感知", "SLAM")):
        result.add("ai")
    if any(x in role for x in ("嵌入式", "硬件", "FPGA", "ASIC", "芯片", "物联网", "智能家居", "智能制造")):
        result.add("embedded")
    if any(x in role for x in ("机器人", "自动驾驶", "智能驾驶", "无人机", "导航", "路径规划", "运动控制")):
        result.add("robotics")
    if any(x in role for x in ("后端", "服务端", "Java", "Python", "Go/", "PHP", ".NET", "C#", "C/C++", "C++", "软件开发", "软件研发", "系统开发", "全栈")):
        result.add("backend")
    return result


def core(role: str) -> str:
    value = role.replace("AI", "人工智能").replace("C/C++", "C++")
    for token in ("工程师", "开发", "研发", "经理", "专家", "架构师", "研究员", "技术", "软件", "应用"):
        value = value.replace(token, "")
    return value.replace(" ", "").replace("/", "")


def inferred_level(left: str, right: str) -> tuple[float | None, str]:
    """Infer a conservative expected level and a human-readable reason."""
    if left == right:
        return None, "同名岗位不应写入 annotations"

    # Direct parent/specialization wording.  This intentionally does not
    # treat every shared word such as “数据” as an exact parent-child pair.
    l, r = core(left), core(right)
    if len(l) >= 2 and len(r) >= 2 and (l in r or r in l):
        return 1.0, "岗位核心名称存在直接包含关系，疑似父类与专门化子类"

    lg, rg = groups(left), groups(right)
    if "product" in (lg ^ rg):
        return 0.5, "产品岗位与技术岗位之间存在迁移能力，但职责不同"
    common = lg & rg
    if common:
        if common == {"data_engineering"} or common == {"data_analytics"}:
            return 0.9, "同属数据岗位族，核心工作对象和方法高度重合"
        if common & {"data_engineering", "data_analytics"}:
            return 0.5, "数据工程与数据分析相邻，存在较强能力迁移"
        if common == {"embedded", "robotics"}:
            return 0.5, "嵌入式/硬件与机器人/智能驾驶相邻"
        if len(common) == 1:
            return 0.9, "同属同一技术岗位族，核心职责高度重合"

    adjacent = [
        {"backend", "cloud_ops"}, {"backend", "ai"}, {"backend", "data_engineering"},
        {"cloud_ops", "security"}, {"cloud_ops", "support"},
        {"security", "support"}, {"security", "testing"},
        {"ai", "data_analytics"}, {"ai", "robotics"}, {"ai", "embedded"},
        {"client", "backend"}, {"client", "embedded"}, {"support", "backend"},
    ]
    if any(pair <= (lg | rg) for pair in adjacent):
        return 0.5, "相邻技术方向，技能和工具具有一定迁移性"
    return None, "未识别出稳定的岗位族或能力迁移关系"


def verdict(actual: float, expected: float | None) -> tuple[str, str]:
    if expected is None:
        return "需人工复核", "规则无法确认该关系是否足够相关"
    if actual == expected:
        return "通过", "标注等级与规则判断一致"
    if actual > expected:
        return "可能偏高", f"当前标注 {actual:.1f} 高于规则建议 {expected:.1f}"
    return "可能偏低", f"当前标注 {actual:.1f} 低于规则建议 {expected:.1f}"


def main() -> None:
    table = json.loads(TABLE_PATH.read_text(encoding="utf-8"))
    aliases = json.loads(ALIASES_PATH.read_text(encoding="utf-8"))["aliases"]

    records: list[dict[str, object]] = []
    for raw_left, raw_values in table.get("annotations", {}).items():
        left = canon(raw_left, aliases)
        for raw_right, raw_value in raw_values.items():
            right = canon(raw_right, aliases)
            actual = float(raw_value)
            expected, reason = inferred_level(left, right)
            status, detail = verdict(actual, expected)
            records.append({
                "left": left,
                "right": right,
                "actual": actual,
                "expected": expected,
                "status": status,
                "reason": reason,
                "detail": detail,
            })

    records.sort(key=lambda x: (str(x["left"]), str(x["right"])))
    status_counts = Counter(str(x["status"]) for x in records)
    value_counts = Counter(float(x["actual"]) for x in records)
    by_role: dict[str, list[dict[str, object]]] = defaultdict(list)
    for record in records:
        by_role[str(record["left"])].append(record)

    lines = [
        "# 岗位相似性标注校验报告",
        "",
        "> 本报告逐条检查 `job_match_relevance.json` 中的 annotations。校验采用保守的岗位族、核心职责和能力迁移规则；`需人工复核` 表示规则不足以替代领域专家判断，不代表该关系一定错误。",
        "",
        "## 总体结果",
        "",
        f"- 校验岗位数：{len(by_role)}",
        f"- 校验关系数：{len(records)}",
        f"- 通过：{status_counts['通过']}",
        f"- 可能偏高：{status_counts['可能偏高']}",
        f"- 可能偏低：{status_counts['可能偏低']}",
        f"- 需人工复核：{status_counts['需人工复核']}",
        f"- 分值分布：1.0={value_counts[1.0]}，0.9={value_counts[0.9]}，0.5={value_counts[0.5]}",
        "",
        "判定标准：1.0 表示明确别名或直接父子岗位；0.9 表示同一岗位族且核心职责高度重合；0.5 表示存在较强能力迁移的相邻岗位。",
        "",
        "## 逐条校验",
        "",
    ]
    for role, role_records in by_role.items():
        lines.append(f"### {role}")
        lines.append("")
        lines.append("| 候选岗位 | 当前标注 | 规则建议 | 判定 | 说明 |")
        lines.append("| --- | ---: | ---: | --- | --- |")
        for item in role_records:
            expected = "—" if item["expected"] is None else f"{float(item['expected']):.1f}"
            explanation = f"{item['reason']}；{item['detail']}"
            explanation = explanation.replace("|", "\\|").replace("\n", " ")
            lines.append(
                f"| {item['right']} | {float(item['actual']):.1f} | {expected} | {item['status']} | {explanation} |"
            )
        lines.append("")

    OUTPUT_PATH.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(f"Wrote {OUTPUT_PATH}")
    print(f"Checked {len(records)} relations across {len(by_role)} roles")
    print(dict(status_counts))


if __name__ == "__main__":
    main()
