import json
import os
from typing import Dict, List, Optional, Any

# ==================== 默认词典数据（保持不变）====================
DEFAULT_SKILL_DICT = {
    "skills": {
        "Java": {"category": "编程语言", "layer": "language"},
        "Python": {"category": "编程语言", "layer": "language"},
        "C++": {"category": "编程语言", "layer": "language"},
        "Go": {"category": "编程语言", "layer": "language"},
        "SQL": {"category": "编程语言", "layer": "language"},
        "Spring Boot": {"category": "开发框架", "layer": "framework"},
        "Spring Cloud": {"category": "开发框架", "layer": "framework"},
        "Dubbo": {"category": "开发框架", "layer": "framework"},
        "MySQL": {"category": "数据库", "layer": "database"},
        "Redis": {"category": "数据库", "layer": "database"},
        "Spark": {"category": "大数据", "layer": "bigdata"},
        "Flink": {"category": "大数据", "layer": "bigdata"},
        "Kafka": {"category": "大数据", "layer": "bigdata"},
        "TensorFlow": {"category": "AI算法", "layer": "ai"},
        "PyTorch": {"category": "AI算法", "layer": "ai"},
        "LangChain": {"category": "AI算法", "layer": "ai"},
        "LLM": {"category": "AI算法", "layer": "ai"},
        "RAG": {"category": "AI算法", "layer": "ai"},
        "NLP": {"category": "AI算法", "layer": "ai"},
        "Docker": {"category": "云原生", "layer": "cloud"},
        "Kubernetes": {"category": "云原生", "layer": "cloud"},
        "Git": {"category": "运维工具", "layer": "tools"},
        "Linux": {"category": "运维工具", "layer": "devops"},
        "沟通能力": {"category": "通用软技能", "layer": "soft"},
        "团队协作": {"category": "通用软技能", "layer": "soft"},
        "逻辑思维": {"category": "通用软技能", "layer": "soft"},
        "问题解决": {"category": "通用软技能", "layer": "soft"},
        "项目管理": {"category": "通用软技能", "layer": "soft"},
        "学习能力": {"category": "通用软技能", "layer": "soft"}
    },
    "skill_synonyms": {
        "Java": ["java", "jdk"],
        "Python": ["python", "py", "python3"],
        "Go": ["go", "golang", "go语言"],
        "SQL": ["sql", "结构化查询语言"],
        "MySQL": ["mysql", "my sql"],
        "Redis": ["redis", "缓存"],
        "Spark": ["spark"],
        "Flink": ["flink"],
        "Kafka": ["kafka"],
        "TensorFlow": ["tensorflow", "tf"],
        "PyTorch": ["pytorch", "torch"],
        "LangChain": ["langchain"],
        "LLM": ["llm", "大模型"],
        "NLP": ["nlp", "自然语言处理"],
        "RAG": ["rag"],
        "Docker": ["docker"],
        "Kubernetes": ["kubernetes", "k8s"],
        "Git": ["git"],
        "Linux": ["linux"]
    },
    "skill_categories": ["编程语言", "开发框架", "数据库", "大数据", "云原生", "AI算法", "通用软技能", "运维工具", "测试工具"],
    "skill_layers": ["language", "framework", "database", "bigdata", "cloud", "ai", "soft", "devops", "tools"],
    "generic_business_skills": ["沟通能力", "团队协作", "逻辑思维", "问题解决", "学习能力", "项目管理"]
}

