import pandas as pd
import numpy as np
import re
import os
import json
import hashlib
import warnings
import time
from collections import defaultdict
warnings.filterwarnings("ignore")

try:
    from spark_client import SparkLLMClient, is_sparkai_available
    SPARKAI_AVAILABLE = is_sparkai_available()
except ImportError:
    SPARKAI_AVAILABLE = False

INPUT_DIR = os.path.dirname(__file__)
OUTPUT_FILE = os.path.join(INPUT_DIR, "人工智能招聘大数据2020_2026_能力图谱.csv")
DICT_DIR = os.path.join(INPUT_DIR, "dictionaries")
TEST_SET_FILE = os.path.join(INPUT_DIR, "人工标注测试集_2026.csv")

SCHEMA = {
    "proficiency_level": {
        "type": "categorical",
        "values": ["expert", "proficient", "skilled", "familiar", "aware"],
        "description": "技能掌握程度",
        "mapping": {
            "精通": "expert", "熟练掌握": "expert", "深入理解": "expert", "源码级": "expert",
            "熟练": "proficient", "掌握": "skilled", "良好掌握": "skilled", "熟练使用": "proficient",
            "熟悉": "familiar", "了解": "aware", "有经验": "familiar", "接触过": "aware",
            "了解基本": "aware", "基础": "aware", "了解相关": "aware"
        }
    },
    "layer": {
        "type": "categorical",
        "values": ["language", "framework", "database", "bigdata", "cloud", "ai", "frontend", "devops", "tools"],
        "description": "技术分层"
    },
    "skill_category": {
        "type": "categorical",
        "values": ["编程语言", "开发框架", "数据库", "大数据", "云原生", "AI算法", "前端技术", "运维工具", "测试工具"],
        "description": "技能分类"
    },
    "position_type": {
        "type": "categorical",
        "values": ["研发", "算法", "产品", "测试", "运维", "架构", "数据", "销售", "设计", "管理", "其他"],
        "description": "岗位类型"
    },
    "data_quality": {
        "type": "flag_list",
        "values": ["complete", "missing_salary", "missing_exp", "short_jd", "duplicate", "noise", "expired", "noise_skill"],
        "description": "数据质量标记"
    },
    "data_source": {
        "type": "categorical",
        "values": ["平台1", "平台2", "平台3", "未知"],
        "description": "数据来源"
    }
}

