"""
数据清洗模块 - data_cleaning.py
基于2020-2026年AI招聘CSV数据集，为Neo4j知识图谱构建做前置数据清洗

功能模块：
1. 通用文本清洗 - 空格、特殊字符、空值统一、日期标准化
2. 技能名称标准化 - 大小写归一、命名规范化、去重
3. 结构化字段解析 - 薪资数值化、经验提取、学历归一化
4. 招聘记录去重 - 基于企业+岗位+日期三重去重
5. 数据质量报告 - 清洗统计、异常记录追踪
6. 批量处理引擎 - 支持多文件批量清洗

Author: 知识图谱团队
Version: 1.0.0
"""

import re
import json
import logging
import hashlib
import math
import os
from typing import Dict, Iterable, Iterator, List, Tuple, Any, Optional, Union, Set
from datetime import datetime, date
from dataclasses import dataclass, field, asdict
from collections import defaultdict, Counter
from copy import deepcopy
from pathlib import Path
import warnings

MAX_ERROR_RECORDS = 1000

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


# ==================== 数据类定义 ====================

@dataclass
class CleaningStats:
    """清洗统计信息"""
    total_records: int = 0
    cleaned_records: int = 0
    duplicate_removed: int = 0
    null_value_replaced: int = 0
    date_normalized: int = 0
    skill_normalized: int = 0
    salary_parsed: int = 0
    experience_parsed: int = 0
    error_count: int = 0
    error_records: List[Dict] = field(default_factory=list)
    field_stats: Dict[str, Dict] = field(default_factory=lambda: defaultdict(dict))
    
    def to_dict(self) -> Dict[str, Any]:
        """转换为普通字典，避免 ``asdict`` 重建 ``defaultdict`` 失败。"""
        return {
            "total_records": self.total_records,
            "cleaned_records": self.cleaned_records,
            "duplicate_removed": self.duplicate_removed,
            "null_value_replaced": self.null_value_replaced,
            "date_normalized": self.date_normalized,
            "skill_normalized": self.skill_normalized,
            "salary_parsed": self.salary_parsed,
            "experience_parsed": self.experience_parsed,
            "error_count": self.error_count,
            "error_records": list(self.error_records),
            "field_stats": {key: dict(value) for key, value in self.field_stats.items()},
        }


@dataclass
class CleaningConfig:
    """清洗配置"""
    remove_extra_spaces: bool = True
    normalize_case_skills: bool = True
    parse_salary: bool = True
    parse_experience: bool = True
    normalize_education: bool = True
    remove_duplicates: bool = True
    standardize_dates: bool = True
    extract_skills_from_desc: bool = False  # 是否从职位描述提取技能
    output_format: str = "dict"  # dict, json, dataframe
    log_level: str = "INFO"


# ==================== 技能名称映射表 ====================