DEFAULT_POSITION_DICT = {
    "position_standard": {
        "算法工程师": ["算法工程师", "AI算法工程师", "深度学习算法工程师", "大模型算法工程师", "NLP算法工程师"],
        "产品经理": ["产品经理", "AI产品经理", "高级产品经理", "产品总监"],
        "数据分析师": ["数据分析师", "大数据分析师", "BI分析师"],
        "Java开发工程师": ["java开发工程师", "Java工程师"],
        "后端开发工程师": ["后端开发工程师", "后端工程师"],
        "前端开发工程师": ["前端开发工程师", "前端工程师"],
        "全栈开发工程师": ["全栈工程师", "全栈开发工程师"],
        "系统架构师": ["系统架构师", "架构师", "技术架构师"],
        "测试工程师": ["测试工程师", "软件测试工程师", "自动化测试工程师"],
        "运维工程师": ["运维工程师", "DevOps工程师"],
        "项目经理": ["项目经理", "技术项目经理"],
        "研发工程师": ["研发工程师"],
        "数据开发工程师": ["数据开发工程师", "大数据开发工程师"],
        "AI应用开发工程师": ["AI应用开发工程师", "AI应用工程师"],
        "大模型应用开发工程师": ["大模型应用开发工程师", "LLM工程师", "Agent开发工程师"],
        "视觉工程师": ["视觉工程师", "计算机视觉工程师", "机器视觉工程师"],
        "解决方案工程师": ["解决方案工程师", "售前方案工程师"],
        "销售工程师": ["销售工程师", "高级销售工程师"]
    },
    "position_type_map": {
        "算法": ["算法", "AI", "机器学习", "深度学习", "NLP", "视觉", "大模型"],
        "研发": ["开发", "工程师", "程序员", "软件", "研发"],
        "产品": ["产品", "运营"],
        "测试": ["测试", "QA", "质量保证"],
        "运维": ["运维", "DevOps"],
        "架构": ["架构", "architect"],
        "数据": ["数据", "大数据", "BI", "数据分析"],
        "销售": ["销售", "售前", "市场"],
        "设计": ["设计", "UI", "UX"],
        "管理": ["经理", "总监", "主管", "CTO", "负责人"],
        "其他": []
    },
    "position_level_prefixes": ["资深", "高级", "中级", "初级", "助理", "Senior", "Junior", "Principal", "Staff"],
    "position_types": ["研发", "算法", "产品", "测试", "运维", "架构", "数据", "销售", "设计", "管理", "其他"]
}

# 默认场景词典（格式匹配 reviewed 文件）
DEFAULT_SCENARIO_DICT = {
    "scenario_dictionary": [
        {
            "scenario_id": "SCENE_001",
            "standard_name": "智能客服",
            "aliases": ["智能客服", "客服机器人", "AI客服", "智能语音客服"],
            "definition": "与智能客服相关的AI/数据/软件应用场景",
            "confidence": 0.8
        },
        {
            "scenario_id": "SCENE_002",
            "standard_name": "金融科技",
            "aliases": ["金融科技", "FinTech", "金融AI", "智能金融"],
            "definition": "金融行业的AI应用场景",
            "confidence": 0.8
        }
    ],
    "dictionary_version": "1.0",
    "extraction_alias_policy": "strict"
}

# 默认职责词典（格式匹配 reviewed 文件）
DEFAULT_RESPONSIBILITY_DICT = {
    "responsibility_taxonomy": [
        {
            "responsibility_id": "RESP_001",
            "standard_name": "RAG系统构建",
            "definition": "围绕检索增强生成系统开展知识库接入、检索、重排、问答链路和效果优化等工作",
            "aliases": ["RAG应用开发", "RAG开发", "RAG系统开发", "RAG系统构建", "向量检索问答"]
        },
        {
            "responsibility_id": "RESP_002",
            "standard_name": "模型训练",
            "definition": "大模型训练、微调、优化等工作",
            "aliases": ["模型训练", "模型微调", "模型调优", "深度学习训练"]
        }
    ],
    "dictionary_version": "1.0",
    "extraction_alias_policy": "strict"
}