DEFAULT_SKILL_DICT = {
    "skills": {
        "Java": {"category": "编程语言", "layer": "language"},
        "Python": {"category": "编程语言", "layer": "language"},
        "C++": {"category": "编程语言", "layer": "language"},
        "C#": {"category": "编程语言", "layer": "language"},
        "Go": {"category": "编程语言", "layer": "language"},
        "Golang": {"category": "编程语言", "layer": "language"},
        "Rust": {"category": "编程语言", "layer": "language"},
        "PHP": {"category": "编程语言", "layer": "language"},
        "JavaScript": {"category": "编程语言", "layer": "language"},
        "TypeScript": {"category": "编程语言", "layer": "language"},
        "Shell": {"category": "编程语言", "layer": "language"},
        "Bash": {"category": "编程语言", "layer": "language"},
        "SQL": {"category": "编程语言", "layer": "language"},
        "Scala": {"category": "编程语言", "layer": "language"},
        "Spring Boot": {"category": "开发框架", "layer": "framework"},
        "Spring Cloud": {"category": "开发框架", "layer": "framework"},
        "Spring MVC": {"category": "开发框架", "layer": "framework"},
        "MyBatis": {"category": "开发框架", "layer": "framework"},
        "Hibernate": {"category": "开发框架", "layer": "framework"},
        "Dubbo": {"category": "开发框架", "layer": "framework"},
        "Django": {"category": "开发框架", "layer": "framework"},
        "Flask": {"category": "开发框架", "layer": "framework"},
        "FastAPI": {"category": "开发框架", "layer": "framework"},
        "Vue": {"category": "前端技术", "layer": "frontend"},
        "React": {"category": "前端技术", "layer": "frontend"},
        "Angular": {"category": "前端技术", "layer": "frontend"},
        "Node.js": {"category": "前端技术", "layer": "frontend"},
        "HTML5": {"category": "前端技术", "layer": "frontend"},
        "CSS3": {"category": "前端技术", "layer": "frontend"},
        "MySQL": {"category": "数据库", "layer": "database"},
        "Oracle": {"category": "数据库", "layer": "database"},
        "PostgreSQL": {"category": "数据库", "layer": "database"},
        "SQL Server": {"category": "数据库", "layer": "database"},
        "MongoDB": {"category": "数据库", "layer": "database"},
        "Redis": {"category": "数据库", "layer": "database"},
        "Elasticsearch": {"category": "数据库", "layer": "database"},
        "HBase": {"category": "数据库", "layer": "database"},
        "ClickHouse": {"category": "数据库", "layer": "database"},
        "Doris": {"category": "数据库", "layer": "database"},
        "Hudi": {"category": "数据库", "layer": "database"},
        "Hadoop": {"category": "大数据", "layer": "bigdata"},
        "Spark": {"category": "大数据", "layer": "bigdata"},
        "Flink": {"category": "大数据", "layer": "bigdata"},
        "Hive": {"category": "大数据", "layer": "bigdata"},
        "Kafka": {"category": "大数据", "layer": "bigdata"},
        "TensorFlow": {"category": "AI算法", "layer": "ai"},
        "PyTorch": {"category": "AI算法", "layer": "ai"},
        "LangChain": {"category": "AI算法", "layer": "ai"},
        "LangGraph": {"category": "AI算法", "layer": "ai"},
        "RAG": {"category": "AI算法", "layer": "ai"},
        "LLM": {"category": "AI算法", "layer": "ai"},
        "NLP": {"category": "AI算法", "layer": "ai"},
        "CNN": {"category": "AI算法", "layer": "ai"},
        "Transformer": {"category": "AI算法", "layer": "ai"},
        "Diffusion": {"category": "AI算法", "layer": "ai"},
        "GAN": {"category": "AI算法", "layer": "ai"},
        "3DGS": {"category": "AI算法", "layer": "ai"},
        "SMPL": {"category": "AI算法", "layer": "ai"},
        "MANO": {"category": "AI算法", "layer": "ai"},
        "OpenCV": {"category": "AI算法", "layer": "ai"},
        "Docker": {"category": "云原生", "layer": "cloud"},
        "Kubernetes": {"category": "云原生", "layer": "cloud"},
        "K8s": {"category": "云原生", "layer": "cloud"},
        "Jenkins": {"category": "运维工具", "layer": "devops"},
        "Git": {"category": "运维工具", "layer": "tools"},
        "Linux": {"category": "运维工具", "layer": "devops"},
        "Nginx": {"category": "运维工具", "layer": "devops"},
        "RabbitMQ": {"category": "运维工具", "layer": "devops"},
        "Jira": {"category": "运维工具", "layer": "tools"},
        "Prometheus": {"category": "运维工具", "layer": "devops"},
        "Grafana": {"category": "运维工具", "layer": "devops"},
        "MQTT": {"category": "运维工具", "layer": "devops"},
        "ZK": {"category": "运维工具", "layer": "devops"},
        "ZooKeeper": {"category": "运维工具", "layer": "devops"},
        "JUnit": {"category": "测试工具", "layer": "tools"},
        "Selenium": {"category": "测试工具", "layer": "tools"},
        "JMeter": {"category": "测试工具", "layer": "tools"},
        "unittest": {"category": "测试工具", "layer": "tools"},
        "pytest": {"category": "测试工具", "layer": "tools"},
        "CVAT": {"category": "测试工具", "layer": "tools"},
        "LabelMe": {"category": "测试工具", "layer": "tools"},
        "LabelStudio": {"category": "测试工具", "layer": "tools"},
        "UEFI": {"category": "硬件开发", "layer": "tools"},
        "BIOS": {"category": "硬件开发", "layer": "tools"},
        "BMC": {"category": "硬件开发", "layer": "tools"},
        "CPLD": {"category": "硬件开发", "layer": "tools"},
        "FPGA": {"category": "硬件开发", "layer": "tools"},
        "PLC": {"category": "硬件开发", "layer": "tools"},
        "Stable Diffusion": {"category": "AI算法", "layer": "ai"}
    },
    "skill_synonyms": {
        "Java": ["java", "jdk", "j2ee", "j2se"],
        "Python": ["python", "py", "python3"],
        "C++": ["c++", "cpp", "c plus plus"],
        "Go": ["go", "golang", "go语言"],
        "SQL": ["sql", "结构化查询语言"],
        "Scala": ["scala"],
        "MySQL": ["mysql", "my sql"],
        "Oracle": ["oracle"],
        "Redis": ["redis", "缓存"],
        "Elasticsearch": ["elasticsearch", "es"],
        "Doris": ["doris"],
        "Hudi": ["hudi"],
        "Spark": ["spark"],
        "Flink": ["flink"],
        "Kafka": ["kafka"],
        "TensorFlow": ["tensorflow", "tf"],
        "PyTorch": ["pytorch", "torch"],
        "LangChain": ["langchain"],
        "LLM": ["llm", "大模型"],
        "NLP": ["nlp", "自然语言处理"],
        "Transformer": ["transformer"],
        "Diffusion": ["diffusion"],
        "GAN": ["gan"],
        "3DGS": ["3dgs", "3d gaussian", "3d gaussian splatting"],
        "OpenCV": ["opencv"],
        "Docker": ["docker"],
        "Kubernetes": ["kubernetes", "k8s"],
        "Git": ["git"],
        "Linux": ["linux"],
        "Nginx": ["nginx"],
        "MQTT": ["mqtt"],
        "ZK": ["zk", "zookeeper"],
        "Vue": ["vue", "vuejs", "vue.js"],
        "React": ["react", "reactjs", "react.js"],
        "Node.js": ["node.js", "nodejs", "node"],
        "CVAT": ["cvat"],
        "LabelMe": ["labelme"],
        "LabelStudio": ["labelstudio"],
        "UEFI": ["uefi"],
        "BIOS": ["bios"],
        "BMC": ["bmc"],
        "CPLD": ["cpld"],
        "FPGA": ["fpga"],
        "PLC": ["plc"],
        "SMPL": ["smpl"],
        "MANO": ["mano"],
        "Stable Diffusion": ["stable diffusion"]
    },
    "skill_categories": ["编程语言", "开发框架", "数据库", "大数据", "云原生", "AI算法", "前端技术", "运维工具", "测试工具", "硬件开发"],
    "skill_layers": ["language", "framework", "database", "bigdata", "cloud", "ai", "frontend", "devops", "tools"],
    "generic_business_skills": ["沟通能力", "团队协作", "逻辑思维", "问题解决", "学习能力", "项目管理", "文档撰写", "抗压能力"]
}

