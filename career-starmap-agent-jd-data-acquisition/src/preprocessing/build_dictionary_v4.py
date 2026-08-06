#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""从第三轮冻结字典生成不覆盖旧成果的第四版改进字典。"""

from __future__ import annotations

import argparse
import hashlib
import json
from copy import deepcopy
from pathlib import Path
from typing import Any, Dict, Iterable, List

try:
    from ..common.dictionary_paths import dictionary_dir
except ImportError:
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from common.dictionary_paths import dictionary_dir


SCRIPT_DIR = Path(__file__).resolve().parent
ROOT = SCRIPT_DIR.parents[1]
DEFAULT_BASE = dictionary_dir("production")
DEFAULT_OUTPUT = ROOT / "outputs" / "dictionary_improvement_v4" / "reviewed_dictionaries"


SKILL_ADDITIONS = {
    "Machine Learning": ("AI算法", "ai", ["machine learning", "机器学习", "机器学习算法"]),
    "Deep Learning": ("AI算法", "ai", ["deep learning", "深度学习", "深度神经网络"]),
    "Reinforcement Learning": ("AI算法", "ai", ["reinforcement learning", "强化学习"]),
    "Computer Vision": ("AI算法", "ai", ["computer vision", "计算机视觉", "机器视觉"]),
    "Knowledge Graph": ("AI算法", "ai", ["knowledge graph", "知识图谱"]),
    "Prompt Engineering": ("AI算法", "ai", ["prompt engineering", "提示工程", "提示词工程", "Prompt工程"]),
    "Feature Engineering": ("AI算法", "ai", ["feature engineering", "特征工程"]),
    "Model Fine-tuning": ("AI算法", "ai", ["model fine-tuning", "fine-tuning", "模型微调", "指令微调"]),
    "Inference Optimization": ("AI算法", "ai", ["inference optimization", "推理优化", "推理加速"]),
    "Tool Calling": ("AI算法", "ai", ["tool calling", "function calling", "工具调用", "函数调用"]),
    "Workflow Orchestration": ("AI算法", "ai", ["workflow orchestration", "工作流编排", "流程编排"]),
    "Data Governance": ("大数据", "bigdata", ["data governance", "数据治理"]),
    "Data Modeling": ("大数据", "bigdata", ["data modeling", "数据建模", "数仓建模"]),
    "Data Annotation": ("AI算法", "ai", ["data annotation", "数据标注", "样本标注"]),
    "Recommendation System": ("AI算法", "ai", ["recommendation system", "推荐系统", "推荐算法"]),
    "Search Algorithm": ("AI算法", "ai", ["search algorithm", "搜索算法"]),
    "Speech Recognition": ("AI算法", "ai", ["speech recognition", "语音识别", "ASR"]),
    "Time Series Forecasting": ("AI算法", "ai", ["time series forecasting", "时间序列预测", "时序预测"]),
    "Operations Research": ("AI算法", "ai", ["operations research", "运筹优化", "运筹学"]),
    "Keras": ("开发框架", "framework", ["keras"]),
    "Caffe": ("开发框架", "framework", ["caffe"]),
    "Apache Hudi": ("大数据", "bigdata", ["Hudi", "Apache Hudi"]),
    "3DGS": ("AI算法", "ai", ["3DGS", "3D Gaussian Splatting"]),
    "BMC": ("运维工具", "devops", ["BMC"]),
    "BIOS": ("运维工具", "devops", ["BIOS"]),
    "CPLD": ("运维工具", "devops", ["CPLD"]),
    "UEFI": ("运维工具", "devops", ["UEFI"]),
    "CVAT": ("测试工具", "tools", ["CVAT"]),
    "Label Studio": ("测试工具", "tools", ["Label Studio", "LabelStudio"]),
    "LabelMe": ("测试工具", "tools", ["LabelMe"]),
    "MANO": ("AI算法", "ai", ["MANO"]),
    "SMPL": ("AI算法", "ai", ["SMPL"]),
}

# 这些条目是“方法/能力概念”，不是具体软件工具。它们仍参与能力簇构建，但不与当前
# 只标注工具/技术名的 150 条金标准混为一项指标。
CAPABILITY_CONCEPTS = {
    "Machine Learning", "Deep Learning", "Reinforcement Learning", "Computer Vision",
    "Knowledge Graph", "Prompt Engineering", "Feature Engineering", "Model Fine-tuning",
    "Inference Optimization", "Tool Calling", "Workflow Orchestration", "Data Governance",
    "Data Modeling", "Data Annotation", "Recommendation System", "Search Algorithm",
    "Speech Recognition", "Time Series Forecasting", "Operations Research",
}