SCHEMA = {
    "proficiency_level": {
        "type": "categorical",
        "values": ["expert", "proficient", "skilled", "familiar", "aware"],
        "description": "技能掌握程度",
        "mapping": {
            "精通": "expert", "熟练掌握": "expert", "深入理解": "expert", "源码级": "expert",
            "熟练": "proficient", "掌握": "skilled", "良好掌握": "skilled", "熟练使用": "proficient",
            "熟悉": "familiar", "了解": "aware", "有经验": "familiar", "接触过": "aware"
        }
    },
    "layer": {
        "type": "categorical",
        "values": ["language", "framework", "database", "bigdata", "cloud", "ai", "soft", "devops", "tools"],
        "description": "技术分层"
    },
    "skill_category": {
        "type": "categorical",
        "values": ["编程语言", "开发框架", "数据库", "大数据", "云原生", "AI算法", "通用软技能", "运维工具", "测试工具"],
        "description": "技能分类"
    },
    "position_type": {
        "type": "categorical",
        "values": ["研发", "算法", "产品", "测试", "运维", "架构", "数据", "销售", "设计", "管理", "其他"],
        "description": "岗位类型"
    }
}


class DictLoader:
    """四份词典加载器：岗位 + 技能 + 行业场景 + 岗位职责"""
    
    def __init__(self, dict_dir: str = None):
        if dict_dir is None:
            project_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
            dict_dir = os.path.join(project_root, "词典")
        
        self.dict_dir = dict_dir
        os.makedirs(dict_dir, exist_ok=True)
        
        # 四份词典文件路径（使用 .reviewed.json）
        self.skill_dict_path = os.path.join(dict_dir, "skill_dict.reviewed.json")
        self.position_dict_path = os.path.join(dict_dir, "position_dict.reviewed.json")
        self.scenario_dict_path = os.path.join(dict_dir, "scenario_dict.reviewed.json")
        self.responsibility_dict_path = os.path.join(dict_dir, "responsibility_dict.reviewed.json")
        
        # 加载所有词典
        self._load_all_dictionaries()
    
    def _load_all_dictionaries(self):
        """加载四份词典"""
        # 1. 技能词典
        skill_data = self._load_json_with_default(self.skill_dict_path, DEFAULT_SKILL_DICT)
        self.SKILL_MAP = skill_data.get("skills", {})
        self.SKILL_SYNONYMS = skill_data.get("skill_synonyms", {})
        self.SKILL_CATEGORIES = skill_data.get("skill_categories", [])
        self.SKILL_LAYERS = skill_data.get("skill_layers", [])
        self.GENERIC_BUSINESS_SKILLS = skill_data.get("generic_business_skills", [])
        
        # 2. 岗位词典
        position_data = self._load_json_with_default(self.position_dict_path, DEFAULT_POSITION_DICT)
        self.POSITION_STANDARD = position_data.get("position_standard", {})
        self.POSITION_TYPE_MAP = position_data.get("position_type_map", {})
        self.POSITION_LEVEL_PREFIXES = position_data.get("position_level_prefixes", [])
        self.POSITION_TYPES = position_data.get("position_types", [])
        
        # 3. 行业场景词典 - 🔧 适配 reviewed 格式（数组结构）
        scenario_data = self._load_json_with_default(self.scenario_dict_path, DEFAULT_SCENARIO_DICT)
        self.SCENARIO_MAP = self._parse_scenario_data(scenario_data)
        self.SCENARIO_CATEGORIES = scenario_data.get("scenario_categories", [])
        
        # 4. 岗位职责词典 - 🔧 适配 reviewed 格式（数组结构）
        responsibility_data = self._load_json_with_default(self.responsibility_dict_path, DEFAULT_RESPONSIBILITY_DICT)
        self.RESPONSIBILITY_MAP = self._parse_responsibility_data(responsibility_data)
        self.RESPONSIBILITY_CATEGORIES = responsibility_data.get("responsibility_categories", [])
        
        # 构建反向索引
        self._build_reverse_index()
        
        print(f"📚 四份词典加载完成:")
        print(f"   - 技能词典: {len(self.SKILL_MAP)} 个技能")
        print(f"   - 岗位词典: {len(self.POSITION_STANDARD)} 个标准岗位")
        print(f"   - 行业场景词典: {len(self.SCENARIO_MAP)} 个场景")
        print(f"   - 岗位职责词典: {len(self.RESPONSIBILITY_MAP)} 个职责")
    
    def _parse_scenario_data(self, data: dict) -> dict:
        """
        解析场景词典数据，支持多种格式：
        格式1: {"scenarios": {"金融科技": {"synonyms": [...], "desc": "..."}}}
        格式2: {"scenario_dictionary": [{"standard_name": "智能客服", "aliases": [...]}]}
        格式3: {"金融科技": {"synonyms": [...], "desc": "..."}}
        """
        result = {}
        
        # 尝试格式2: scenario_dictionary 数组
        if "scenario_dictionary" in data and isinstance(data["scenario_dictionary"], list):
            for item in data["scenario_dictionary"]:
                if isinstance(item, dict):
                    name = item.get("standard_name") or item.get("scenario_name") or item.get("name")
                    if name:
                        result[name] = {
                            "synonyms": item.get("aliases", item.get("synonyms", [])),
                            "desc": item.get("definition", item.get("desc", item.get("description", ""))),
                            "confidence": item.get("confidence", 0.8)
                        }
            return result
        
        # 尝试格式1: scenarios 字典
        if "scenarios" in data and isinstance(data["scenarios"], dict):
            return data["scenarios"]
        
        # 尝试格式3: 顶层直接是场景字典
        if "synonyms" in data.values() or "desc" in data.values():
            return data
        
        return result
    
    def _parse_responsibility_data(self, data: dict) -> dict:
        """
        解析职责词典数据，支持多种格式：
        格式1: {"responsibilities": {"RAG系统构建": {"synonyms": [...], "category": "..."}}}
        格式2: {"responsibility_taxonomy": [{"standard_name": "RAG系统构建", "aliases": [...]}]}
        格式3: {"RAG系统构建": {"synonyms": [...], "category": "..."}}
        """
        result = {}
        
        # 尝试格式2: responsibility_taxonomy 数组
        if "responsibility_taxonomy" in data and isinstance(data["responsibility_taxonomy"], list):
            for item in data["responsibility_taxonomy"]:
                if isinstance(item, dict):
                    name = item.get("standard_name") or item.get("responsibility_name") or item.get("name")
                    if name:
                        result[name] = {
                            "synonyms": item.get("aliases", item.get("synonyms", [])),
                            "category": item.get("category", item.get("responsibility_category", "其他")),
                            "definition": item.get("definition", item.get("desc", ""))
                        }
            return result
        
        # 尝试格式1: responsibilities 字典
        if "responsibilities" in data and isinstance(data["responsibilities"], dict):
            return data["responsibilities"]
        
        # 尝试格式3: 顶层直接是职责字典
        return data
    
    def _build_reverse_index(self):
        """构建同义词反向索引"""
        self._skill_synonym_to_standard = {}
        for standard, synonyms in self.SKILL_SYNONYMS.items():
            for syn in synonyms:
                self._skill_synonym_to_standard[syn.lower()] = standard
            self._skill_synonym_to_standard[standard.lower()] = standard
        
        self._position_synonym_to_standard = {}
        for standard, synonyms in self.POSITION_STANDARD.items():
            for syn in synonyms:
                self._position_synonym_to_standard[syn.lower()] = standard
            self._position_synonym_to_standard[standard.lower()] = standard
        
        self._scenario_synonym_to_standard = {}
        for standard, info in self.SCENARIO_MAP.items():
            synonyms = info.get("synonyms", [])
            for syn in synonyms:
                self._scenario_synonym_to_standard[syn.lower()] = standard
            self._scenario_synonym_to_standard[standard.lower()] = standard
        
        self._responsibility_synonym_to_standard = {}
        for standard, info in self.RESPONSIBILITY_MAP.items():
            synonyms = info.get("synonyms", [])
            for syn in synonyms:
                self._responsibility_synonym_to_standard[syn.lower()] = standard
            self._responsibility_synonym_to_standard[standard.lower()] = standard
    
    def _load_json_with_default(self, file_path: str, default_data: dict) -> dict:
        """加载JSON文件，不存在则用默认值创建"""
        if os.path.exists(file_path):
            try:
                with open(file_path, 'r', encoding='utf-8') as f:
                    return json.load(f)
            except json.JSONDecodeError:
                print(f"⚠️ 词典文件解析失败，使用默认配置: {file_path}")
                with open(file_path, 'w', encoding='utf-8') as f:
                    json.dump(default_data, f, ensure_ascii=False, indent=4)
                return default_data
        else:
            with open(file_path, 'w', encoding='utf-8') as f:
                json.dump(default_data, f, ensure_ascii=False, indent=4)
            print(f"📦 自动生成词典文件: {file_path}")
            return default_data
    
    # ==================== 技能相关方法 ====================
    def get_skill_info(self, skill_name: str) -> dict:
        return self.SKILL_MAP.get(skill_name, {"category": "其他", "layer": "tools"})
    
    def get_skill_synonyms(self, skill_name: str) -> list:
        return self.SKILL_SYNONYMS.get(skill_name, [skill_name])
    
    def match_skill(self, text: str) -> Optional[str]:
        text_lower = text.lower().strip()
        return self._skill_synonym_to_standard.get(text_lower)
    
    def is_valid_skill(self, skill_name: str) -> bool:
        return skill_name in self.SKILL_MAP
    
    # ==================== 岗位相关方法 ====================
    def get_standard_position(self, position_name: str) -> str:
        matched = self.match_position(position_name)
        return matched if matched else "其他"
    
    def match_position(self, text: str) -> Optional[str]:
        text_lower = text.lower().strip()
        return self._position_synonym_to_standard.get(text_lower)
    
    def get_position_type(self, position_name: str) -> str:
        name_lower = position_name.lower()
        for ptype, keywords in self.POSITION_TYPE_MAP.items():
            for keyword in keywords:
                if keyword.lower() in name_lower:
                    return ptype
        return "其他"
    
    # ==================== 行业场景相关方法 ====================
    def match_scenario(self, text: str) -> Optional[str]:
        text_lower = text.lower().strip()
        return self._scenario_synonym_to_standard.get(text_lower)
    
    def get_scenario_info(self, scenario_name: str) -> dict:
        return self.SCENARIO_MAP.get(scenario_name, {"synonyms": [], "desc": ""})
    
    def is_valid_scenario(self, scenario_name: str) -> bool:
        return scenario_name in self.SCENARIO_MAP
    
    # ==================== 岗位职责相关方法 ====================
    def match_responsibility(self, text: str) -> Optional[str]:
        text_lower = text.lower().strip()
        return self._responsibility_synonym_to_standard.get(text_lower)
    
    def get_responsibility_info(self, resp_name: str) -> dict:
        return self.RESPONSIBILITY_MAP.get(resp_name, {"synonyms": [], "category": "其他"})
    
    def is_valid_responsibility(self, resp_name: str) -> bool:
        return resp_name in self.RESPONSIBILITY_MAP
    
    # ==================== 通用方法 ====================
    def get_all_skills(self) -> list:
        return list(self.SKILL_MAP.keys())
    
    def get_all_positions(self) -> list:
        return list(self.POSITION_STANDARD.keys())
    
    def get_all_scenarios(self) -> list:
        return list(self.SCENARIO_MAP.keys())
    
    def get_all_responsibilities(self) -> list:
        return list(self.RESPONSIBILITY_MAP.keys())


if __name__ == "__main__":
    loader = DictLoader()
    print(f"\n📊 统计:")
    print(f"  技能: {len(loader.get_all_skills())} 个")
    print(f"  岗位: {len(loader.get_all_positions())} 个")
    print(f"  场景: {len(loader.get_all_scenarios())} 个")
    print(f"  职责: {len(loader.get_all_responsibilities())} 个")
    
    print(f"\n🏢 场景样例: {loader.get_all_scenarios()[:10]}")
    print(f"📋 职责样例: {loader.get_all_responsibilities()[:10]}")