DEFAULT_POSITION_DICT = {
    "position_standard": {
        "算法工程师": ["算法工程师", "AI算法工程师", "ai算法工程师", "人工智能算法工程师", "深度学习算法工程师", "大模型算法工程师", "NLP算法工程师", "自然语言处理算法工程师", "推荐算法工程师", "搜索算法工程师", "数据算法工程师", "风控算法工程师", "量化算法工程师", "策略算法工程师", "视觉算法工程师", "计算机视觉算法工程师", "图像算法工程师", "CV算法工程师", "感知算法工程师"],
        "产品经理": ["产品经理", "AI产品经理", "ai产品经理", "AI产品", "产品经理/主管", "高级产品经理", "产品总监", "AI产品总监"],
        "数据分析师": ["数据分析师", "数据分析工程师", "大数据分析师", "商业数据分析师", "BI数据分析师", "数据挖掘分析师"],
        "AI应用开发工程师": ["AI应用开发工程师", "AI应用工程师", "AI技术应用工程师"],
        "AI开发工程师": ["AI开发工程师", "ai工程师", "AI工程师", "人工智能工程师", "AI研发工程师"],
        "软件开发工程师": ["软件工程师", "软件开发工程师", "中级软件工程师", "高级软件工程师"],
        "嵌入式开发工程师": ["嵌入式软件工程师", "嵌入式工程师"],
        "大数据开发工程师": ["大数据开发工程师", "数据开发工程师", "数据工程师"],
        "Java开发工程师": ["java开发工程师", "Java开发工程师", "java工程师", "Java工程师"],
        "后端开发工程师": ["后端开发工程师", "后端工程师"],
        "Python开发工程师": ["Python开发工程师", "python工程师", "Python工程师"],
        "前端开发工程师": ["前端开发工程师", "前端工程师"],
        "全栈开发工程师": ["全栈工程师", "全栈开发工程师"],
        "系统架构师": ["系统架构师", "架构师", "AI架构师", "技术架构师", "首席架构师"],
        "Go开发工程师": ["Golang开发工程师", "golang工程师", "Go工程师"],
        "测试工程师": ["测试工程师", "软件测试工程师", "自动化测试工程师", "QA测试工程师"],
        "视觉工程师": ["视觉工程师", "机器视觉工程师", "计算机视觉工程师"],
        "销售经理": ["销售经理", "大客户销售", "大客户经理"],
        "销售工程师": ["销售工程师", "高级销售工程师"],
        "售前工程师": ["售前工程师", "售前方案工程师", "售前技术支持工程师"],
        "解决方案工程师": ["解决方案工程师", "高级解决方案工程师"],
        "项目经理": ["项目经理", "项目管理", "技术项目经理"],
        "电气工程师": ["电气工程师"],
        "硬件工程师": ["硬件工程师"],
        "电子工程师": ["电子工程师"],
        "自动化工程师": ["自动化工程师"],
        "机械工程师": ["机械工程师"],
        "机器人工程师": ["机器人调试工程师", "机器人工程师"],
        "新媒体运营": ["新媒体运营"],
        "市场专员": ["市场专员", "市场经理"],
        "投资经理": ["投资经理"],
        "财务经理": ["财务经理"],
        "风控经理": ["风控经理"],
        "运维工程师": ["运维工程师", "DevOps工程师"],
        "云计算工程师": ["云计算工程师", "云原生工程师"],
        "网络工程师": ["网络工程师", "通信网络工程师"],
        "安全工程师": ["安全工程师", "数据安全工程师", "信息安全工程师"],
        "UI设计师": ["UI设计师", "UX设计师", "交互设计师"],
        "大模型应用开发工程师": ["大模型应用开发工程师", "LLM工程师", "Agent开发工程师", "RAG工程师"],
        "知识图谱工程师": ["知识图谱工程师"],
        "数据挖掘工程师": ["数据挖掘工程师", "数据挖掘分析工程师"],
        "爬虫工程师": ["爬虫工程师"],
        "ETL工程师": ["ETL工程师", "ETL开发工程师"],
        "数据库工程师": ["DBA", "数据库工程师"],
        "数据仓库工程师": ["数据仓库工程师"],
        "BI工程师": ["BI工程师"],
        "实施工程师": ["实施工程师"],
        "技术支持工程师": ["技术支持工程师", "售后工程师", "客服工程师"],
        "研发工程师": ["研发工程师"],
        "高级工程师": ["高级工程师"],
        "资深工程师": ["资深工程师"],
        "专家": ["专家", "技术专家", "首席专家"],
        "总监": ["总监", "技术总监", "CTO"],
        "经理": ["经理", "技术经理"],
        "主管": ["主管"],
        "专员": ["专员"],
        "顾问": ["顾问", "技术顾问"]
    },
    "position_type_map": {
        "算法": ["算法", "AI", "机器学习", "深度学习", "NLP", "视觉", "计算机视觉", "图像", "大模型", "模型研发"],
        "研发": ["开发", "工程师", "程序员", "编码", "软件", "程序", "研发"],
        "产品": ["产品", "运营", "新媒体"],
        "测试": ["测试", "QA", "质量保证"],
        "运维": ["运维", "DevOps", "运维开发"],
        "架构": ["架构", "architect"],
        "数据": ["数据", "大数据", "BI", "数据分析", "数据挖掘"],
        "销售": ["销售", "售前", "市场", "客户", "顾问"],
        "设计": ["设计", "UI", "UX", "交互"],
        "管理": ["经理", "总监", "主管", "CTO", "VP", "负责人", "投资"]
    },
    "position_level_prefixes": ["资深", "高级", "中级", "初级", "助理", "Lead", "lead", "Deputy", "deputy", "Senior", "senior", "Junior", "junior", "Principal", "principal", "Staff", "staff"],
    "position_types": ["研发", "算法", "产品", "测试", "运维", "架构", "数据", "销售", "设计", "管理", "其他"]
}