POSITION_ADDITIONS = {
    "销售专员": ["销售专员", "销售助理"],
    "销售顾问": ["销售顾问"],
    "系统集成工程师": ["系统集成工程师", "集成工程师"],
    "人工智能讲师": ["人工智能讲师", "AI讲师"],
    "少儿编程教师": ["少儿编程老师", "少儿编程教师", "编程教师"],
    "运营专员": ["运营专员", "运营助理"],
    "弱电工程师": ["弱电工程师"],
    "无人机教员": ["无人机教员", "无人机教师"],
    "市场总监": ["市场总监"],
    "电话销售": ["电话销售"],
    "云计算讲师": ["云计算讲师"],
    "结构工程师": ["结构工程师", "机械结构工程师"],
    "研发经理": ["研发经理", "技术研发经理"],
    "产品助理": ["产品助理", "产品专员"],
    "智能家居设计师": ["智能家居设计师"],
    "短视频编导": ["短视频编导"],
    "智能家居工程师": ["智能家居工程师"],
    "数据采集工程师": ["数据采集工程师"],
    "直播运营": ["直播运营"],
    "售前经理": ["售前经理"],
    "科研助理": ["科研助理"],
    "商务专员": ["商务专员"],
    "需求分析师": ["需求分析师", "业务需求分析师"],
}

SCENARIO_ALIASES = {
    "智能客服": ["智能客服", "客服机器人", "智能化客服", "AI客服", "智能语音客服"],
    "知识库问答": ["知识库问答", "RAG问答", "检索增强生成", "企业知识库", "智能问答"],
    "智能制造": ["智能制造", "智能工厂", "工业互联网", "数字化工厂", "工业视觉", "预测性维护"],
    "智慧城市/政务": ["智慧城市", "数字政府", "智慧政务", "智慧园区", "智慧社区", "一网统管"],
    "智慧交通/车联网": ["智慧交通", "车联网", "智能网联汽车", "自动驾驶", "车路协同", "智能座舱"],
    "金融科技": ["金融科技", "智能风控", "信贷风控", "量化交易", "智能投顾", "金融大数据", "保险科技"],
    "电商与营销广告": ["电商平台", "广告投放", "推荐广告", "精准营销", "营销自动化", "新零售"],
    "教育培训": ["智慧教育", "教育科技", "在线教育", "智能教学", "教学平台", "课程培训"],
    "医疗健康": ["医疗人工智能", "智慧医疗", "医疗大数据", "临床决策", "医学影像", "健康管理平台"],
    "智能家居/IoT": ["智能家居", "物联网平台", "IoT平台", "家庭自动化", "智能照明", "智能门锁"],
    "办公自动化": ["办公自动化", "流程自动化", "OA系统", "文档智能", "RPA办公"],
    "数据分析决策": ["决策分析", "经营分析", "商业智能", "BI报表", "数据看板", "指标分析"],
    "工业自动化": ["工业自动化", "PLC控制", "自动化产线", "运动控制", "工业控制", "机器人控制"],
}

GENERIC_POSITION_STANDARDS = {"高级工程师", "资深工程师", "专家", "总监", "经理", "主管", "专员", "顾问"}


