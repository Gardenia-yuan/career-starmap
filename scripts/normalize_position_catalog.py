"""Normalize catalog job titles into canonical positions and title variants."""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from pathlib import Path
import re
import unicodedata


DEFAULT_CATALOG = Path("data/evaluation/llm_gen/新一代信息技术岗位名称清单.md")
DEFAULT_OUTPUT = Path("data/evaluation/llm_gen/岗位名称结构化清单.json")
DEFAULT_REVIEW_OUTPUT = Path("data/evaluation/llm_gen/岗位名称结构化清单.md")

_PARENTHETICAL = re.compile(r"^(?P<name>.+?)（(?P<aliases>.+)）$")
_EXCLUDED_SECTIONS = {"数据来源与使用说明", "图谱建模建议"}

# Slash expressions whose components are separate market title forms, not one title.
_SLASH_EXPANSIONS: dict[str, list[tuple[str, str]]] = {
    "图像处理/图像识别算法工程师": [
        ("图像处理算法工程师", "图像处理算法工程师"),
        ("图像识别算法工程师", "图像识别算法工程师"),
    ],
    "三维视觉/三维重建算法工程师": [
        ("三维视觉算法工程师", "三维视觉算法工程师"),
        ("三维重建算法工程师", "三维重建算法工程师"),
    ],
    "量化策略研究员/量化研究员": [
        ("量化研究员", "量化策略研究员"),
        ("量化研究员", "量化研究员"),
    ],
    "数据标注师/数据标注员": [
        ("数据标注员", "数据标注师"),
        ("数据标注员", "数据标注员"),
    ],
    "无人机算法/控制相关工程师": [
        ("无人机算法工程师", "无人机算法工程师"),
        ("无人机控制工程师", "无人机控制工程师"),
        ("无人机控制工程师", "无人机控制算法工程师"),
    ],
    "无人机驾驶员/飞手": [
        ("无人机驾驶员", "无人机驾驶员"),
        ("无人机驾驶员", "飞手"),
    ],
    "Go/Golang 开发工程师": [
        ("Go 开发工程师", "Go 开发工程师"),
        ("Go 开发工程师", "Golang 开发工程师"),
    ],
    "C/C++ 开发工程师": [
        ("C 开发工程师", "C 开发工程师"),
        ("C++ 开发工程师", "C++ 开发工程师"),
    ],
    "UE4/UE 开发工程师": [
        ("UE 开发工程师", "UE4 开发工程师"),
        ("UE 开发工程师", "UE 开发工程师"),
    ],
    "AR/VR 开发工程师": [
        ("AR 开发工程师", "AR 开发工程师"),
        ("VR 开发工程师", "VR 开发工程师"),
    ],
    "FPGA/ASIC 工程师": [
        ("FPGA 工程师", "FPGA 工程师"),
        ("ASIC 工程师", "ASIC 工程师"),
    ],
}

# Only merge forms that have the same job responsibility; neighboring technical roles remain separate.
_CANONICAL_OVERRIDES = {
    "c++软件开发工程师": "C++ 开发工程师",
    "unity3d开发工程师": "Unity 开发工程师",
    "u3d开发工程师": "Unity 开发工程师",
    "嵌入式软件工程师": "嵌入式软件开发工程师",
    "智能家居技术工程师": "智能家居工程师",
    "etl开发工程师": "ETL 工程师",
    "数仓开发工程师": "数据仓库开发工程师",
    "ai产品经理": "人工智能产品经理",
}
_PREFIX_LEVELS = ("实习", "初级", "中级", "高级", "资深", "主任", "首席")
_TITLE_LEVELS = ("实习", "初级", "中级", "高级", "资深", "主任", "首席", "专家", "架构师", "经理", "负责人")
_BUSINESS_DIRECTIONS = (
    ("医疗", "医疗健康"),
    ("金融", "金融"),
    ("风控", "风险控制"),
    ("游戏", "游戏"),
    ("电商", "电子商务"),
    ("广告", "广告营销"),
    ("智能客服", "智能客服"),
    ("自动驾驶", "自动驾驶"),
    ("智能驾驶", "智能驾驶"),
    ("车载", "车载"),
    ("智能制造", "智能制造"),
    ("工业机器人", "工业自动化"),
    ("智能家居", "智能家居"),
    ("物联网", "物联网"),
    ("数据中台", "数据中台"),
    ("云平台", "云平台"),
    ("区块链", "区块链"),
    ("搜索", "搜索"),
    ("推荐", "推荐"),
)


def normalize(value: str) -> str:
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", value).strip()).lower()


def parse_catalog(path: Path) -> list[dict[str, str | list[str]]]:
    """Extract only job entries from the technical-domain sections."""
    entries: list[dict[str, str | list[str]]] = []
    section = "未分类"
    for line in path.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            section = line[3:].strip()
            continue
        if not line.startswith("- ") or section in _EXCLUDED_SECTIONS:
            continue
        label = line[2:].strip()
        match = _PARENTHETICAL.fullmatch(label)
        entries.append(
            {
                "technical_domain": section,
                "source_catalog_entry": label,
                "main_title": match.group("name") if match else label,
                "declared_variants": (
                    [item.strip() for item in match.group("aliases").split("、")]
                    if match
                    else []
                ),
            }
        )
    return entries


def extract_level(title: str) -> str | None:
    for level in _TITLE_LEVELS:
        if title.startswith(level) or title.endswith(level):
            return level
    return None


def extract_business_directions(title: str) -> list[str]:
    return [direction for keyword, direction in _BUSINESS_DIRECTIONS if keyword in title]