def load_dictionaries():
    os.makedirs(DICT_DIR, exist_ok=True)
    
    skill_dict_path = os.path.join(DICT_DIR, "skill_dict.json")
    position_dict_path = os.path.join(DICT_DIR, "position_dict.json")
    
    if os.path.exists(skill_dict_path):
        with open(skill_dict_path, 'r', encoding='utf-8') as f:
            skill_data = json.load(f)
    else:
        skill_data = DEFAULT_SKILL_DICT
        with open(skill_dict_path, 'w', encoding='utf-8') as f:
            json.dump(skill_data, f, ensure_ascii=False, indent=4)
        print(f"  - 自动生成技能词典: {skill_dict_path}")
    
    if os.path.exists(position_dict_path):
        with open(position_dict_path, 'r', encoding='utf-8') as f:
            position_data = json.load(f)
    else:
        position_data = DEFAULT_POSITION_DICT
        with open(position_dict_path, 'w', encoding='utf-8') as f:
            json.dump(position_data, f, ensure_ascii=False, indent=4)
        print(f"  - 自动生成岗位词典: {position_dict_path}")
    
    return {
        "SKILL_MAP": skill_data["skills"],
        "SKILL_SYNONYMS": skill_data["skill_synonyms"],
        "SKILL_CATEGORIES": skill_data["skill_categories"],
        "SKILL_LAYERS": skill_data["skill_layers"],
        "GENERIC_BUSINESS_SKILLS": skill_data.get("generic_business_skills", []),
        "POSITION_STANDARD": position_data["position_standard"],
        "POSITION_TYPE_MAP": position_data["position_type_map"],
        "POSITION_LEVEL_PREFIXES": position_data["position_level_prefixes"],
        "POSITION_TYPES": position_data["position_types"]
    }

print("📚 加载词典...")
DICTS = load_dictionaries()
print(f"  - 技能词典: {len(DICTS['SKILL_MAP'])} 个技能")
print(f"  - 岗位词典: {len(DICTS['POSITION_STANDARD'])} 个标准岗位")

# ============================================================
# 新增：时序加权配置
# ============================================================
TIME_WEIGHT_RULES = {
    "2025-2026": {"weight": 1.0, "label": "fresh", "quality_flag": ""},
    "2022-2024": {"weight": 0.6, "label": "normal", "quality_flag": ""},
    "2020-2021": {"weight": 0.2, "label": "expired", "quality_flag": "expired"}
}

def calculate_time_weight(year):
    if year >= 2025:
        return TIME_WEIGHT_RULES["2025-2026"]
    elif year >= 2022:
        return TIME_WEIGHT_RULES["2022-2024"]
    else:
        return TIME_WEIGHT_RULES["2020-2021"]

# ============================================================
# 新增：LLM深度清洗
# ============================================================
LLM_CLEAN_PROMPT = """
你是一个专业的JD文本清洗助手。请对以下招聘职位描述进行深度语义清洗：

任务要求：
1. 只保留核心内容：岗位职责、任职硬性要求、技能要求
2. 删除所有冗余信息：企业宣传、福利待遇、公司介绍、发展前景描述
3. 删除客套话、广告话术、无关内容
4. 保留关键的技术技能名称和要求描述
5. 输出格式：纯文本，简洁清晰，不要分点，不要使用markdown

请直接输出清洗后的JD文本：
"""

_global_llm_client = None

def get_llm_client():
    global _global_llm_client
    if _global_llm_client is None:
        _global_llm_client = SparkLLMClient()
    return _global_llm_client

def llm_clean_jd(jd_text):
    if not SPARKAI_AVAILABLE or not jd_text or len(str(jd_text).strip()) < 50:
        return "", "rule_only"
    
    try:
        llm_client = get_llm_client()
        if not llm_client.initialized:
            return "", "rule_only"
        
        result = llm_client.generate(LLM_CLEAN_PROMPT, str(jd_text), max_tokens=1024)
        
        if result and len(result.strip()) >= 30:
            return result.strip(), "llm_enhanced"
        else:
            return "", "rule_only"
    except Exception as e:
        print(f"⚠️ LLM清洗失败: {str(e)[:50]}")
        return "", "rule_only"

# ============================================================
# 原有工具函数保留
# ============================================================
def clean_text(text):
    if pd.isna(text) or str(text).strip() == "":
        return ""
    text = str(text)
    text = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', "", text)
    text = re.sub(r'[\n\r\t]', " ", text)
    text = re.sub(r"\s+", " ", text)
    watermark_patterns = [
        r"马\s*克\s*数\s*据", r"macrodatas\.cn", r"微信公众号.*数据",
        r"数据由.*整理", r"来源：.*数据网", r"更多数据：.*数据",
        r"搜索.*数据网", r"关注公众号.*数据", r"来自.*数据官网",
    ]
    for pattern in watermark_patterns:
        text = re.sub(pattern, "", text, flags=re.IGNORECASE)
    text = re.sub(r"职位编号[:：]\d+", "", text)
    text = re.sub(r"招聘编号[:：]\d+", "", text)
    text = re.sub(r"[（(][A-Za-z0-9_\-]{1,20}[）)]", "", text)
    return text.strip()