def load(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def dump(path: Path, value: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")


def unique(values: Iterable[str]) -> List[str]:
    return sorted({str(value).strip() for value in values if str(value).strip()}, key=lambda value: (value.lower(), value))


def merge_skill(data: Dict[str, Any], source: str, target: str) -> None:
    skills = data.setdefault("skills", {})
    synonyms = data.setdefault("skill_synonyms", {})
    if source not in skills:
        return
    skills.setdefault(target, skills[source])
    aliases = [source, target] + list(synonyms.get(source, [])) + list(synonyms.get(target, []))
    synonyms[target] = unique(aliases)
    skills.pop(source, None)
    synonyms.pop(source, None)


def improve_skills(data: Dict[str, Any]) -> Dict[str, Any]:
    result = deepcopy(data)
    merge_skill(result, "Golang", "Go")
    merge_skill(result, "K8s", "Kubernetes")
    merge_skill(result, "MATLAB", "Matlab")
    for obsolete in ("IO", "Algorithms"):
        result.get("skills", {}).pop(obsolete, None)
        result.get("skill_synonyms", {}).pop(obsolete, None)

    synonyms = result.setdefault("skill_synonyms", {})
    synonyms["TensorFlow"] = ["tensorflow", "tf"]
    synonyms["PyTorch"] = ["pytorch", "torch"]
    synonyms["SQL Server"] = ["SQL Server", "SQLServer", "MS SQL Server", "MS-SQL"]
    synonyms["Node.js"] = ["Node.js", "nodejs"]
    synonyms["Elasticsearch"] = ["Elasticsearch", "ELK"]
    synonyms["Optimization"] = ["convex optimization", "numerical optimization", "优化算法", "数值优化", "凸优化"]
    synonyms["Agent"] = ["Agent", "AI Agent", "LLM Agent", "智能体"]
    synonyms["AIGC"] = unique(list(synonyms.get("AIGC", [])) + ["生成式人工智能", "生成式AI"])
    synonyms["ZooKeeper"] = unique(list(synonyms.get("ZooKeeper", [])) + ["ZK"])

    # SOC（安全运营中心）与 SoC（片上系统）不能经过 lower() 合并；抽取器按原始大小写消歧。
    if "SOC" in result.get("skills", {}):
        result["skills"]["SOC"] = {"category": "信息安全", "layer": "security"}
        synonyms["SOC"] = ["SOC"]
    if "SoC" in result.get("skills", {}):
        result["skills"]["SoC"] = {"category": "硬件开发", "layer": "hardware"}
        synonyms["SoC"] = ["SoC"]

    for name, (category, layer, aliases) in SKILL_ADDITIONS.items():
        result.setdefault("skills", {}).setdefault(name, {"category": category, "layer": layer})
        result["skills"][name]["skill_type"] = (
            "capability_concept" if name in CAPABILITY_CONCEPTS else "technology"
        )
        result["skills"][name]["include_in_core_evaluation"] = name not in CAPABILITY_CONCEPTS
        synonyms[name] = unique(list(synonyms.get(name, [])) + aliases + [name])
    result["dictionary_version"] = "v4_candidate"
    result["change_policy"] = "merge_duplicates + remove_ambiguous_aliases + bilingual_contextual_concepts"
    result["skill_implications"] = {
        "MySQL": ["SQL"],
        "PostgreSQL": ["SQL"],
        "Oracle": ["SQL"],
        "SQL Server": ["SQL"],
        "SQLite": ["SQL"],
    }
    return result


def family_for_position(name: str) -> str:
    if any(word in name for word in ("产品", "运营")):
        return "产品"
    if any(word in name for word in ("销售", "售前", "市场", "客户", "商务")):
        return "销售"
    if any(word in name for word in ("设计师", "平面设计", "工业设计")):
        return "设计"
    if any(word in name for word in ("测试", "质量")):
        return "测试"
    if "运维" in name:
        return "运维"
    if "架构" in name:
        return "架构"
    if any(word in name for word in ("数据分析", "大数据", "数据仓库", "数据治理", "数据科学", "BI工程")):
        return "数据"
    if any(word in name for word in ("算法", "深度学习", "自然语言", "图像", "量化", "知识图谱")):
        return "算法"
    if any(word in name for word in ("经理", "总监", "主管")):
        return "管理"
    return "研发"


def improve_positions(data: Dict[str, Any]) -> Dict[str, Any]:
    result = deepcopy(data)
    standards = result.setdefault("position_standard", {})
    for name in GENERIC_POSITION_STANDARDS:
        standards.pop(name, None)
    for name, aliases in POSITION_ADDITIONS.items():
        standards[name] = unique(list(standards.get(name, [])) + aliases + [name])

    alias_updates = {
        "Java开发工程师": ["Java"],
        "安卓开发工程师": ["Android开发工程师", "Android工程师"],
        "算法工程师": ["算法专家", "算法研究员", "大模型算法"],
        "图像算法工程师": ["图像算法", "图像处理工程师"],
        "AI开发工程师": ["人工智能开发工程师"],
        "系统架构师": ["系统架构工程师"],
        "硬件工程师": ["硬件开发工程师"],
        "人工智能训练师": ["AI训练师"],
        "自然语言处理工程师": ["自然语言处理"],
    }
    for name, aliases in alias_updates.items():
        if name in standards:
            standards[name] = unique(list(standards[name]) + aliases + [name])
    # 旧标准岗位继续使用已经验证过的 title + position_type_map 规则；只给新增标准岗位
    # 提供确定映射，避免一个过宽的标准名覆盖原始岗位标题中的细粒度线索。
    explicit_families = {
        "销售专员": "销售", "销售顾问": "销售", "市场总监": "销售", "电话销售": "销售",
        "售前经理": "销售", "商务专员": "销售", "运营专员": "产品", "直播运营": "产品",
        "研发经理": "管理", "产品助理": "产品", "需求分析师": "产品",
        "智能家居设计师": "设计", "短视频编导": "设计",
        "人工智能讲师": "其他", "少儿编程教师": "其他", "无人机教员": "其他",
        "云计算讲师": "其他", "科研助理": "其他",
    }
    result["position_family_by_standard"] = {
        name: explicit_families.get(name, family_for_position(name))
        for name in POSITION_ADDITIONS if name in standards
    }
    result["dictionary_version"] = "v4_candidate"
    result["removed_generic_standards"] = sorted(GENERIC_POSITION_STANDARDS)
    return result


def improve_responsibilities(data: Dict[str, Any]) -> Dict[str, Any]:
    result = deepcopy(data)
    additions = {
        "RAG系统构建": ["RAG开发", "RAG应用开发", "检索增强生成系统", "向量检索问答"],
        "智能体应用开发": ["Agent应用开发", "Agent工作流", "工具调用开发", "多智能体编排", "Dify工作流", "LangGraph工作流"],
        "大模型训练微调与评测": ["指令微调", "SFT训练", "LoRA微调", "大模型评测"],
        "模型部署与推理优化": ["推理加速", "模型推理服务", "推理服务部署"],
        "数据治理与数据处理": ["数据质量治理", "元数据管理", "主数据管理"],
    }
    for item in result.get("responsibility_taxonomy", []):
        name = str(item.get("standard_name") or "")
        aliases = [value for value in item.get("aliases", []) if 2 <= len(str(value).strip()) <= 30]
        if name == "其他通用支持与协作":
            aliases = [name]
        item["aliases"] = unique(aliases + additions.get(name, []) + [name])
    result["dictionary_version"] = "v4_candidate"
    result["extraction_alias_policy"] = "2-30 characters; long evidence kept outside aliases"
    return result


def improve_scenarios(data: Dict[str, Any]) -> Dict[str, Any]:
    result = deepcopy(data)
    for item in result.get("scenario_dictionary", []):
        name = str(item.get("standard_name") or "")
        item["aliases"] = list(SCENARIO_ALIASES.get(name, [name]))
        item["evidence_examples"] = [
            value for value in item.get("evidence_examples", []) if len(str(value).strip()) <= 80
        ][:10]
    result["dictionary_version"] = "v4_candidate"
    result["extraction_alias_policy"] = "curated scenario-specific phrases; generic industry words removed"
    return result


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def build(base_dir: Path, output_dir: Path) -> Dict[str, Any]:
    outputs = {
        "skill": ("skill_dict.reviewed.json", improve_skills),
        "position": ("position_dict.reviewed.json", improve_positions),
        "responsibility": ("responsibility_dict.reviewed.json", improve_responsibilities),
        "scenario": ("scenario_dict.reviewed.json", improve_scenarios),
    }
    report: Dict[str, Any] = {"version": "v4_candidate", "llm_called": False, "files": {}}
    for dictionary_type, (filename, transformer) in outputs.items():
        source = base_dir / filename
        target = output_dir / filename
        before = load(source)
        after = transformer(before)
        dump(target, after)
        if dictionary_type == "skill":
            before_count, after_count = len(before.get("skills", {})), len(after.get("skills", {}))
        elif dictionary_type == "position":
            before_count, after_count = len(before.get("position_standard", {})), len(after.get("position_standard", {}))
        elif dictionary_type == "responsibility":
            before_count = len(before.get("responsibility_taxonomy", [])); after_count = len(after.get("responsibility_taxonomy", []))
        else:
            before_count = len(before.get("scenario_dictionary", [])); after_count = len(after.get("scenario_dictionary", []))
        report["files"][dictionary_type] = {
            "source": str(source.resolve()), "target": str(target.resolve()),
            "before_count": before_count, "after_count": after_count,
            "sha256": sha256(target),
        }
    dump(output_dir.parent / "build_report.json", report)
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="生成第四版候选字典，不覆盖第三轮冻结字典")
    parser.add_argument("--base-dir", default=str(DEFAULT_BASE))
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT))
    args = parser.parse_args()
    print(json.dumps(build(Path(args.base_dir), Path(args.output_dir)), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