class SkillNormalizer:
    """
    技能名称标准化器
    支持可扩展的技能名称映射规则
    """
    
    # 基础技能映射表（大小写规范化）
    CASE_NORMALIZATION = {
        # 编程语言
        "python": "Python",
        "java": "Java",
        "javascript": "JavaScript",
        "typescript": "TypeScript",
        "c++": "C++",
        "c#": "C#",
        "golang": "Go",
        "go": "Go",
        "rust": "Rust",
        "scala": "Scala",
        "kotlin": "Kotlin",
        "swift": "Swift",
        "r": "R",
        "matlab": "MATLAB",
        "sql": "SQL",
        "shell": "Shell",
        "bash": "Bash",
        
        # AI框架
        "tensorflow": "TensorFlow",
        "pytorch": "PyTorch",
        "keras": "Keras",
        "paddlepaddle": "PaddlePaddle",
        "mindspore": "MindSpore",
        "scikit-learn": "Scikit-learn",
        "sklearn": "Scikit-learn",
        "xgboost": "XGBoost",
        "lightgbm": "LightGBM",
        
        # LLM框架
        "langchain": "LangChain",
        "langgraph": "LangGraph",
        "llamaindex": "LlamaIndex",
        "spring-ai": "Spring-AI",
        "spring ai": "Spring-AI",
        "springai": "Spring-AI",
        
        # 数据库
        "mysql": "MySQL",
        "postgresql": "PostgreSQL",
        "mongodb": "MongoDB",
        "redis": "Redis",
        "elasticsearch": "ES",
        "es": "ES",
        "oracle": "Oracle",
        "sql server": "SQL Server",
        "sqlserver": "SQL Server",
        "hive": "Hive",
        "hbase": "HBase",
        "cassandra": "Cassandra",
        "neo4j": "Neo4j",
        
        # 消息队列/中间件
        "kafka": "Kafka",
        "rabbitmq": "RabbitMQ",
        "rocketmq": "RocketMQ",
        "activemq": "ActiveMQ",
        "nginx": "Nginx",
        "tomcat": "Tomcat",
        "docker": "Docker",
        "kubernetes": "Kubernetes",
        "k8s": "Kubernetes",
        
        # 大数据
        "hadoop": "Hadoop",
        "spark": "Spark",
        "flink": "Flink",
        "storm": "Storm",
        
        # 云平台
        "aws": "AWS",
        "azure": "Azure",
        "gcp": "GCP",
        "aliyun": "阿里云",
        "阿里云": "阿里云",
        "腾讯云": "腾讯云",
        "华为云": "华为云",
        
        # 其他技术
        "git": "Git",
        "svn": "SVN",
        "jenkins": "Jenkins",
        "maven": "Maven",
        "gradle": "Gradle",
        "linux": "Linux",
        "unix": "Unix",
        "t-ts": "TTS",
        "tts": "TTS",
        "asr": "ASR",
        "nlp": "NLP",
        "cv": "CV",
        "ocr": "OCR",
    }
    
    # 特殊字符和变体映射
    VARIANT_MAPPING = {
        # 带版本号的技能
        r'python\s*3\.?\d*': 'Python',
        r'java\s*(\d+|se|ee|me)': 'Java',
        r'\.net\s*core': '.NET Core',
        r'\.net\s*framework': '.NET Framework',
        r'\.net': '.NET',
        r'node\.?js': 'Node.js',
        r'vue\.?js': 'Vue.js',
        r'react\.?js': 'React',
        r'angular\.?js': 'Angular',
    }

    _extraction_pattern = None

    @classmethod
    def extract_from_text(cls, text: Any) -> List[str]:
        """从职位描述中提取已知技能，并返回去重后的标准名称。"""
        if not isinstance(text, str) or not text.strip():
            return []

        if cls._extraction_pattern is None:
            # Longest aliases first prevents a shorter token consuming a more
            # specific one (for example Java before JavaScript).
            aliases = sorted(
                (alias for alias in cls.CASE_NORMALIZATION if len(alias) > 1),
                key=len,
                reverse=True,
            )
            alternatives = "|".join(re.escape(alias) for alias in aliases)
            cls._extraction_pattern = re.compile(
                rf"(?<![A-Za-z0-9])(?:{alternatives})(?![A-Za-z0-9])",
                re.IGNORECASE,
            )

        matches = cls._extraction_pattern.finditer(text)
        return cls.normalize_skill_list([match.group(0) for match in matches])
    
    # 同义词映射（同一技能的不同称呼）
    SYNONYM_MAPPING = {
        "K8s": "Kubernetes",
        "ES": "Elasticsearch",
        "ELK": "Elasticsearch",
        "sklearn": "Scikit-learn",
        "tf": "TensorFlow",
        "torch": "PyTorch",
    }
    
    @classmethod
    def normalize_skill_name(cls, skill_name: str) -> str:
        """
        标准化单个技能名称
        
        Args:
            skill_name: 原始技能名称
            
        Returns:
            str: 标准化后的技能名称
        """
        if not skill_name or not isinstance(skill_name, str):
            return ""
        
        # 1. 去除首尾空格
        cleaned = skill_name.strip()
        if not cleaned:
            return ""
        
        # 2. 移除多余内部空格和特殊字符
        cleaned = re.sub(r'\s+', ' ', cleaned)
        cleaned = cleaned.replace('\u2010', '-')  # 统一连字符
        cleaned = cleaned.replace('\u2013', '-')
        cleaned = cleaned.replace('\u2014', '-')
        
        # 3. 检查变体映射
        for pattern, replacement in cls.VARIANT_MAPPING.items():
            if re.match(pattern, cleaned, re.IGNORECASE):
                cleaned = replacement
                break
        
        # 4. 检查同义词映射
        if cleaned in cls.SYNONYM_MAPPING:
            cleaned = cls.SYNONYM_MAPPING[cleaned]
        
        # 5. 大小写规范化
        lower_name = cleaned.lower()
        if lower_name in cls.CASE_NORMALIZATION:
            cleaned = cls.CASE_NORMALIZATION[lower_name]
        
        # 6. 首字母大写处理（对于未在映射表中的技能）
        elif cleaned.islower() and len(cleaned) > 2:
            # 检查是否为复合词（包含-、/、空格）
            if any(sep in cleaned for sep in ['-', '/', ' ']):
                parts = re.split(r'([-/\s])', cleaned)
                cleaned = ''.join(
                    part.capitalize() if part.isalpha() else part 
                    for part in parts
                )
        
        return cleaned.strip()
    
    @classmethod
    def normalize_skill_list(cls, skills: List[str]) -> List[str]:
        """
        标准化技能列表（去重+排序）
        
        Args:
            skills: 原始技能列表
            
        Returns:
            List[str]: 标准化后的去重技能列表
        """
        if not skills:
            return []
        
        # 标准化每个技能
        normalized = []
        for skill in skills:
            if isinstance(skill, str):
                norm = cls.normalize_skill_name(skill)
                if norm:  # 过滤空字符串
                    normalized.append(norm)
            elif isinstance(skill, (list, tuple)):
                # 处理嵌套列表
                for sub_skill in skill:
                    if isinstance(sub_skill, str):
                        norm = cls.normalize_skill_name(sub_skill)
                        if norm:
                            normalized.append(norm)
        
        # 去重并保持顺序
        seen = set()
        unique_skills = []
        for skill in normalized:
            if skill.lower() not in seen:
                seen.add(skill.lower())
                unique_skills.append(skill)
        
        # 排序（Python/Java等核心语言优先）
        return cls._sort_skills(unique_skills)
    
    @classmethod
    def _sort_skills(cls, skills: List[str]) -> List[str]:
        """
        智能排序技能列表
        
        优先级：编程语言 > AI框架 > 数据库 > 其他
        """
        priority_categories = {
            "编程语言": ["Python", "Java", "C++", "JavaScript", "TypeScript", "Go", "Rust", "SQL"],
            "AI框架": ["TensorFlow", "PyTorch", "LangChain", "LangGraph", "Spring-AI"],
            "数据库": ["MySQL", "Redis", "MongoDB", "ES", "PostgreSQL"],
        }
        
        def get_priority(skill: str) -> int:
            for cat_skills in priority_categories.values():
                if skill in cat_skills:
                    return list(priority_categories.keys()).index(
                        [k for k, v in priority_categories.items() if skill in v][0]
                    )
            return 999
        
        return sorted(skills, key=lambda x: (get_priority(x), x.lower()))
    
    @classmethod
    def add_custom_mapping(cls, original: str, normalized: str):
        """添加自定义技能映射"""
        cls.CASE_NORMALIZATION[original.lower()] = normalized
        cls._extraction_pattern = None
        logger.info(f"添加自定义技能映射: '{original}' -> '{normalized}'")
    
    @classmethod
    def load_mappings_from_file(cls, filepath: str):
        """从JSON文件加载额外的技能映射"""
        try:
            with open(filepath, 'r', encoding='utf-8') as f:
                mappings = json.load(f)
            if not isinstance(mappings, dict):
                raise ValueError("技能映射文件顶层必须是JSON对象")
            cls.CASE_NORMALIZATION.update({
                str(original).strip().lower(): str(normalized).strip()
                for original, normalized in mappings.items()
                if str(original).strip() and str(normalized).strip()
            })
            cls._extraction_pattern = None
            logger.info(f"从文件加载 {len(mappings)} 条技能映射")
        except Exception as e:
            logger.error(f"加载技能映射文件失败: {e}")