def standardize_post(post_name):
    if pd.isna(post_name) or str(post_name).strip() == "":
        return "其他"
    name = str(post_name).strip()
    name_clean = re.sub(r"[（(【\[][^）)】\]]*[）)】\]]", "", name)
    name_clean = re.sub(r"[\-#]\s*\d+\s*$", "", name_clean)
    name_clean = re.sub(r"[\|｜·•■◆★☆]", " ", name_clean)
    name_clean = re.sub(r"\s+", " ", name_clean).strip()
    for prefix in DICTS["POSITION_LEVEL_PREFIXES"]:
        if name_clean.startswith(prefix):
            name_clean = name_clean[len(prefix):].strip()
            break
    name_clean = name_clean.replace(" ", "").replace("-", "")
    name_low = name_clean.lower()
    
    keyword_rules = [
        (lambda x: "java" in x or "jdk" in x, "Java开发工程师"),
        (lambda x: "python" in x or "py" in x, "Python开发工程师"),
        (lambda x: "golang" in x or "go语言" in x, "Go开发工程师"),
        (lambda x: "算法" in x and ("ai" in x or "人工智能" in x or "深度学习" in x or "大模型" in x or "nlp" in x or "机器学习" in x), "算法工程师"),
        (lambda x: "算法" in x and ("图像" in x or "视觉" in x or "cv" in x), "图像算法工程师"),
        (lambda x: "算法" in x, "算法工程师"),
        (lambda x: "架构" in x or "architect" in x, "系统架构师"),
        (lambda x: "全栈" in x or "fullstack" in x, "全栈开发工程师"),
        (lambda x: "前端" in x or "frontend" in x or "vue" in x or "react" in x, "前端开发工程师"),
        (lambda x: "后端" in x or "backend" in x, "后端开发工程师"),
        (lambda x: "数据" in x and ("分析" in x or "analyst" in x), "数据分析师"),
        (lambda x: "数据" in x and ("开发" in x or "engineer" in x), "大数据开发工程师"),
        (lambda x: "测试" in x or "qa" in x, "测试工程师"),
        (lambda x: "运维" in x or "devops" in x, "运维工程师"),
        (lambda x: "产品" in x, "产品经理"),
        (lambda x: "ai" in x or "人工智能" in x, "AI开发工程师"),
        (lambda x: "机器学习" in x, "算法工程师"),
        (lambda x: "深度学习" in x, "算法工程师"),
        (lambda x: "nlp" in x or "自然语言处理" in x, "算法工程师"),
        (lambda x: "视觉" in x or "vision" in x, "视觉工程师"),
        (lambda x: "嵌入式" in x, "嵌入式开发工程师"),
        (lambda x: "爬虫" in x, "爬虫工程师"),
        (lambda x: "etl" in x, "ETL工程师"),
        (lambda x: "bi" in x, "BI工程师"),
        (lambda x: "数据库" in x or "dba" in x, "数据库工程师"),
        (lambda x: "大数据" in x, "大数据开发工程师"),
        (lambda x: "云计算" in x or "云原生" in x, "云计算工程师"),
        (lambda x: "网络" in x, "网络工程师"),
        (lambda x: "安全" in x, "安全工程师"),
        (lambda x: "销售" in x, "销售工程师"),
        (lambda x: "售前" in x, "售前工程师"),
        (lambda x: "解决方案" in x, "解决方案工程师"),
        (lambda x: "项目" in x, "项目经理"),
        (lambda x: "机械" in x, "机械工程师"),
        (lambda x: "电气" in x, "电气工程师"),
        (lambda x: "硬件" in x, "硬件工程师"),
        (lambda x: "电子" in x, "电子工程师"),
        (lambda x: "自动化" in x, "自动化工程师"),
        (lambda x: "机器人" in x, "机器人工程师"),
        (lambda x: "ui" in x or "ux" in x or "交互" in x or "设计" in x, "UI设计师"),
        (lambda x: "运营" in x, "运营"),
        (lambda x: "市场" in x, "市场专员"),
        (lambda x: "财务" in x, "财务经理"),
        (lambda x: "研发" in x, "研发工程师"),
        (lambda x: "专家" in x, "专家"),
        (lambda x: "总监" in x or "cto" in x, "总监"),
        (lambda x: "经理" in x, "经理"),
        (lambda x: "主管" in x, "主管"),
        (lambda x: "专员" in x, "专员"),
        (lambda x: "开发" in x and "工程师" in x, "软件开发工程师"),
        (lambda x: "工程师" in x, "工程师"),
    ]
    
    for condition, standard_name in keyword_rules:
        if condition(name_low):
            return standard_name
    
    for standard_name, synonyms in DICTS["POSITION_STANDARD"].items():
        for synonym in synonyms:
            if synonym.lower() in name_low:
                return standard_name
    
    return name_clean

def extract_skills_with_level(jd_text):
    if pd.isna(jd_text) or not str(jd_text).strip():
        return {"skills": [], "levels": [], "categories": [], "layers": []}
    
    text = str(jd_text)
    level_words = SCHEMA["proficiency_level"]["mapping"]
    
    result = []
    for skill, info in DICTS["SKILL_MAP"].items():
        synonyms = DICTS["SKILL_SYNONYMS"].get(skill, [skill])
        found = False
        for syn in synonyms:
            pattern = re.compile(re.escape(syn), re.IGNORECASE)
            if pattern.search(text):
                found = True
                break
        if not found:
            continue
        
        best_level = "familiar"
        for level_word, level_code in level_words.items():
            if re.search(r"[。，；；、]\s*" + re.escape(level_word) + r".*?" + re.escape(skill), text, re.IGNORECASE):
                if level_code == "expert":
                    best_level = "expert"
                    break
                elif level_code == "proficient" and best_level != "expert":
                    best_level = "proficient"
                elif level_code == "skilled" and best_level not in ["expert", "proficient"]:
                    best_level = "skilled"
        
        if re.search(r"精通.*?" + re.escape(skill), text, re.IGNORECASE):
            best_level = "expert"
        elif re.search(r"熟练.*?" + re.escape(skill), text, re.IGNORECASE):
            best_level = "proficient"
        
        result.append({
            "skill": skill,
            "level": best_level,
            "category": info["category"],
            "layer": info["layer"]
        })
    
    if not result:
        for skill_name in DICTS["GENERIC_BUSINESS_SKILLS"]:
            result.append({
                "skill": skill_name,
                "level": "familiar",
                "category": "通用能力",
                "layer": "tools"
            })
    
    skills = [r["skill"] for r in result]
    levels = [r["level"] for r in result]
    categories = [r["category"] for r in result]
    layers = [r["layer"] for r in result]
    
    return {
        "skills": skills,
        "levels": levels,
        "categories": categories,
        "layers": layers
    }

