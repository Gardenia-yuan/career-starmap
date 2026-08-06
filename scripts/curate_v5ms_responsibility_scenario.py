"""Curate the v5MS responsibility and scenario runtime dictionaries.

The v4 candidate files mixed runtime taxonomy entries with historical mappings
and pending-review material.  This script keeps the runtime dictionaries small,
auditable, and idempotent while the parent snapshot remains available for
provenance.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
VERSION_DIR = ROOT / "data" / "dictionaries" / "versions" / "v5MS"
RESPONSIBILITY_PATH = VERSION_DIR / "responsibility_dict.reviewed.json"
SCENARIO_PATH = VERSION_DIR / "scenario_dict.reviewed.json"


RISKY_RESPONSIBILITY_ALIASES = {
    "核心模块编码实现": {"模块优化"},
    "云平台PaaS与DevOps交付": {"云平台建设"},
    "安全运维与网络设备维护": {"弱电维护"},
    "硬件嵌入式与设备联调": {"设备调试"},
    "售前方案与POC支持": {"技术交流"},
    "实施交付与客户技术支持": {"实施支持"},
    "经营战略与业务规划": {"经营管理"},
    "硬件电路与PCB设计": {"硬件开发"},
    "生产制造与装配维护": {"制造维护"},
    "行政人事财务支持": {"后台数据维护"},
    "科研博士后与前沿课题研究": {"前沿技术探索"},
}

RESPONSIBILITY_ALIAS_ADDITIONS = {
    "接口集成与系统对接": {"系统集成"},
}


SCENARIO_ALIASES = {
    "办公自动化": ["办公自动化", "办公流程自动化", "OA系统", "文档智能", "RPA办公"],
    "工业自动化": ["工业自动化", "PLC控制", "自动化产线", "运动控制", "工业控制"],
}


SCENARIO_EVIDENCE = {
    "智能客服": [
        "招聘岗位：智能化客服系统程序开发专才——AI自动语音客服项目",
        "负责智能客服、客服机器人或智能语音客服相关系统建设",
    ],
    "知识库问答": [
        "负责企业知识库、RAG问答和检索增强生成应用建设",
    ],
    "智能制造": [
        "将机器学习和深度学习技术应用于智能工厂建设",
        "负责工业互联网行业解决方案构建",
        "研究AI技术在工业生产各环节的应用并持续优化",
    ],
    "智慧城市/政务": [
        "负责数字政府、智慧城市或一网统管相关平台建设",
        "负责智慧社区及IBMS物联网平台的设计和构建",
        "熟悉城市生命线、智慧住建或智慧城管业务",
    ],
    "智慧交通/车联网": [
        "负责车联网业务车端和移动端应用开发",
        "了解自动驾驶法规及功能质量相关要求",
        "负责智慧交通、车路协同或智能座舱相关系统建设",
    ],
    "金融科技": [
        "具有证券、银行、保险或金融科技项目经验",
        "负责智能风控、量化交易或金融大数据相关工作",
    ],
    "电商与营销广告": [
        "负责电商平台产品信息维护管理",
        "负责广告投放、推荐广告或精准营销效果优化",
    ],
    "教育培训": [
        "负责智慧教育、在线教育或智能教学平台建设",
        "参与教育科技产品的课程与教学应用设计",
    ],
    "医疗健康": [
        "负责智慧医院、区域医疗及医疗大数据相关应用",
        "负责医学影像、临床决策或健康管理平台建设",
    ],
    "智能家居/IoT": [
        "负责智能家居产品固件研发及物联网平台接入",
        "具备智能照明、智能门锁或家庭自动化项目经验",
    ],
    "办公自动化": [
        "负责OA系统、文档智能或办公流程自动化应用建设",
    ],
    "数据分析决策": [
        "通过数据分析挖掘业务价值并为经营决策提供支持",
        "负责BI报表、数据看板或指标分析体系建设",
    ],
    "工业自动化": [
        "负责PLC控制、自动化产线或工业控制系统开发",
        "负责运动控制及工业设备联调优化",
    ],
}


SCENARIO_ADDITIONS = [
    {
        "scenario_id": "SCENE_014",
        "standard_name": "云计算与算力基础设施",
        "aliases": ["云计算平台", "云基础设施", "云原生平台", "智算中心", "算力中心"],
        "definition": "面向云计算平台、云原生基础设施、智算中心和算力资源开展建设、交付或运营。",
        "evidence_examples": [
            "负责云计算平台、云原生基础设施或智算中心相关建设",
            "负责算力资源平台的架构设计、部署和运营",
        ],
        "confidence": 0.9,
    },
    {
        "scenario_id": "SCENE_015",
        "standard_name": "网络通信与信息安全",
        "aliases": ["网络安全", "信息安全", "安全运营", "威胁检测", "安全数据平台", "通信网络"],
        "definition": "面向通信网络、网络安全、威胁检测和安全运营等场景开展产品或系统建设。",
        "evidence_examples": [
            "负责安全数据平台、威胁检测或安全运营体系建设",
            "负责通信网络及相关安全产品的设计与交付",
        ],
        "confidence": 0.9,
    },
    {
        "scenario_id": "SCENE_016",
        "standard_name": "机器人与智能装备",
        "aliases": ["服务机器人", "建筑机器人", "特种机器人", "机器人产品", "智能机器人", "智能装备"],
        "definition": "面向服务机器人、建筑机器人、特种机器人和智能装备开展研发、应用或产品建设。",
        "evidence_examples": [
            "负责机器人产品的算法演进需求规划和技术路线设计",
            "负责建筑机器人或特种机器人产品研发与落地",
        ],
        "confidence": 0.9,
    },
    {
        "scenario_id": "SCENE_017",
        "standard_name": "企业数字化与管理系统",
        "aliases": ["企业数字化", "ERP系统", "ERP智能化", "财务数字化", "人力资源数字化", "企业管理系统"],
        "definition": "面向企业经营管理、ERP、财务和人力资源等业务开展数字化系统建设。",
        "evidence_examples": [
            "负责ERP智能化模块和企业管理系统建设",
            "负责财务或人力资源业务的数字化应用建设",
        ],
        "confidence": 0.9,
    },
]


def load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def dump(path: Path, value: dict[str, Any]) -> None:
    path.write_text(
        json.dumps(value, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def unique(values: list[str]) -> list[str]:
    return sorted(
        {str(value).strip() for value in values if str(value).strip()},
        key=lambda value: (value.casefold(), value),
    )


def curate_responsibilities(data: dict[str, Any]) -> dict[str, Any]:
    prior_audit = data.get("review_audit", {})
    historical_mapping_count = len(data.pop("mappings", [])) or int(
        prior_audit.get("historical_mappings_removed_from_runtime", 0)
    )
    for item in data.get("responsibility_taxonomy", []):
        name = str(item.get("standard_name") or "")
        removed = RISKY_RESPONSIBILITY_ALIASES.get(name, set())
        aliases = unique(
            [
                name,
                *item.get("aliases", []),
                *RESPONSIBILITY_ALIAS_ADDITIONS.get(name, set()),
            ]
        )
        item["aliases"] = [alias for alias in aliases if alias not in removed]

        # Only retain examples that directly contain a reviewed runtime alias.
        # Loosely related examples belong in review evidence, not the matcher file.
        examples = []
        for example in item.get("included_examples", []):
            text = str(example).strip()
            if (
                12 <= len(text) <= 500
                and any(alias.casefold() in text.casefold() for alias in item["aliases"])
            ):
                examples.append(text)
        item["included_examples"] = unique(examples)[:5]
        item["excluded_examples"] = unique(
            [str(value).strip() for value in item.get("excluded_examples", [])]
        )[:5]

    data["dictionary_version"] = "v5MS"
    data["extraction_alias_policy"] = (
        "reviewed responsibility phrases only; generic cross-domain aliases removed; "
        "runtime matching must require action context"
    )
    data["review_audit"] = {
        "parent_version": "v4_pro_candidate",
        "historical_mappings_removed_from_runtime": historical_mapping_count,
        "evidence_policy": "included examples must contain a reviewed alias",
    }
    return data


def curate_scenarios(data: dict[str, Any]) -> dict[str, Any]:
    prior_audit = data.get("review_audit", {})
    raw_mapping_count = len(data.pop("raw_scenario_mappings", [])) or int(
        prior_audit.get("historical_raw_mappings_removed_from_runtime", 0)
    )
    pending_count = len(data.pop("pending_review", [])) or int(
        prior_audit.get("pending_candidates_removed_from_runtime", 0)
    )
    dictionary = data.get("scenario_dictionary", [])
    by_name = {str(item.get("standard_name") or ""): item for item in dictionary}

    for name, aliases in SCENARIO_ALIASES.items():
        if name in by_name:
            by_name[name]["aliases"] = unique([name, *aliases])
    for name, examples in SCENARIO_EVIDENCE.items():
        if name in by_name:
            by_name[name]["evidence_examples"] = unique(examples)

    for addition in SCENARIO_ADDITIONS:
        current = by_name.get(addition["standard_name"])
        if current is None:
            dictionary.append(addition)
            by_name[addition["standard_name"]] = addition
        else:
            current.update(addition)

    data["dictionary_version"] = "v5MS"
    data["extraction_alias_policy"] = (
        "reviewed scenario-specific phrases only; generic company-description and "
        "workplace evidence excluded"
    )
    data["review_audit"] = {
        "parent_version": "v4_pro_candidate",
        "historical_raw_mappings_removed_from_runtime": raw_mapping_count,
        "pending_candidates_removed_from_runtime": pending_count,
        "added_scenarios": [item["standard_name"] for item in SCENARIO_ADDITIONS],
    }
    return data


def main() -> None:
    dump(RESPONSIBILITY_PATH, curate_responsibilities(load(RESPONSIBILITY_PATH)))
    dump(SCENARIO_PATH, curate_scenarios(load(SCENARIO_PATH)))
    print(
        json.dumps(
            {
                "responsibilities": len(load(RESPONSIBILITY_PATH)["responsibility_taxonomy"]),
                "scenarios": len(load(SCENARIO_PATH)["scenario_dictionary"]),
            },
            ensure_ascii=False,
        )
    )


if __name__ == "__main__":
    main()