# ==================== 核心清洗器 ====================

class DataCleaner:
    """
    招聘数据清洗器
    
    支持功能：
    - 通用文本清洗（空格、特殊字符、空值统一）
    - 技能名称标准化
    - 结构化字段解析（薪资、经验、学历）
    - 日期格式标准化
    - 招聘记录去重
    - 批量数据清洗
    - 清洗统计报告
    """
    
    def __init__(self, config: Optional[CleaningConfig] = None):
        """
        初始化清洗器
        
        Args:
            config: 清洗配置，默认使用全部清洗功能
        """
        self.config = config or CleaningConfig()
        self.stats = CleaningStats()
        self.skill_normalizer = SkillNormalizer()
        
        # 去重记录缓存
        self._seen_records: Set[str] = set()
        
        # 日志级别设置
        logger.setLevel(getattr(logging, self.config.log_level))

    def _record_error(self, detail: Dict[str, Any]) -> None:
        """Count every malformed record while bounding retained previews."""
        self.stats.error_count += 1
        if len(self.stats.error_records) < MAX_ERROR_RECORDS:
            self.stats.error_records.append(detail)
    
    # ==================== 模块1：通用文本清洗 ====================
    
    @staticmethod
    def clean_text(value: Any) -> Optional[str]:
        """
        通用文本清洗
        
        处理规则：
        1. 去除首尾空格
        2. 去除中间多余空格
        3. 去除换行符、制表符
        4. 剔除不可见特殊字符
        5. 统一空值表示
        
        Args:
            value: 原始值
            
        Returns:
            Optional[str]: 清洗后的文本，无效值返回None
        """
        # 处理None
        if value is None:
            return None
        
        # 转为字符串
        if not isinstance(value, str):
            value = str(value)
        
        # 去除首尾空格
        cleaned = value.strip()
        
        # 统一空值表示
        if cleaned in ["", "-", "--", "---", "无", "不限", "null", "NULL", "None", "N/A", "n/a", "NA", "nan"]:
            return None
        
        # 去除不可见字符（保留中文、英文、数字、常用标点）
        cleaned = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]', '', cleaned)
        
        # 去除换行符和制表符
        cleaned = cleaned.replace('\n', ' ').replace('\r', ' ').replace('\t', ' ')
        
        # 去除中间多余空格
        cleaned = re.sub(r'\s+', ' ', cleaned)
        
        # 去除首尾空格（再次）
        cleaned = cleaned.strip()
        
        return cleaned if cleaned else None
    
    @staticmethod
    def normalize_date(date_str: Any) -> Optional[str]:
        """
        日期格式标准化
        
        支持格式：
        - yyyy/mm/dd → yyyy-mm-dd
        - yyyy.mm.dd → yyyy-mm-dd
        - yyyy年mm月dd日 → yyyy-mm-dd
        - yyyymmdd → yyyy-mm-dd
        
        Args:
            date_str: 原始日期字符串
            
        Returns:
            Optional[str]: 标准化日期字符串(yyyy-mm-dd)，无效返回None
        """
        if date_str is None:
            return None

        if isinstance(date_str, (datetime, date)):
            return date_str.strftime('%Y-%m-%d')
        
        date_str = str(date_str).strip()
        
        # 空值处理
        if date_str in ["", "-", "null", "NULL", "None", "N/A", "无"]:
            return None
        
        # 尝试多种日期格式
        patterns = [
            (r'^(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})$', '%Y-%m-%d'),  # yyyy-mm-dd
            (r'^(\d{4})年(\d{1,2})月(\d{1,2})日$', '%Y-%m-%d'),       # yyyy年mm月dd日
            (r'^(\d{4})(\d{2})(\d{2})$', '%Y-%m-%d'),                  # yyyymmdd
            (r'^(\d{1,2})[-/.](\d{1,2})[-/.](\d{4})$', '%m/%d/%Y'),  # mm/dd/yyyy
        ]
        
        for pattern, fmt in patterns:
            match = re.match(pattern, date_str)
            if match:
                try:
                    if fmt == '%Y-%m-%d':
                        year, month, day = match.groups()
                    else:
                        month, day, year = match.groups()
                    # Constructing a date is important here: formatting the
                    # captured integers directly allowed impossible values
                    # such as 2026-02-31 into graph properties.
                    parsed = date(int(year), int(month), int(day))
                    return parsed.strftime('%Y-%m-%d')
                except (ValueError, OverflowError):
                    continue
        
        # 尝试使用dateutil解析（如果可用）
        try:
            from dateutil import parser
            parsed = parser.parse(date_str, fuzzy=True)
            return parsed.strftime('%Y-%m-%d')
        except:
            pass
        
        logger.warning(f"无法解析日期格式: {date_str}")
        return None
    
    # ==================== 模块2：技能名称标准化 ====================
    
    def clean_skills(self, skills: Any) -> List[str]:
        """
        技能名称标准化
        
        Args:
            skills: 技能列表（支持list/str/None）
            
        Returns:
            List[str]: 标准化后的去重技能列表
        """
        if skills is None:
            return []
        
        # 如果是字符串，尝试分割
        if isinstance(skills, str):
            skills = skills.strip()
            if not skills or skills in ["-", "无", "不限"]:
                return []
            # Whitespace and slash are both valid inside technology names
            # (Spring AI, SQL Server, CI/CD). Split slash only when every
            # component is itself a known standalone skill, such as
            # Python/Java.
            coarse_parts = re.split(r'[,，;；、|&]+', skills)
            split_skills = []
            for part in coarse_parts:
                slash_parts = [item.strip() for item in part.split('/')]
                known_parts = all(
                    item and (
                        item.lower() in self.skill_normalizer.CASE_NORMALIZATION or
                        any(re.fullmatch(pattern, item, re.IGNORECASE)
                            for pattern in self.skill_normalizer.VARIANT_MAPPING)
                    )
                    for item in slash_parts
                )
                if len(slash_parts) > 1 and known_parts:
                    split_skills.extend(slash_parts)
                else:
                    split_skills.append(part.strip())
            skills = split_skills
        
        # 确保是列表
        if isinstance(skills, (tuple, set)):
            skills = list(skills)
        if not isinstance(skills, list):
            return []
        
        # 清洗每个技能名称
        cleaned_skills = []
        for skill in skills:
            cleaned = self.clean_text(skill)
            if cleaned:
                cleaned_skills.append(cleaned)
        
        # 标准化并去重
        normalized = self.skill_normalizer.normalize_skill_list(cleaned_skills)
        
        self.stats.skill_normalized += len(cleaned_skills) - len(normalized)
        
        return normalized

    def extract_skills_from_text(self, text: Any) -> List[str]:
        """从自由文本提取标准技能。"""
        skills = self.skill_normalizer.extract_from_text(text)
        self.stats.skill_normalized += len(skills)
        return skills
    
    # ==================== 模块3：结构化字段解析 ====================
    
    @staticmethod
    def parse_salary(value: Any) -> Optional[int]:
        """
        薪资字段解析
        
        Args:
            value: 原始薪资值（字符串或数字）
            
        Returns:
            Optional[int]: 解析后的整数薪资，无效返回None
        """
        if value is None:
            return None
        
        if isinstance(value, bool):
            return None
        if isinstance(value, (int, float)):
            number = float(value)
            return int(number) if math.isfinite(number) and number >= 0 else None
        
        if isinstance(value, str):
            cleaned = value.strip().lower().replace(',', '')
            match = re.search(r'-?\d+(?:\.\d+)?', cleaned)
            if not match:
                return None
            try:
                number = float(match.group(0))
                if not math.isfinite(number) or number < 0:
                    return None
                if re.search(r'(?:万|w)(?:\b|元|/|$)', cleaned):
                    number *= 10000
                elif re.search(r'k(?:\b|元|/|$)', cleaned):
                    number *= 1000
                elif re.search(r'(?:千)(?:\b|元|/|$)', cleaned):
                    number *= 1000
                return int(number)
            except (ValueError, OverflowError):
                return None
        
        return None
    
    @staticmethod
    def parse_experience(exp_text: Any) -> Tuple[Optional[str], Optional[float]]:
        """
        工作经验解析
        
        解析规则：
        - "5年及以上" → (原文本, 5.0)
        - "3-5年" → (原文本, 3.0)
        - "1年以内" → (原文本, 0.0)
        - "不限" → (原文本, 0.0)
        - "应届生" → (原文本, 0.0)
        
        Args:
            exp_text: 原始经验要求文本
            
        Returns:
            Tuple[Optional[str], Optional[float]]: (清洗后文本, 最低经验年数)
        """
        if exp_text is None or (
            isinstance(exp_text, float) and not math.isfinite(exp_text)
        ):
            return None, None
        
        exp_str = str(exp_text).strip()
        
        # 空值/无经验要求
        if exp_str in ["", "-", "nan", "null", "None"]:
            return None, None
        if exp_str in ["无", "不限", "应届生", "应届毕业生", "在校/应届生"]:
            return exp_str if exp_str not in ["", "-"] else None, 0.0
        
        # 尝试提取数值
        # 模式1: "X年及以上"、"X年以上"、"至少X年"
        match = re.search(r'(\d+\.?\d*)\s*年\s*(以[上外]|及以上|以上)', exp_str)
        if match:
            return exp_str, float(match.group(1))
        
        # 模式2: "X-Y年"、"X年至Y年"
        match = re.search(r'(\d+\.?\d*)\s*[-~至到]\s*(\d+\.?\d*)\s*年', exp_str)
        if match:
            return exp_str, float(match.group(1))
        
        # 模式3: "X年以内"、"X年以下"
        match = re.search(r'(\d+\.?\d*)\s*年\s*(以[内下]|以下|以内)', exp_str)
        if match:
            return exp_str, 0.0
        
        # 模式4: "1年以下"、"无需经验"
        if re.search(r'(无需|无经验|1年以下)', exp_str):
            return exp_str, 0.0
        
        # 模式5: 纯数字
        match = re.search(r'^(\d+\.?\d*)$', exp_str)
        if match:
            return exp_str, float(match.group(1))
        
        # 无法解析，保留原文本
        logger.debug(f"无法解析经验要求: {exp_str}")
        return exp_str, None
    
    @staticmethod
    def normalize_education(edu_text: Any) -> Optional[str]:
        """
        学历字段归一化
        
        Args:
            edu_text: 原始学历要求文本
            
        Returns:
            Optional[str]: 归一化后的学历文本
        """
        if edu_text is None or (
            isinstance(edu_text, float) and not math.isfinite(edu_text)
        ):
            return None
        
        edu_str = str(edu_text).strip()
        
        # 空值处理
        if edu_str in ["nan", "null", "None"]:
            return None
        if edu_str in ["", "-", "无", "不限", "学历不限"]:
            return "不限"
        
        # 归一化映射
        edu_mapping = {
            "高中": "高中",
            "中专": "中专",
            "中技": "中专",
            "大专": "大专",
            "专科": "大专",
            "本科": "本科",
            "学士": "本科",
            "硕士": "硕士",
            "硕士研究生": "硕士",
            "博士": "博士",
            "博士研究生": "博士",
            "本科及以上": "本科以上",
            "本科以上": "本科以上",
            "硕士及以上": "硕士以上",
            "硕士以上": "硕士以上",
        }
        
        # 模糊匹配
        for key, value in edu_mapping.items():
            if key in edu_str:
                return value
        
        return edu_str
    
    # ==================== 模块4：招聘记录去重 ====================
    
    def _generate_record_key(self, record: Dict[str, Any]) -> str:
        """
        生成记录唯一标识（用于去重）
        
        去重依据：企业名称 + 岗位名称 + 发布日期
        
        Args:
            record: 招聘记录字典
            
        Returns:
            str: 记录的唯一哈希标识
        """
        company = self.clean_text(record.get("company_name", "")) or ""
        job_name = self.clean_text(record.get("job_name", "")) or ""
        publish_date = self.normalize_date(record.get("publish_date", "")) or ""
        
        # 标准化组合键
        key_parts = [
            company.lower().strip(),
            job_name.lower().strip(),
            publish_date
        ]
        
        key_str = "||".join(key_parts)
        return hashlib.md5(key_str.encode('utf-8')).hexdigest()
    
    def is_duplicate(self, record: Dict[str, Any]) -> bool:
        """
        判断记录是否重复
        
        Args:
            record: 招聘记录
            
        Returns:
            bool: True表示重复
        """
        record_key = self._generate_record_key(record)
        if record_key in self._seen_records:
            return True
        self._seen_records.add(record_key)
        return False

    @staticmethod
    def ensure_job_identity(record: Dict[str, Any]) -> Dict[str, Any]:
        """为每条招聘信息生成稳定且可重建的内部标识。

        ``job_name`` 继续作为展示标题；``job_key`` 用于图中的唯一
        ``Job.name``，避免不同公司/年份的同名岗位被错误合并。
        """
        if not isinstance(record, dict):
            return record
        title = str(record.get("job_name") or "").strip()
        if not title:
            return record
        if record.get("job_id") and record.get("job_key"):
            return record

        identity_fields = (
            record.get("company_name"), title, record.get("publish_date"),
            record.get("publish_year"),
            record.get("city"), record.get("district"), record.get("data_source"),
        )
        payload = "\x1f".join(str(value or "").strip() for value in identity_fields)
        job_id = "J" + hashlib.sha256(payload.encode("utf-8")).hexdigest()[:20]
        record["job_id"] = job_id
        record["job_key"] = f"{title}::{job_id}"
        return record
    
    # ==================== 核心清洗方法 ====================
    
    def clean_single_record(self, record: Dict[str, Any]) -> Dict[str, Any]:
        """
        清洗单条招聘记录
        
        Args:
            record: 原始招聘记录字典
            
        Returns:
            Dict[str, Any]: 清洗后的记录
        """
        cleaned = {}
        
        # 定义字段清洗规则
        text_fields = [
            "ai_keyword", "company_name", "job_name", "city", "district",
            "job_desc", "job_category", "primary_class", "company_location",
            "work_address", "data_source"
        ]
        
        # 1. 通用文本清洗
        for field in text_fields:
            if field in record:
                cleaned[field] = self.clean_text(record[field])
                if record.get(field) and not cleaned[field]:
                    self.stats.null_value_replaced += 1
        
        # 2. 薪资解析
        if self.config.parse_salary:
            for salary_field in ["min_salary", "max_salary"]:
                if salary_field in record:
                    cleaned[salary_field] = self.parse_salary(record[salary_field])
                    if cleaned[salary_field] is not None:
                        self.stats.salary_parsed += 1
        
        # 3. 经验解析
        if self.config.parse_experience:
            exp_require = record.get("exp_require")
            if exp_require is not None:
                cleaned_exp_text, exp_min_year = self.parse_experience(exp_require)
                cleaned["exp_require"] = cleaned_exp_text
                cleaned["exp_min_year"] = exp_min_year
                if exp_min_year is not None:
                    self.stats.experience_parsed += 1
        
        # 4. 学历归一化
        if self.config.normalize_education:
            edu_require = record.get("edu_require")
            if edu_require is not None:
                cleaned["edu_require"] = self.normalize_education(edu_require)
        
        # 5. 日期标准化
        if self.config.standardize_dates:
            for date_field in ["publish_date", "end_date"]:
                if date_field in record:
                    cleaned[date_field] = self.normalize_date(record[date_field])
                    if cleaned[date_field] is not None:
                        self.stats.date_normalized += 1
        
        # 6. 年份字段
        for year_field in ["publish_year", "end_year"]:
            if year_field in record and record[year_field] is not None:
                try:
                    cleaned[year_field] = int(float(record[year_field]))
                except (ValueError, TypeError, OverflowError):
                    cleaned[year_field] = None
            else:
                cleaned[year_field] = None
        
        # 7. 招聘人数
        if "recruit_num" in record:
            try:
                value = float(record["recruit_num"])
                cleaned["recruit_num"] = (
                    int(value) if math.isfinite(value) and value >= 0 else None
                )
            except (ValueError, TypeError, OverflowError):
                cleaned["recruit_num"] = None
        
        # 8. 技能清洗
        if "skills" in record:
            cleaned["skills"] = self.clean_skills(record["skills"])
        elif self.config.extract_skills_from_desc and record.get("job_desc"):
            cleaned["skills"] = self.extract_skills_from_text(record["job_desc"])
        
        # 9. 薪资合理性检查
        if "min_salary" in cleaned and "max_salary" in cleaned:
            if cleaned["min_salary"] and cleaned["max_salary"]:
                if cleaned["min_salary"] > cleaned["max_salary"]:
                    logger.warning(
                        f"薪资异常: min={cleaned['min_salary']} > max={cleaned['max_salary']}, "
                        f"岗位={cleaned.get('job_name', 'unknown')}"
                    )
                    # 交换修复
                    cleaned["min_salary"], cleaned["max_salary"] = \
                        cleaned["max_salary"], cleaned["min_salary"]

        self.ensure_job_identity(cleaned)
        
        return cleaned
    
    def clean_batch(self, records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        批量清洗招聘记录
        
        Args:
            records: 原始招聘记录列表
            
        Returns:
            List[Dict[str, Any]]: 清洗后的记录列表
        """
        return list(self.iter_clean(records))

    def iter_clean(self, records: Iterable[Dict[str, Any]]) -> Iterator[Dict[str, Any]]:
        """Clean records lazily while preserving deduplication state.

        This is the constant-memory counterpart of :meth:`clean_batch`. A
        single iterator must span all chunks belonging to one logical input
        set; invoking ``clean_batch`` separately for each chunk would reset
        the duplicate index and cleaning statistics.
        """
        self.stats = CleaningStats()
        self._seen_records.clear()

        for i, record in enumerate(records):
            self.stats.total_records += 1
            try:
                # 清洗单条记录
                cleaned = self.clean_single_record(record)

                # A posting without a title cannot produce a Job node. Keeping
                # it would still create company/location/skill nodes that no
                # relationship can reach, and blank-title rows also collapse
                # together under the duplicate key.
                if not cleaned.get("job_name"):
                    self._record_error({
                        "index": i,
                        "error": "缺少岗位名称",
                        "record_preview": str(record)[:200],
                    })
                    continue
                
                # 去重检查
                if self.config.remove_duplicates:
                    if self.is_duplicate(cleaned):
                        self.stats.duplicate_removed += 1
                        continue
                
                self.stats.cleaned_records += 1
                yield cleaned
                
            except Exception as e:
                logger.error(f"清洗第{i+1}条记录失败: {e}")
                self._record_error({
                    "index": i,
                    "error": str(e),
                    "record_preview": str(record)[:200]
                })
        
        logger.info(f"清洗完成: 总数={self.stats.total_records}, "
                   f"有效={self.stats.cleaned_records}, "
                   f"去重={self.stats.duplicate_removed}, "
                   f"错误={self.stats.error_count}")
    
    def get_stats(self) -> Dict[str, Any]:
        """获取清洗统计信息"""
        return self.stats.to_dict()
    
    def print_stats(self):
        """打印清洗统计报告"""
        stats = self.get_stats()
        print("\n" + "=" * 60)
        print("📊 数据清洗统计报告")
        print("=" * 60)
        print(f"总记录数: {stats['total_records']}")
        print(f"有效记录: {stats['cleaned_records']}")
        print(f"去重记录: {stats['duplicate_removed']}")
        print(f"空值替换: {stats['null_value_replaced']}")
        print(f"日期标准化: {stats['date_normalized']}")
        print(f"技能标准化: {stats['skill_normalized']}")
        print(f"薪资解析: {stats['salary_parsed']}")
        print(f"经验解析: {stats['experience_parsed']}")
        print(f"错误记录: {stats['error_count']}")
        print("-" * 60)


# ==================== CSV文件处理器 ====================

class CSVDataLoader:
    """
    CSV数据加载器
    支持批量加载多个CSV文件并合并
    """

    # Canonical field names isolate the rest of the pipeline from source-specific
    # CSV headers. Add aliases here when integrating a new data provider.
    FIELD_ALIASES = {
        "人工智能关键词": "ai_keyword", "企业名称": "company_name",
        "招聘岗位": "job_name", "工作城市": "city", "工作区域": "district",
        "最低月薪": "min_salary", "最高月薪": "max_salary",
        "职位描述": "job_desc", "学历要求": "edu_require", "要求经验": "exp_require",
        "招聘人数": "recruit_num", "招聘类别": "job_category",
        "初级分类": "primary_class", "公司地点": "company_location",
        "工作地点": "work_address", "招聘发布日期": "publish_date",
        "招聘结束日期": "end_date", "招聘发布年份": "publish_year",
        "招聘结束年份": "end_year", "来源": "data_source",
    }

    @classmethod
    def normalize_row(cls, row: Dict[str, Any]) -> Dict[str, Any]:
        """Translate provider headers and remove an optional UTF-8 BOM."""
        normalized = {}
        for raw_key, value in row.items():
            # DictReader uses ``None`` for surplus columns and an empty key for
            # a trailing comma in the header (present in the 2020 source).
            # Neither is a real field and retaining it bloats every raw row.
            if raw_key is None:
                continue
            key = (raw_key or "").lstrip("\ufeff").strip()
            if not key:
                continue
            normalized[cls.FIELD_ALIASES.get(key, key)] = value
        return normalized

    @staticmethod
    def detect_encoding(filepath: str,
                        candidates: Iterable[str] = (
                            'utf-8', 'gbk', 'gb2312', 'gb18030', 'latin-1'
                        )) -> str:
        """Find the first encoding that can decode the complete file.

        Validation is incremental, so even multi-gigabyte CSVs use constant
        memory. Scanning before yielding is necessary: restarting after a late
        decode error would otherwise duplicate rows already consumed by a
        streaming caller.
        """
        import codecs

        attempted = []
        for encoding in dict.fromkeys(candidates):
            attempted.append(encoding)
            try:
                decoder = codecs.getincrementaldecoder(encoding)(errors='strict')
                with open(filepath, 'rb') as stream:
                    while True:
                        chunk = stream.read(1024 * 1024)
                        if not chunk:
                            break
                        decoder.decode(chunk, final=False)
                    decoder.decode(b'', final=True)
                return encoding
            except (UnicodeDecodeError, LookupError):
                continue
        raise UnicodeDecodeError(
            "unknown", b"", 0, 1,
            f"无法使用候选编码解码 {filepath}: {', '.join(attempted)}",
        )
    
    @staticmethod
    def iter_csv(filepath: str, encoding: Optional[str] = None) -> Iterator[Dict[str, Any]]:
        """Yield normalized CSV rows without materializing the source file.

        When no encoding is supplied, the complete source is validated
        incrementally against the project's supported fallback encodings
        before the first row is yielded.
        """
        import csv

        resolved_encoding = encoding or CSVDataLoader.detect_encoding(filepath)
        with open(filepath, 'r', encoding=resolved_encoding, newline='') as f:
            reader = csv.DictReader(f)
            for row in reader:
                yield CSVDataLoader.normalize_row(dict(row))

    @staticmethod
    def load_csv(filepath: str, encoding: str = 'utf-8') -> List[Dict[str, Any]]:
        """
        加载单个CSV文件
        
        Args:
            filepath: CSV文件路径
            encoding: 文件编码
            
        Returns:
            List[Dict]: 记录列表
        """
        resolved_encoding = CSVDataLoader.detect_encoding(
            filepath,
            (encoding, 'gbk', 'gb2312', 'gb18030', 'latin-1'),
        )
        records = list(CSVDataLoader.iter_csv(
            filepath, encoding=resolved_encoding
        ))
        logger.info(
            f"加载文件 {filepath} (编码:{resolved_encoding}): {len(records)} 条记录"
        )
        
        return records

    @staticmethod
    def iter_multiple_csv(filepaths: Iterable[str],
                          encoding: Optional[str] = None) -> Iterator[Dict[str, Any]]:
        """Yield rows from multiple CSV files in caller-provided order."""
        for filepath in filepaths:
            yield from CSVDataLoader.iter_csv(filepath, encoding=encoding)
    
    @staticmethod
    def load_multiple_csv(filepaths: List[str]) -> List[Dict[str, Any]]:
        """
        加载多个CSV文件并合并
        
        Args:
            filepaths: CSV文件路径列表
            
        Returns:
            List[Dict]: 合并后的记录列表
        """
        all_records = []
        for filepath in filepaths:
            records = CSVDataLoader.load_csv(filepath)
            all_records.extend(records)
        
        logger.info(f"共加载 {len(filepaths)} 个文件，合计 {len(all_records)} 条记录")
        return all_records
    
    @staticmethod
    def save_to_json(records: List[Dict[str, Any]], output_path: str, indent: Optional[int] = None):
        """原子保存JSON，避免中断时损坏上一份有效产物。"""
        output = str(output_path)
        Path(output).parent.mkdir(parents=True, exist_ok=True)
        temp_path = f"{output}.tmp"
        try:
            with open(temp_path, 'w', encoding='utf-8') as f:
                json.dump(
                    records, f, ensure_ascii=False, indent=indent,
                    separators=None if indent else (",", ":"),
                )
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp_path, output)
        except Exception:
            try:
                if os.path.exists(temp_path):
                    os.unlink(temp_path)
            except OSError:
                pass
            raise
        logger.info(f"保存 {len(records)} 条记录到 {output_path}")

    @staticmethod
    def load_json(filepath: str) -> List[Dict[str, Any]]:
        """加载管道生成的JSON记录。"""
        with open(filepath, 'r', encoding='utf-8') as f:
            records = json.load(f)
        if not isinstance(records, list):
            raise ValueError(f"JSON产物必须是记录列表: {filepath}")
        logger.info(f"加载已有产物 {filepath}: {len(records)} 条记录")
        return records
    
    @staticmethod
    def save_to_csv(records: List[Dict[str, Any]], output_path: str):
        """保存清洗结果到CSV文件"""
        import csv
        
        if not records:
            logger.warning("无记录可保存")
            return
        
        # 获取所有字段名
        fieldnames = list(records[0].keys())
        
        with open(output_path, 'w', encoding='utf-8', newline='') as f:
            writer = csv.DictWriter(f, fieldnames=fieldnames)
            writer.writeheader()
            
            for record in records:
                # 处理列表类型字段（如skills）
                row = {}
                for key, value in record.items():
                    if isinstance(value, list):
                        row[key] = '|'.join(str(v) for v in value)
                    else:
                        row[key] = value
                writer.writerow(row)
        
        logger.info(f"保存 {len(records)} 条记录到 {output_path}")


# ==================== 主清洗管道 ====================

class CleaningPipeline:
    """
    数据清洗管道
    整合数据加载、清洗、验证、输出全流程
    """
    
    def __init__(self, config: Optional[CleaningConfig] = None):
        self.config = config or CleaningConfig()
        self.cleaner = DataCleaner(self.config)
        self.loader = CSVDataLoader()
    
    def run(self, input_files: List[str], output_path: Optional[str] = None) -> List[Dict[str, Any]]:
        """
        执行完整清洗管道
        
        Args:
            input_files: 输入CSV文件路径列表
            output_path: 输出JSON文件路径（可选）
            
        Returns:
            List[Dict]: 清洗后的记录列表
        """
        logger.info("=" * 50)
        logger.info("开始数据清洗管道")
        logger.info("=" * 50)
        
        # 1. 加载数据
        logger.info(f"加载 {len(input_files)} 个CSV文件...")
        raw_records = self.loader.load_multiple_csv(input_files)
        logger.info(f"加载完成: {len(raw_records)} 条原始记录")
        
        # 2. 数据清洗
        logger.info("开始数据清洗...")
        cleaned_records = self.cleaner.clean_batch(raw_records)
        
        # 3. 打印统计
        self.cleaner.print_stats()
        
        # 4. 保存结果
        if output_path:
            self.loader.save_to_json(cleaned_records, output_path)
        
        return cleaned_records


# ==================== 便捷函数 ====================

def clean_skills_only(skills: List[str]) -> List[str]:
    """
    仅清洗技能列表（便捷函数）
    
    Args:
        skills: 原始技能列表
        
    Returns:
        List[str]: 标准化后的去重技能列表
    """
    cleaner = DataCleaner()
    return cleaner.clean_skills(skills)


def clean_single_job_record(record: Dict[str, Any]) -> Dict[str, Any]:
    """
    清洗单条招聘记录（便捷函数）
    
    Args:
        record: 原始招聘记录
        
    Returns:
        Dict: 清洗后的记录
    """
    cleaner = DataCleaner()
    return cleaner.clean_single_record(record)


def batch_clean_records(records: List[Dict[str, Any]], 
                        remove_duplicates: bool = True) -> List[Dict[str, Any]]:
    """
    批量清洗招聘记录（便捷函数）
    
    Args:
        records: 原始记录列表
        remove_duplicates: 是否去重
        
    Returns:
        List[Dict]: 清洗后的记录列表
    """
    config = CleaningConfig(remove_duplicates=remove_duplicates)
    cleaner = DataCleaner(config)
    return cleaner.clean_batch(records)


# ==================== 使用示例与测试 ====================

if __name__ == "__main__":
    # ===== 示例1：技能清洗 =====
    print("=" * 60)
    print("示例1：技能名称标准化")
    print("=" * 60)
    
    raw_skills = ["Python", "python", "PYTHON", "Spring‑AI ", " Langchain", 
                  "LangGraph ", "MySQL ", "mysql", "T‑ts", "SQL", "sql"]
    
    cleaned_skills = clean_skills_only(raw_skills)
    print(f"原始技能: {raw_skills}")
    print(f"清洗后: {cleaned_skills}")
    
    # ===== 示例2：单条记录清洗 =====
    print("\n" + "=" * 60)
    print("示例2：单条招聘记录清洗")
    print("=" * 60)
    
    raw_record = {
        "ai_keyword": " 智能客服 ",
        "company_name": "阳光数智科技有限责任公司",
        "job_name": "Java开发工程师（智能客服方向）(J20877) ",
        "city": "北京",
        "district": " 通州区 ",
        "min_salary": "20000 ",
        "max_salary": "30000",
        "edu_require": "本科 ",
        "exp_require": "5年及以上 ",
        "publish_date": "2026/3/2",
        "end_date": "2026/3/2 ",
        "recruit_num": "9",
        "skills": ["Python", "python", "Spring‑AI ", "Java", "MySQL", "Redis"],
        "data_source": "平台2",
        "job_desc": "参与业务需求分析与系统设计，负责核心功能模块的编码实现与优化",
        "publish_year": "2026",
        "end_year": "2026"
    }
    
    cleaned_record = clean_single_job_record(raw_record)
    print("清洗后记录:")
    print(json.dumps(cleaned_record, ensure_ascii=False, indent=2))
    
    # ===== 示例3：批量清洗 =====
    print("\n" + "=" * 60)
    print("示例3：批量记录清洗（含去重）")
    print("=" * 60)
    
    test_records = [
        {
            "company_name": "阳光数智科技有限责任公司",
            "job_name": "Java开发工程师",
            "publish_date": "2026-03-02",
            "min_salary": "20000",
            "max_salary": "30000",
            "skills": ["Python", "Java"]
        },
        {
            "company_name": "阳光数智科技有限责任公司",
            "job_name": "Java开发工程师",
            "publish_date": "2026-03-02",  # 重复记录
            "min_salary": "20000",
            "max_salary": "30000",
            "skills": ["Python", "Java"]
        },
        {
            "company_name": "华为技术有限公司",
            "job_name": "算法工程师",
            "publish_date": "2026/3/5",
            "min_salary": "35000",
            "max_salary": "50000",
            "edu_require": "硕士",
            "exp_require": "3-5年",
            "skills": ["Python", "TensorFlow", "PyTorch"]
        },
        {
            "company_name": " 牧原肉食品有限公司 ",
            "job_name": "数据分析师",
            "publish_date": "2026.03.01",
            "min_salary": "8000",
            "max_salary": "15000",
            "edu_require": "本科以上",
            "exp_require": "1年以内",
            "skills": ["Python", "SQL", "pandas"]
        }
    ]
    
    cleaned_records = batch_clean_records(test_records, remove_duplicates=True)
    print(f"原始记录数: {len(test_records)}")
    print(f"清洗后记录数: {len(cleaned_records)}")
    print("\n所有清洗后记录:")
    for i, record in enumerate(cleaned_records, 1):
        print(f"\n记录{i}:")
        print(json.dumps(record, ensure_ascii=False, indent=2))
    
    # ===== 示例4：经验解析测试 =====
    print("\n" + "=" * 60)
    print("示例4：工作经验解析")
    print("=" * 60)
    
    test_experiences = [
        "5年及以上",
        "3-5年",
        "1年以内",
        "不限",
        "应届生",
        "3年以上",
        "1-3年",
        "无需经验"
    ]
    
    for exp in test_experiences:
        text, min_year = DataCleaner.parse_experience(exp)
        print(f"  '{exp}' → 文本: '{text}', 最低年限: {min_year}")
    
    # ===== 示例5：薪资解析测试 =====
    print("\n" + "=" * 60)
    print("示例5：薪资字段解析")
    print("=" * 60)
    
    test_salaries = ["20000", "20000 ", " 30000", "15k", "15K", None, "-", ""]
    for sal in test_salaries:
        parsed = DataCleaner.parse_salary(sal)
        print(f"  {repr(sal)} → {parsed}")