def determine_position_type(post_name):
    if pd.isna(post_name):
        return "其他"
    name = str(post_name).lower()
    for ptype, keywords in DICTS["POSITION_TYPE_MAP"].items():
        for keyword in keywords:
            if keyword.lower() in name:
                return ptype
    return "其他"

def evaluate_data_quality(row):
    flags = []
    
    if pd.notna(row["最低月薪"]) and pd.notna(row["最高月薪"]) and row["最低月薪"] > 0 and row["最高月薪"] > 0:
        flags.append("complete")
    else:
        flags.append("missing_salary")
    
    if pd.isna(row["要求经验"]) or str(row["要求经验"]).strip() == "":
        flags.append("missing_exp")
    
    jd_len = len(str(row["清洗后职位描述"]).strip()) if pd.notna(row["清洗后职位描述"]) else 0
    if jd_len < 50:
        flags.append("short_jd")
    
    if jd_len > 0 and ("马-克-数-据" in str(row["清洗后职位描述"]) or "macrodatas" in str(row["清洗后职位描述"])):
        flags.append("noise")
    
    if pd.notna(row.get("time_weight_label")) and row["time_weight_label"] == "expired":
        flags.append("expired")
    
    return ",".join(flags)

def generate_matching_template(row):
    skills = row["提取技能"].split(",") if pd.notna(row["提取技能"]) else []
    levels = row["技能级别"].split(",") if pd.notna(row["技能级别"]) else []
    
    template = []
    for i, skill in enumerate(skills):
        level = levels[i] if i < len(levels) else "familiar"
        template.append(f"{skill}:{level}")
    
    return ",".join(template)

def parse_salary(sal_value):
    if pd.isna(sal_value) or str(sal_value).strip() == "":
        return np.nan
    text = str(sal_value).strip().replace(",", "").replace(" ", "")
    nums = re.findall(r"\d+\.?\d*", text)
    if nums:
        val = float(nums[0])
        if val > 0:
            return val
    return np.nan

def generate_record_hash(row):
    key_str = f"{row['企业名称']}_{row['招聘岗位']}_{row['职位描述']}"
    return hashlib.md5(key_str.encode('utf-8')).hexdigest()

def mark_data_source(source_value):
    if pd.isna(source_value):
        return "未知"
    source = str(source_value).strip()
    if "平台1" in source or "平台一" in source:
        return "平台1"
    elif "平台2" in source or "平台二" in source:
        return "平台2"
    elif "平台3" in source or "平台三" in source:
        return "平台3"
    return source

def generate_test_set(df, sample_size=150):
    test_df = df.copy()
    test_df = test_df[test_df["清洗后职位描述"] != ""].sample(n=min(sample_size, len(test_df)), random_state=42)
    test_df["标注岗位类别"] = ""
    test_df["标注技能标签"] = ""
    test_df["标注薪资等级"] = ""
    test_df["标注经验要求"] = ""
    test_df["标注数据质量"] = ""
    return test_df

# ============================================================
# 新增：多年份批量读取
# ============================================================
def find_year_files(input_dir=None):
    if input_dir is None:
        input_dir = INPUT_DIR
    
    year_pattern = re.compile(r'202[0-6]')
    files = []
    
    for filename in os.listdir(input_dir):
        if filename.endswith(('.xlsx', '.csv')) and '人工智能招聘大数据' in filename:
            match = year_pattern.search(filename)
            if match:
                year = int(match.group())
                if 2020 <= year <= 2026:
                    files.append({
                        'path': os.path.join(input_dir, filename),
                        'year': year,
                        'filename': filename
                    })
    
    files.sort(key=lambda x: x['year'])
    return files

def load_year_file(file_info):
    path = file_info['path']
    year = file_info['year']
    
    try:
        if path.endswith('.xlsx'):
            df = pd.read_excel(path)
        else:
            df = pd.read_csv(path, encoding='utf-8-sig', low_memory=False)
        
        df['year'] = year
        
        if '招聘发布年份' not in df.columns or df['招聘发布年份'].isna().all():
            df['招聘发布年份'] = year
        
        print(f"   ✅ 加载 {file_info['filename']}: {len(df)} 条")
        return df
    except Exception as e:
        print(f"   ❌ 加载 {file_info['filename']} 失败: {str(e)[:50]}")
        return None

def load_all_year_data(input_dir=None):
    print("\n📥 批量读取多年份数据...")
    files = find_year_files(input_dir)
    print(f"   发现 {len(files)} 个年份文件: {[f['year'] for f in files]}")
    
    dfs = []
    for file_info in files:
        df = load_year_file(file_info)
        if df is not None:
            dfs.append(df)
    
    if not dfs:
        print("   ❌ 未加载到任何数据")
        return pd.DataFrame()
    
    combined = pd.concat(dfs, ignore_index=True)
    print(f"   📦 合并完成: {len(combined)} 条")
    return combined