def build_catalog(entries: list[dict[str, str | list[str]]]) -> list[dict[str, object]]:
    """Create canonical records while preserving every original title expression."""
    main_titles = {normalize(str(entry["main_title"])) for entry in entries}
    groups: dict[str, dict[str, object]] = {}

    def add_form(
        canonical: str,
        title: str,
        technical_domain: str,
        source_entry: str,
        origin: str,
    ) -> None:
        override = _CANONICAL_OVERRIDES.get(normalize(canonical))
        canonical = override or canonical
        for prefix in _PREFIX_LEVELS:
            if canonical.startswith(prefix):
                without_level = canonical[len(prefix) :].strip()
                if normalize(without_level) in main_titles:
                    canonical = without_level
                break
        key = normalize(canonical)
        group = groups.setdefault(
            key,
            {
                "canonical_position": canonical,
                "technical_domains": set(),
                "source_catalog_entries": set(),
                "forms": {},
            },
        )
        group["technical_domains"].add(technical_domain)
        group["source_catalog_entries"].add(source_entry)
        form_key = normalize(title)
        form = group["forms"].setdefault(
            form_key,
            {
                "title": title,
                "job_level": extract_level(title),
                "business_directions": extract_business_directions(title),
                "origins": set(),
                "source_catalog_entries": set(),
            },
        )
        form["origins"].add(origin)
        form["source_catalog_entries"].add(source_entry)

    for entry in entries:
        domain = str(entry["technical_domain"])
        source_entry = str(entry["source_catalog_entry"])
        main_title = str(entry["main_title"])
        declared_variants = list(entry["declared_variants"])
        if main_title in _SLASH_EXPANSIONS:
            for canonical, title in _SLASH_EXPANSIONS[main_title]:
                add_form(canonical, title, domain, source_entry, "slash_expansion")
            continue
        add_form(main_title, main_title, domain, source_entry, "catalog_main_title")
        for title in declared_variants:
            add_form(main_title, title, domain, source_entry, "catalog_parenthetical_variant")

    output: list[dict[str, object]] = []
    for group in groups.values():
        canonical = str(group["canonical_position"])
        forms = list(group["forms"].values())
        canonical_form = next(
            (form for form in forms if normalize(str(form["title"])) == normalize(canonical)),
            None,
        )
        canonical_attributes = {
            "job_level": canonical_form["job_level"] if canonical_form else extract_level(canonical),
            "business_directions": (
                canonical_form["business_directions"]
                if canonical_form
                else extract_business_directions(canonical)
            ),
        }
        variants = []
        for form in forms:
            if normalize(str(form["title"])) == normalize(canonical):
                continue
            variants.append(
                {
                    "title": form["title"],
                    "job_level": form["job_level"],
                    "business_directions": form["business_directions"],
                    "origins": sorted(form["origins"]),
                    "source_catalog_entries": sorted(form["source_catalog_entries"]),
                }
            )
        output.append(
            {
                "canonical_position": canonical,
                "technical_domains": sorted(group["technical_domains"]),
                "canonical_attributes": canonical_attributes,
                "title_variants": sorted(variants, key=lambda item: normalize(str(item["title"]))),
                "source_catalog_entries": sorted(group["source_catalog_entries"]),
            }
        )
    return sorted(output, key=lambda item: normalize(str(item["canonical_position"])))


def render_review(records: list[dict[str, object]]) -> str:
    lines = [
        "# 岗位名称结构化清单",
        "",
        "- `规范岗位`为图谱稳定节点名称；括号内别名、斜杠表达和高置信度同义称谓记录为岗位变体。",
        "- `职级`仅来自岗位名称中显式出现的职级词；为空表示名称未提供职级，不代表任职要求无职级。",
        "- `业务方向`仅从岗位名称可直接识别的行业/业务场景抽取；技术领域由原清单章节保留。",
        "",
        "| 规范岗位 | 技术领域 | 职级 | 业务方向 | 岗位变体 |",
        "| --- | --- | --- | --- | --- |",
    ]
    for record in records:
        attributes = record["canonical_attributes"]
        variants = record["title_variants"]
        variant_text = "；".join(
            f"{variant['title']}"
            + (f"（{variant['job_level']}）" if variant["job_level"] else "")
            for variant in variants
        ) or "无"
        lines.append(
            "| {canonical} | {domains} | {level} | {directions} | {variants} |".format(
                canonical=record["canonical_position"],
                domains="、".join(record["technical_domains"]),
                level=attributes["job_level"] or "未标注",
                directions="、".join(attributes["business_directions"]) or "未标注",
                variants=variant_text,
            )
        )
    lines.append("")
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--review-output", type=Path, default=DEFAULT_REVIEW_OUTPUT)
    args = parser.parse_args()

    entries = parse_catalog(args.catalog)
    records = build_catalog(entries)
    payload = {
        "schema_version": "1.0",
        "source_catalog": str(args.catalog).replace("\\", "/"),
        "source_catalog_entry_count": len(entries),
        "canonical_position_count": len(records),
        "field_definitions": {
            "canonical_position": "用于图谱节点和检索归一化的稳定岗位名称。",
            "title_variants": "招聘数据中的名称变体及其显式职级、业务方向。",
            "technical_domains": "原岗位清单的技术领域章节。",
            "business_directions": "仅由岗位名称直接体现的业务/行业场景。",
        },
        "positions": records,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    args.review_output.parent.mkdir(parents=True, exist_ok=True)
    args.review_output.write_text(render_review(records), encoding="utf-8")
    print(
        f"Wrote {args.output} with {len(records)} canonical positions "
        f"from {len(entries)} catalog entries."
    )
    print(f"Wrote {args.review_output}.")


if __name__ == "__main__":
    main()