# ============================================================
# 新增：多源多年份冲突融合
# ============================================================
def weighted_skill_fusion(df):
    print("\n🔄 多源多年份技能加权融合...")
    
    group_key = ["标准化岗位", "企业名称"]
    
    skill_weights = defaultdict(float)
    skill_year_dist = defaultdict(set)
    
    for _, row in df.iterrows():
        weight = row.get("time_weight", 0.5)
        year = row.get("year", 2026)
        skills = str(row.get("提取技能", "")).split(",") if pd.notna(row["提取技能"]) else []
        
        for skill in skills:
            if skill.strip():
                skill_weights[skill.strip()] += weight
                skill_year_dist[skill.strip()].add(year)
    
    THRESHOLD = 1.0
    final_skills = {skill: weight for skill, weight in skill_weights.items() if weight >= THRESHOLD}
    
    noise_skills = []
    for skill, years in skill_year_dist.items():
        if len(years) == 1 and min(years) < 2023:
            noise_skills.append(skill)
    
    conflict_log = {
        "total_skills": len(skill_weights),
        "final_skills": len(final_skills),
        "noise_skills": noise_skills,
        "skill_weights": dict(sorted(skill_weights.items(), key=lambda x: -x[1])[:20])
    }
    
    print(f"   📊 技能加权融合: {len(skill_weights)} -> {len(final_skills)} 个技能")
    print(f"   ⚠️ 噪声技能: {len(noise_skills)} 个")
    
    return final_skills, conflict_log

# ============================================================
# 主清洗函数（增强版）
# ============================================================
def clean_data(input_path=None, output_path=None, years=None, use_llm_clean=True):
    if output_path is None:
        output_path = OUTPUT_FILE
    
    if input_path and os.path.isfile(input_path):
        print(f"\n📥 读取单个文件: {input_path}")
        if input_path.endswith(".xlsx"):
            df = pd.read_excel(input_path)
        else:
            df = pd.read_csv(input_path, encoding="utf-8-sig", low_memory=False)
        
        match = re.search(r'202[0-6]', input_path)
        year = int(match.group()) if match else 2026
        df['year'] = year
        if '招聘发布年份' not in df.columns:
            df['招聘发布年份'] = year
    else:
        df = load_all_year_data(input_path)
    
    if len(df) == 0:
        print("❌ 无数据可处理")
        return pd.DataFrame()
    
    print(f"\n📊 原始数据：{len(df)} 条，{df.shape[1]} 列")
    original_count = len(df)
    
    if years:
        mask_year = df['year'].isin(years)
        df = df[mask_year].copy()
        print(f"🔍 筛选年份 {years}: {len(df)} 条")
    
    # ---------- 步骤1：删除关键字段缺失的无效行 ----------
    print("\n🔍 过滤无效行：")
    mask_valid_post = df["招聘岗位"].astype(str).str.strip() != ""
    mask_valid_jd = df["职位描述"].astype(str).str.strip() != ""
    mask_valid_city = df["工作城市"].astype(str).str.strip() != ""
    df = df[mask_valid_post & mask_valid_jd & mask_valid_city].copy()
    removed_no_key = original_count - len(df)
    print(f"  - 删除关键信息缺失：{removed_no_key} 条")

    # ---------- 步骤2：时序加权计算 ----------
    print("\n⏰ 时序加权计算：")
    df['time_weight'] = df['year'].apply(lambda y: calculate_time_weight(y)['weight'])
    df['time_weight_label'] = df['year'].apply(lambda y: calculate_time_weight(y)['label'])
    weight_dist = df['time_weight'].value_counts()
    print(f"  - 权重分布: {dict(weight_dist)}")

    # ---------- 步骤3：数据来源标记 ----------
    print("\n🏷️ 数据来源标记：")
    if "来源" in df.columns:
        df["data_source"] = df["来源"].apply(mark_data_source)
        source_dist = df["data_source"].value_counts()
        print(f"  - 来源分布：{dict(source_dist)}")
    else:
        df["data_source"] = "未知"
        print(f"  - 无来源字段，标记为未知")

    # ---------- 步骤4：全维度去重 ----------
    print("\n🗑️ 全维度去重处理：")
    df["record_hash"] = df.apply(generate_record_hash, axis=1)
    
    duplicate_count = df.duplicated(subset=["record_hash"]).sum()
    df = df.drop_duplicates(subset=["record_hash"], keep="first")
    print(f"  - 删除完全重复数据：{duplicate_count} 条")
    
    df = df.sort_values('year', ascending=False)
    df = df.drop_duplicates(subset=["企业名称", "招聘岗位"], keep="first")
    cross_year_dup = original_count - duplicate_count - len(df)
    print(f"  - 删除跨年份同企业同岗位重复：{cross_year_dup} 条")

    # ---------- 步骤5：薪资处理 ----------
    print("\n💰 薪资处理：")
    df["最低月薪"] = df["最低月薪"].apply(parse_salary)
    df["最高月薪"] = df["最高月薪"].apply(parse_salary)
    mask_salary_valid = ~df["最低月薪"].isna() | ~df["最高月薪"].isna()
    removed_no_salary = len(df) - mask_salary_valid.sum()
    df = df[mask_salary_valid].copy()
    print(f"  - 删除无薪资信息：{removed_no_salary} 条")
    df["最低月薪"] = df["最低月薪"].fillna(df["最高月薪"])
    df["最高月薪"] = df["最高月薪"].fillna(df["最低月薪"])
    mask_swap = df["最低月薪"] > df["最高月薪"]
    swap_count = mask_swap.sum()
    if swap_count > 0:
        df.loc[mask_swap, ["最低月薪", "最高月薪"]] = df.loc[mask_swap, ["最高月薪", "最低月薪"]].values
        print(f"  - 修正最低>最高薪资：{swap_count} 条")
    df["平均月薪"] = (df["最低月薪"] + df["最高月薪"]) / 2

    # ---------- 步骤6：双层文本清洗 ----------
    print("\n🧹 双层文本清洗：")
    df["清洗后职位描述"] = df["职位描述"].apply(clean_text)
    
    if use_llm_clean and SPARKAI_AVAILABLE:
        llm_results = df["清洗后职位描述"].apply(llm_clean_jd)
        df["llm_cleaned_description"] = llm_results.apply(lambda x: x[0])
        df["llm_clean_flag"] = llm_results.apply(lambda x: x[1])
        
        mask_use_llm = df["llm_clean_flag"] == "llm_enhanced"
        df.loc[mask_use_llm, "清洗后职位描述"] = df.loc[mask_use_llm, "llm_cleaned_description"]
        
        llm_success = mask_use_llm.sum()
        print(f"  - LLM清洗成功：{llm_success} 条")
        print(f"  - 规则清洗：{len(df) - llm_success} 条")
    else:
        df["llm_clean_flag"] = "rule_only"
        print(f"  - LLM清洗未启用，仅使用规则清洗")

    # ---------- 步骤7：岗位标准化 ----------
    print("\n🏷️ 岗位标准化：")
    df["标准化岗位"] = df["招聘岗位"].apply(standardize_post)

    # ---------- 步骤8：技能提取 ----------
    print("\n🔧 技能提取（含级别和分类）：")
    skill_results = df["清洗后职位描述"].apply(extract_skills_with_level)
    df["提取技能"] = skill_results.apply(lambda x: ",".join(x["skills"]))
    df["技能级别"] = skill_results.apply(lambda x: ",".join(x["levels"]))
    df["技能分类"] = skill_results.apply(lambda x: ",".join(x["categories"]))
    df["技术分层"] = skill_results.apply(lambda x: ",".join(x["layers"]))

    # ---------- 步骤9：岗位类型识别 ----------
    print("\n🏢 岗位类型识别：")
    df["position_type"] = df["标准化岗位"].apply(determine_position_type)

    # ---------- 步骤10：数据质量评估 ----------
    print("\n✅ 数据质量评估：")
    df["data_quality"] = df.apply(evaluate_data_quality, axis=1)

    # ---------- 步骤11：人岗匹配模板 ----------
    print("\n🎯 生成人岗匹配模板：")
    df["matching_support"] = df.apply(generate_matching_template, axis=1)

    # ---------- 步骤12：多源冲突融合 ----------
    print("\n🔄 多源多年份冲突融合：")
    _, conflict_log = weighted_skill_fusion(df)
    df["conflict_log"] = json.dumps(conflict_log, ensure_ascii=False)

    # ---------- 步骤13：结果整理 ----------
    OUTPUT_COLUMNS = [
        "人工智能关键词", "企业名称", "招聘岗位", "标准化岗位", "position_type",
        "工作城市", "工作区域", "最低月薪", "最高月薪", "平均月薪",
        "职位描述", "清洗后职位描述",
        "提取技能", "技能级别", "技能分类", "技术分层",
        "学历要求", "要求经验", "招聘人数", "招聘类别",
        "初级分类", "工作地点", "招聘发布年份",
        "data_source", "data_quality", "matching_support",
        "year", "time_weight", "time_weight_label", "llm_clean_flag", "conflict_log"
    ]
    for col in OUTPUT_COLUMNS:
        if col not in df.columns:
            df[col] = ""
    result_df = df[OUTPUT_COLUMNS].copy()

    result_df.to_csv(output_path, index=False, encoding="utf-8-sig")
    final_count = len(result_df)
    print(f"\n✅ 清洗完成！")
    print(f"   原始：{original_count} 条")
    print(f"   清洗后：{final_count} 条")
    print(f"   删除无效数据：{original_count - final_count} 条")
    print(f"   输出文件：{output_path}")

    return result_df

def print_samples(df):
    print("\n" + "="*80)
    print("📊 清洗效果样例：")
    print("="*80)

    print("\n--- 岗位标准化效果 ---")
    sample_posts = df[["招聘岗位", "标准化岗位", "position_type", "year", "time_weight"]].head(15)
    for _, row in sample_posts.iterrows():
        raw = str(row["招聘岗位"])[:50]
        std = str(row["标准化岗位"])
        ptype = str(row["position_type"])
        year = row["year"]
        weight = row["time_weight"]
        print(f"年:{year:4d} 权:{weight:4.1f} 原：{raw:50} → 标准：{std:20} → 类型：{ptype}")

    print("\n--- 技能提取效果（含级别和分类）---")
    sample_skills = df[df["提取技能"] != ""][["标准化岗位", "提取技能", "技能级别", "技能分类", "llm_clean_flag"]].head(10)
    for _, row in sample_skills.iterrows():
        post = str(row["标准化岗位"])[:20]
        skills = str(row["提取技能"])[:40]
        levels = str(row["技能级别"])[:40]
        cats = str(row["技能分类"])[:30]
        flag = row["llm_clean_flag"]
        print(f"岗位：{post:20} | 清洗:{flag:12} | 技能：{skills:40} | 级别：{levels:40} | 分类：{cats}")

    print("\n--- 数据来源与质量标记 ---")
    sample_quality = df[["标准化岗位", "data_source", "year", "time_weight_label", "最低月薪", "最高月薪", "data_quality"]].head(10)
    print(sample_quality.to_string(index=False))

    print("\n--- 人岗匹配模板 ---")
    sample_matching = df[df["matching_support"] != ""][["标准化岗位", "matching_support"]].head(8)
    for _, row in sample_matching.iterrows():
        post = str(row["标准化岗位"])[:20]
        template = str(row["matching_support"])[:60]
        print(f"岗位：{post:20} → 匹配模板：{template}")

    print("\n--- 岗位类型分布 ---")
    type_dist = df["position_type"].value_counts()
    print(type_dist.to_string())

    print("\n--- 年份分布 ---")
    year_dist = df["year"].value_counts().sort_index()
    print(year_dist.to_string())

    print("\n--- 权重分布 ---")
    weight_dist = df["time_weight"].value_counts().sort_index(ascending=False)
    print(weight_dist.to_string())

if __name__ == "__main__":
    cleaned_df = clean_data(use_llm_clean=True)
    print_samples(cleaned_df)
