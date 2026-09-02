"""
岗位能力知识图谱Schema定义模块
基于招聘数据构建AI岗位能力知识图谱的数据建模依据
定义7类核心实体、6组关系类型及其完整属性约束

Author: 知识图谱团队
Version: 3.0.0
"""

import json
import math
from typing import Dict, List, Tuple, Any, Optional, Union
from enum import Enum
from datetime import date, datetime
import re


# ==================== 枚举类型定义 ====================

class SkillLevel(str, Enum):
    """技能等级枚举"""
    BASIC = "基础"
    INTERMEDIATE = "进阶"
    ADVANCED = "高级"


class SkillType(str, Enum):
    """技能分类枚举"""
    PROGRAMMING_LANGUAGE = "编程语言"
    AI_FRAMEWORK = "AI框架"
    DATABASE = "数据库"
    MIDDLEWARE = "中间件"
    AI_ALGORITHM = "AI算法"
    BUSINESS_CAPABILITY = "业务能力"
    ENGINEERING_DEPLOYMENT = "工程部署"
    OTHER = "其他"


class JobCategory(str, Enum):
    """招聘类别枚举"""
    FULL_TIME = "全职"
    PART_TIME = "兼职"
    INTERNSHIP = "实习"
    UNLIMITED = "不限"


class EducationLevel(str, Enum):
    """学历等级枚举"""
    HIGH_SCHOOL = "高中"
    ASSOCIATE = "大专"
    BACHELOR = "本科"
    MASTER = "硕士"
    DOCTOR = "博士"
    BACHELOR_ABOVE = "本科以上"
    MASTER_ABOVE = "硕士以上"
    UNLIMITED = "不限"


# ==================== 数据验证工具类 ====================

class DataValidator:
    """数据类型验证工具类"""
    
    @staticmethod
    def validate_string(value: Any, field_name: str) -> Tuple[bool, Optional[str]]:
        """验证字符串类型"""
        if not isinstance(value, str):
            return False, f"'{field_name}' 应为字符串类型，实际为 {type(value).__name__}"
        if len(value.strip()) == 0:
            return False, f"'{field_name}' 不能为空字符串"
        return True, None
    
    @staticmethod
    def validate_integer(value: Any, field_name: str, min_val: Optional[int] = None, 
                         max_val: Optional[int] = None) -> Tuple[bool, Optional[str]]:
        """验证整数类型及范围"""
        if value is None:
            return True, None  # 允许空值
        if isinstance(value, bool) or not isinstance(value, int):
            return False, f"'{field_name}' 应为整数类型，实际为 {type(value).__name__}"
        if min_val is not None and value < min_val:
            return False, f"'{field_name}' 不能小于 {min_val}，当前值为 {value}"
        if max_val is not None and value > max_val:
            return False, f"'{field_name}' 不能大于 {max_val}，当前值为 {value}"
        return True, None
    
    @staticmethod
    def validate_float(value: Any, field_name: str, min_val: Optional[float] = None,
                       max_val: Optional[float] = None) -> Tuple[bool, Optional[str]]:
        """验证浮点数类型及范围"""
        if value is None:
            return True, None
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return False, f"'{field_name}' 应为数值类型，实际为 {type(value).__name__}"
        if not math.isfinite(value):
            return False, f"'{field_name}' 必须为有限数值"
        if min_val is not None and value < min_val:
            return False, f"'{field_name}' 不能小于 {min_val}，当前值为 {value}"
        if max_val is not None and value > max_val:
            return False, f"'{field_name}' 不能大于 {max_val}，当前值为 {value}"
        return True, None
    
    @staticmethod
    def validate_date(value: Any, field_name: str) -> Tuple[bool, Optional[str]]:
        """验证日期类型（支持字符串格式和date对象）"""
        if value is None:
            return True, None
        if isinstance(value, date):
            return True, None
        if isinstance(value, str):
            for date_format in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d"):
                try:
                    datetime.strptime(value, date_format)
                    return True, None
                except ValueError:
                    continue
            return False, f"'{field_name}' 日期格式不正确: {value}"
        return False, f"'{field_name}' 应为日期类型，实际为 {type(value).__name__}"
    
    @staticmethod
    def validate_boolean(value: Any, field_name: str) -> Tuple[bool, Optional[str]]:
        """验证布尔类型"""
        if not isinstance(value, bool):
            return False, f"'{field_name}' 应为布尔类型，实际为 {type(value).__name__}"
        return True, None


# ==================== Schema定义主类 ====================

class RecruitmentKnowledgeGraphSchema:
    """
    招聘岗位能力知识图谱Schema定义
    
    包含7类核心实体：
    1. Keyword - AI关键词
    2. Company - 企业
    3. Job - 招聘岗位（核心实体）
    4. WorkPlace - 工作地点
    5. Education - 学历条件
    6. Experience - 工作经验
    7. Skill - 技能（重点扩展实体）
    
    6组关系类型：
    1. RELEVANT_KEYWORD - 关键词-岗位关联
    2. RELEASE_JOB - 企业发布岗位
    3. WORK_AT - 岗位工作地点
    4. NEED_EDUCATION / NEED_EXPERIENCE - 招聘门槛
    5. REQUIRES - 岗位技能要求（核心关系）
    """
    
    def __init__(self):
        """初始化Schema定义"""
        self.validator = DataValidator()
        self.schema = self._build_schema()
        self._extend_integration_schema()
        self._build_entity_validators()

    def _extend_integration_schema(self) -> None:
        """Add the normalized-JD graph model while retaining the legacy schema."""

        def entity(label: str, description: str) -> Dict[str, Any]:
            return {
                "label": label,
                "description": description,
                "properties": {
                    "integration_key": {
                        "type": "string",
                        "required": True,
                        "unique": True,
                        "description": "统一图谱幂等标识",
                    },
                    "name": {
                        "type": "string",
                        "required": True,
                        "description": "规范化实体名称",
                    },
                },
                "primary_key": "integration_key",
                "indexes": ["integration_key", "name"],
            }

        entities = self.schema["entities"]
        entities.update(
            {
                "Domain": entity("技术领域", "岗位所属的技术或业务领域"),
                "Tool": entity("工具", "JD技能字典明确分类为工具的实体"),
                "Framework": entity("框架", "JD技能字典明确分类为框架的实体"),
                "Responsibility": entity("岗位职责", "JD解析得到的规范化职责"),
                "Scenario": entity("应用场景", "JD解析得到的规范化应用场景"),
                "DataSource": entity("数据来源", "招聘数据来源平台或数据集"),
                "JobPosting": entity("招聘记录", "保留单条JD版本与岗位之间的映射"),
                "Evidence": entity("来源证据", "可追溯至原始JD版本的证据节点"),
            }
        )
        for name in ("Job", "Skill"):
            properties = entities[name]["properties"]
            properties.setdefault(
                "integration_key",
                {"type": "string", "required": False, "unique": True},
            )
            properties.setdefault(
                "name",
                {"type": "string", "required": False},
            )

        def relation(label: str, source: str, target: str) -> Dict[str, Any]:
            return {
                "label": label,
                "description": label,
                "direction": "directed",
                "source": source,
                "target": target,
                "cardinality": "many_to_many",
                "properties": {
                    "confidence": {"type": "float", "required": False},
                    "evidence_ids": {"type": "list", "required": False},
                    "source_url": {"type": "string", "required": False},
                },
                "group": "统一岗位能力图谱关系",
            }

        self.schema["relations"].update(
            {
                "BELONGS_TO": relation("属于领域", "Job", "Domain"),
                "USES_TOOL": relation("使用工具", "Job", "Tool"),
                "USES_FRAMEWORK": relation("使用框架", "Job", "Framework"),
                "HAS_RESPONSIBILITY": relation("承担职责", "Job", "Responsibility"),
                "APPLIES_IN": relation("应用于场景", "Job", "Scenario"),
                "FROM_SOURCE": relation("来自数据源", "Job", "DataSource"),
                "INSTANCE_OF": relation("对应规范岗位", "JobPosting", "Job"),
                "SUPPORTED_BY": relation("由证据支持", "JobPosting", "Evidence"),
            }
        )
        self.schema["schema_version"] = "4.0.0"
    
    def _build_schema(self) -> Dict[str, Any]:
        """构建完整的Schema定义"""
        return {
            "schema_version": "3.0.0",
            "schema_name": "AI岗位招聘知识图谱Schema",
            "description": "基于招聘平台数据构建的AI岗位能力知识图谱，用于分析AI技术需求演变趋势",
            "domain": "人工智能岗位招聘分析",
            
            # ==================== 实体定义 ====================
            "entities": {
                "Keyword": {
                    "label": "AI关键词",
                    "description": "人工智能领域关键词，用于标识岗位所属AI赛道",
                    "properties": {
                        "keyword_id": {
                            "type": "string",
                            "required": True,
                            "unique": True,
                            "description": "关键词唯一标识",
                            "example": "K01",
                            "constraints": {"pattern": "^K\\d+$", "max_length": 20}
                        },
                        "ai_keyword": {
                            "type": "string",
                            "required": True,
                            "description": "人工智能关键词（核心值）",
                            "example": "智能客服、机器学习、神经网络、大数据分析、人机交互",
                            "constraints": {"max_length": 100}
                        }
                    },
                    "primary_key": "keyword_id",
                    "indexes": ["keyword_id", "ai_keyword"]
                },
                
                "Company": {
                    "label": "企业",
                    "description": "发布招聘岗位的企业信息",
                    "properties": {
                        "com_id": {
                            "type": "string",
                            "required": True,
                            "unique": True,
                            "description": "企业唯一标识",
                            "example": "C01",
                            "constraints": {"pattern": "^C\\d+$", "max_length": 20}
                        },
                        "company_name": {
                            "type": "string",
                            "required": True,
                            "description": "企业全称",
                            "example": "阳光数智科技有限责任公司、华为技术有限公司、牧原肉食品有限公司",
                            "constraints": {"max_length": 200}
                        },
                        "company_location": {
                            "type": "string",
                            "required": False,
                            "description": "公司注册/办公地点",
                            "example": "北京·通州区、香港油尖旺区港威大厦、高兴奇产业园",
                            "constraints": {"max_length": 300}
                        }
                    },
                    "primary_key": "com_id",
                    "indexes": ["com_id", "company_name"]
                },
                
                "Job": {
                    "label": "招聘岗位",
                    "description": "招聘岗位信息，图谱核心实体，连接企业、技能、地点等所有维度",
                    "properties": {
                        "job_id": {
                            "type": "string",
                            "required": True,
                            "unique": True,
                            "description": "岗位唯一编号",
                            "example": "J01",
                            "constraints": {"pattern": "^J\\d+$", "max_length": 20}
                        },
                        "job_name": {
                            "type": "string",
                            "required": True,
                            "description": "招聘岗位全称",
                            "example": "Java开发工程师（智能客服方向）、高级算法工程师、行情分析师",
                            "constraints": {"max_length": 200}
                        },
                        "job_category": {
                            "type": "string",
                            "required": False,
                            "description": "招聘类别",
                            "example": "计算机服务(系统、数据服务、维修)、全职、不限",
                            "constraints": {"max_length": 100}
                        },
                        "primary_class": {
                            "type": "string",
                            "required": False,
                            "description": "初级分类",
                            "example": "java、算法工程师、-（无）",
                            "constraints": {"max_length": 100}
                        },
                        "min_salary": {
                            "type": "integer",
                            "required": False,
                            "description": "最低月薪（单位：元）",
                            "example": 20000,
                            "constraints": {"min": 0}
                        },
                        "max_salary": {
                            "type": "integer",
                            "required": False,
                            "description": "最高月薪（单位：元）",
                            "example": 30000,
                            "constraints": {"min": 0}
                        },
                        "recruit_num": {
                            "type": "integer",
                            "required": False,
                            "nullable": True,
                            "description": "招聘人数（可为空）",
                            "example": 9,
                            "constraints": {"min": 0}
                        },
                        "job_desc": {
                            "type": "text",
                            "required": False,
                            "description": "职位完整描述",
                            "example": "参与业务需求分析与系统设计，负责核心功能模块的编码实现与优化",
                            "constraints": {"max_length": 10000}
                        },
                        "publish_date": {
                            "type": "date",
                            "required": True,
                            "description": "招聘发布日期",
                            "example": "2026-03-02",
                            "constraints": {"format": "YYYY-MM-DD"}
                        },
                        "end_date": {
                            "type": "date",
                            "required": False,
                            "nullable": True,
                            "description": "招聘结束日期（无结束日期则为空）",
                            "example": "2022-12-06",
                            "constraints": {"format": "YYYY-MM-DD"}
                        },
                        "publish_year": {
                            "type": "integer",
                            "required": True,
                            "description": "发布年份",
                            "example": 2026,
                            "constraints": {"min": 2020, "max": 2030}
                        },
                        "end_year": {
                            "type": "integer",
                            "required": False,
                            "nullable": True,
                            "description": "结束年份（可为空）",
                            "example": 2026,
                            "constraints": {"min": 2020, "max": 2030}
                        },
                        "data_source": {
                            "type": "string",
                            "required": True,
                            "description": "招聘信息来源平台",
                            "example": "平台2、平台10、平台13",
                            "constraints": {"max_length": 50}
                        }
                    },
                    "primary_key": "job_id",
                    "indexes": ["job_id", "job_name", "publish_year", "data_source"],
                    "note": "核心实体，连接所有其他实体类型"
                },
                
                "WorkPlace": {
                    "label": "工作地点",
                    "description": "岗位工作地点详细信息",
                    "properties": {
                        "place_id": {
                            "type": "string",
                            "required": True,
                            "unique": True,
                            "description": "地点唯一标识",
                            "example": "P01",
                            "constraints": {"pattern": "^P\\d+$", "max_length": 20}
                        },
                        "city": {
                            "type": "string",
                            "required": True,
                            "description": "工作城市",
                            "example": "北京、深圳、南阳、郑州、香港",
                            "constraints": {"max_length": 50}
                        },
                        "district": {
                            "type": "string",
                            "required": False,
                            "description": "工作区域",
                            "example": "通州区、宝安区、内乡县、上街区",
                            "constraints": {"max_length": 50}
                        },
                        "work_address": {
                            "type": "string",
                            "required": False,
                            "description": "工作详细地点",
                            "example": "郑州富田财富广场2号楼2108、高兴奇产业园",
                            "constraints": {"max_length": 300}
                        }
                    },
                    "primary_key": "place_id",
                    "indexes": ["place_id", "city", "district"]
                },
                
                "Education": {
                    "label": "学历条件",
                    "description": "岗位学历要求",
                    "properties": {
                        "edu_id": {
                            "type": "string",
                            "required": True,
                            "unique": True,
                            "description": "学历编号",
                            "example": "E01",
                            "constraints": {"pattern": "^E\\d+$", "max_length": 20}
                        },
                        "edu_require": {
                            "type": "string",
                            "required": True,
                            "description": "学历要求",
                            "example": "大专、本科、硕士、本科以上",
                            "constraints": {
                                "max_length": 50,
                                "enum": ["高中", "大专", "本科", "硕士", "博士", "本科以上", "硕士以上", "不限"]
                            }
                        }
                    },
                    "primary_key": "edu_id",
                    "indexes": ["edu_id", "edu_require"]
                },
                
                "Experience": {
                    "label": "工作经验",
                    "description": "岗位工作经验要求",
                    "properties": {
                        "exp_id": {
                            "type": "string",
                            "required": True,
                            "unique": True,
                            "description": "经验编号",
                            "example": "EXP01",
                            "constraints": {"pattern": "^EXP\\d+$", "max_length": 20}
                        },
                        "exp_require": {
                            "type": "string",
                            "required": True,
                            "description": "经验要求文本",
                            "example": "不限、1年以内、3-5年、5年及以上",
                            "constraints": {"max_length": 100}
                        },
                        "exp_min_year": {
                            "type": "float",
                            "required": True,
                            "description": "最低经验年数（解析后新增数值属性，方便后续数据分析）",
                            "example": 0,
                            "constraints": {"min": 0, "max": 50}
                        }
                    },
                    "primary_key": "exp_id",
                    "indexes": ["exp_id", "exp_min_year"]
                },
                
                "Skill": {
                    "label": "技能",
                    "description": "从职位描述提取的细粒度AI技术实体，知识图谱重点扩充实体，用于深度分析",
                    "properties": {
                        "skill_id": {
                            "type": "string",
                            "required": True,
                            "unique": True,
                            "description": "技能唯一ID",
                            "example": "S01",
                            "constraints": {"pattern": "^S\\d+$", "max_length": 20}
                        },
                        "skill_name": {
                            "type": "string",
                            "required": True,
                            "description": "技能名称（技术框架、编程语言、数据库、AI模型、业务能力）",
                            "example": "Java、Python、Spring-AI、Langchain、MindSpore、MySQL、Redis、昇腾AI、TTS、爬虫、pandas、分布式架构、舆情分析、智能客服开发、大数据行情分析、财经内容创作",
                            "constraints": {"max_length": 200}
                        },
                        "skill_type": {
                            "type": "string",
                            "required": True,
                            "description": "技能分类（人工划分）",
                            "example": "编程语言、AI框架、数据库、中间件、AI算法、业务能力、工程部署",
                            "constraints": {
                                "enum": [
                                    "编程语言", "AI框架", "数据库", "中间件",
                                    "AI算法", "业务能力", "工程部署", "其他"
                                ]
                            }
                        }
                    },
                    "primary_key": "skill_id",
                    "indexes": ["skill_id", "skill_name", "skill_type"],
                    "note": "知识图谱重点扩展实体，从job_desc中提取，是技术需求演变分析的关键"
                }
            },
            
            # ==================== 关系定义 ====================
            "relations": {
                "RELEVANT_KEYWORD": {
                    "label": "关键词关联",
                    "description": "该招聘岗位隶属于某个人工智能关键词赛道",
                    "direction": "directed",
                    "source": "Job",
                    "target": "Keyword",
                    "cardinality": "many_to_many",
                    "properties": {},
                    "example": "关键词'智能客服'对应Java开发工程师（智能客服方向）",
                    "group": "关键词-岗位关联关系"
                },
                
                "RELEASE_JOB": {
                    "label": "发布岗位",
                    "description": "企业发布招聘岗位",
                    "direction": "directed",
                    "source": "Company",
                    "target": "Job",
                    "cardinality": "one_to_many",
                    "properties": {
                        "publish_year": {
                            "type": "integer",
                            "required": False,
                            "description": "发布年份",
                            "constraints": {"min": 2020, "max": 2030}
                        },
                        "source": {
                            "type": "string",
                            "required": False,
                            "description": "来源平台",
                            "constraints": {"max_length": 50}
                        }
                    },
                    "example": "华为技术有限公司在2026年通过平台2发布高级算法工程师岗位",
                    "group": "企业-岗位相关关系"
                },
                
                "WORK_AT": {
                    "label": "工作地点",
                    "description": "该岗位的工作所在地",
                    "direction": "directed",
                    "source": "Job",
                    "target": "WorkPlace",
                    "cardinality": "many_to_one",
                    "properties": {},
                    "example": "Java开发工程师岗位工作地点在北京通州区",
                    "group": "岗位-地点相关关系"
                },
                
                "NEED_EDUCATION": {
                    "label": "学历要求",
                    "description": "岗位设置对应的学历门槛",
                    "direction": "directed",
                    "source": "Job",
                    "target": "Education",
                    "cardinality": "many_to_one",
                    "properties": {},
                    "example": "算法工程师岗位要求硕士学历",
                    "group": "岗位-招聘门槛类关系"
                },
                
                "NEED_EXPERIENCE": {
                    "label": "经验要求",
                    "description": "岗位要求对应工作经验",
                    "direction": "directed",
                    "source": "Job",
                    "target": "Experience",
                    "cardinality": "many_to_one",
                    "properties": {
                        "min_exp_year": {
                            "type": "float",
                            "required": False,
                            "description": "最低工作年限",
                            "constraints": {"min": 0, "max": 50}
                        }
                    },
                    "example": "高级算法工程师要求3-5年工作经验",
                    "group": "岗位-招聘门槛类关系"
                },
                
                "REQUIRES": {
                    "label": "技能要求",
                    "description": "该岗位要求求职者掌握对应技术或业务技能（图谱最核心关系，用于AI岗位技术需求演变分析）",
                    "direction": "directed",
                    "source": "Job",
                    "target": "Skill",
                    "cardinality": "many_to_many",
                    "properties": {
                        "skill_level": {
                            "type": "string",
                            "required": False,
                            "description": "技能等级：基础、进阶、高级",
                            "constraints": {
                                "enum": ["基础", "进阶", "高级"]
                            },
                            "example": "Java-基础，LangGraph-高级，MindSpore-高级"
                        },
                        "preferred": {
                            "type": "boolean",
                            "required": False,
                            "description": "True=优先录用条件，False=硬性必备条件",
                            "example": "有大规模C端产品优先：preferred=true；精通Java：preferred=false"
                        },
                        "post_year": {
                            "type": "integer",
                            "required": False,
                            "description": "岗位发布年份（2020-2026），用来做时序知识图谱，分析逐年技术变迁",
                            "constraints": {"min": 2020, "max": 2030}
                        }
                    },
                    "example": "Java开发工程师要求掌握Java（基础，必备）和Spring-AI（高级，优先）",
                    "group": "岗位-技能核心关系",
                    "note": "图谱最核心关系，关系属性用于时序分析和技能需求演变研究"
                }
            },
            
            # ==================== 约束规则 ====================
            "constraints": {
                "entity_constraints": {
                    "description": "实体级约束",
                    "rules": [
                        "每个实体的主键必须全局唯一",
                        "标记为required=True的属性在数据导入时必须提供",
                        "标记为nullable=True的属性可以接受NULL值",
                        "salary必须满足min_salary <= max_salary",
                        "publish_date不能晚于end_date（如果end_date存在）"
                    ]
                },
                "relation_constraints": {
                    "description": "关系级约束",
                    "rules": [
                        "关系必须连接Schema定义中指定的源实体类型和目标实体类型",
                        "REQUIRES关系可包含skill_level、preferred、post_year属性",
                        "RELEASE_JOB关系可包含publish_year和source属性",
                        "NEED_EXPERIENCE关系可包含min_exp_year属性"
                    ]
                },
                "data_quality_constraints": {
                    "description": "数据质量约束",
                    "rules": [
                        "年份范围：2020-2030",
                        "薪资必须为非负整数",
                        "招聘人数必须为非负整数",
                        "技能名称不能为空且需去重标准化",
                        "日期格式统一为YYYY-MM-DD"
                    ]
                }
            },
            
            # ==================== 元数据 ====================
            "metadata": {
                "created_date": "2024-01-01",
                "updated_date": "2026-07-14",
                "author": "知识图谱团队",
                "domain": "AI岗位招聘分析",
                "version_history": [
                    {"version": "1.0.0", "date": "2024-01-01", "changes": "初始版本，基础实体和关系定义"},
                    {"version": "2.0.0", "date": "2025-06-01", "changes": "新增Skill实体详细属性，扩展关系属性"},
                    {"version": "3.0.0", "date": "2026-07-14", "changes": "完整7类实体定义，6组关系定义，增加约束规则和验证逻辑"}
                ],
                "usage_scenarios": [
                    "AI岗位技术需求演变分析",
                    "技能共现网络分析",
                    "薪资与技术栈关联分析",
                    "区域AI人才需求差异分析",
                    "时序知识图谱构建"
                ]
            }
        }
    
    def _build_entity_validators(self):
        """构建实体数据验证器映射"""
        self.entity_validators = {
            "Keyword": self._validate_keyword,
            "Company": self._validate_company,
            "Job": self._validate_job,
            "WorkPlace": self._validate_workplace,
            "Education": self._validate_education,
            "Experience": self._validate_experience,
            "Skill": self._validate_skill,
            "Domain": self._validate_integration_entity,
            "Tool": self._validate_integration_entity,
            "Framework": self._validate_integration_entity,
            "Responsibility": self._validate_integration_entity,
            "Scenario": self._validate_integration_entity,
            "DataSource": self._validate_integration_entity,
            "JobPosting": self._validate_integration_entity,
            "Evidence": self._validate_integration_entity,
        }

    def _validate_integration_entity(
        self, data: Dict[str, Any]
    ) -> Tuple[bool, List[str]]:
        errors: List[str] = []
        for field_name in ("integration_key", "name"):
            valid, message = self.validator.validate_string(
                data.get(field_name), field_name
            )
            if not valid and message:
                errors.append(message)
        return len(errors) == 0, errors
    
    # ==================== 实体验证方法 ====================
    
    def _validate_keyword(self, data: Dict[str, Any]) -> Tuple[bool, List[str]]:
        """验证Keyword实体数据"""
        errors = []
        
        # 验证keyword_id
        valid, msg = self.validator.validate_string(data.get("keyword_id"), "keyword_id")
        if not valid: errors.append(msg)
        elif not re.match(r'^K\d+$', data.get("keyword_id", "")):
            errors.append("keyword_id格式错误，应为K+数字，如K01")
        
        # 验证ai_keyword
        valid, msg = self.validator.validate_string(data.get("ai_keyword"), "ai_keyword")
        if not valid: errors.append(msg)
        
        return len(errors) == 0, errors
    
    def _validate_company(self, data: Dict[str, Any]) -> Tuple[bool, List[str]]:
        """验证Company实体数据"""
        errors = []
        
        valid, msg = self.validator.validate_string(data.get("com_id"), "com_id")
        if not valid: errors.append(msg)
        elif not re.match(r'^C\d+$', data.get("com_id", "")):
            errors.append("com_id格式错误，应为C+数字，如C01")
        
        valid, msg = self.validator.validate_string(data.get("company_name"), "company_name")
        if not valid: errors.append(msg)
        
        return len(errors) == 0, errors
    
    def _validate_job(self, data: Dict[str, Any]) -> Tuple[bool, List[str]]:
        """验证Job实体数据"""
        errors = []
        
        # job_id验证
        valid, msg = self.validator.validate_string(data.get("job_id"), "job_id")
        if not valid: errors.append(msg)
        elif not re.match(r'^J\d+$', data.get("job_id", "")):
            errors.append("job_id格式错误，应为J+数字，如J01")
        
        # job_name验证
        valid, msg = self.validator.validate_string(data.get("job_name"), "job_name")
        if not valid: errors.append(msg)
        
        # 薪资验证
        min_salary = data.get("min_salary")
        max_salary = data.get("max_salary")
        if min_salary is not None:
            valid, msg = self.validator.validate_integer(min_salary, "min_salary", min_val=0)
            if not valid: errors.append(msg)
        if max_salary is not None:
            valid, msg = self.validator.validate_integer(max_salary, "max_salary", min_val=0)
            if not valid: errors.append(msg)
        if (isinstance(min_salary, int) and not isinstance(min_salary, bool) and
                isinstance(max_salary, int) and not isinstance(max_salary, bool) and
                min_salary > max_salary):
            errors.append(f"min_salary({min_salary})不能大于max_salary({max_salary})")

        recruit_num = data.get("recruit_num")
        if recruit_num is not None:
            valid, msg = self.validator.validate_integer(
                recruit_num, "recruit_num", min_val=0
            )
            if not valid: errors.append(msg)
        
        # 日期验证
        valid, msg = self.validator.validate_date(data.get("publish_date"), "publish_date")
        if not valid: errors.append(msg)
        valid, msg = self.validator.validate_date(data.get("end_date"), "end_date")
        if not valid: errors.append(msg)

        def as_date(value: Any) -> Optional[date]:
            if isinstance(value, datetime):
                return value.date()
            if isinstance(value, date):
                return value
            if isinstance(value, str):
                for date_format in ("%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d"):
                    try:
                        return datetime.strptime(value, date_format).date()
                    except ValueError:
                        continue
            return None

        publish_date = as_date(data.get("publish_date"))
        end_date = as_date(data.get("end_date"))
        if publish_date and end_date and publish_date > end_date:
            errors.append("publish_date不能晚于end_date")
        
        # 年份验证
        publish_year = data.get("publish_year")
        if publish_year is not None:
            valid, msg = self.validator.validate_integer(publish_year, "publish_year", 2020, 2030)
            if not valid: errors.append(msg)
        end_year = data.get("end_year")
        if end_year is not None:
            valid, msg = self.validator.validate_integer(end_year, "end_year", 2020, 2030)
            if not valid: errors.append(msg)
        
        return len(errors) == 0, errors
    
    def _validate_workplace(self, data: Dict[str, Any]) -> Tuple[bool, List[str]]:
        """验证WorkPlace实体数据"""
        errors = []
        
        valid, msg = self.validator.validate_string(data.get("place_id"), "place_id")
        if not valid: errors.append(msg)
        elif not re.match(r'^P\d+$', data.get("place_id", "")):
            errors.append("place_id格式错误，应为P+数字，如P01")
        
        valid, msg = self.validator.validate_string(data.get("city"), "city")
        if not valid: errors.append(msg)
        
        return len(errors) == 0, errors
    
    def _validate_education(self, data: Dict[str, Any]) -> Tuple[bool, List[str]]:
        """验证Education实体数据"""
        errors = []
        
        valid, msg = self.validator.validate_string(data.get("edu_id"), "edu_id")
        if not valid: errors.append(msg)
        elif not re.match(r'^E\d+$', data.get("edu_id", "")):
            errors.append("edu_id格式错误，应为E+数字，如E01")
        
        valid, msg = self.validator.validate_string(data.get("edu_require"), "edu_require")
        if not valid: errors.append(msg)
        
        return len(errors) == 0, errors
    
    def _validate_experience(self, data: Dict[str, Any]) -> Tuple[bool, List[str]]:
        """验证Experience实体数据"""
        errors = []
        
        valid, msg = self.validator.validate_string(data.get("exp_id"), "exp_id")
        if not valid: errors.append(msg)
        elif not re.match(r'^EXP\d+$', data.get("exp_id", "")):
            errors.append("exp_id格式错误，应为EXP+数字，如EXP01")
        
        valid, msg = self.validator.validate_string(data.get("exp_require"), "exp_require")
        if not valid: errors.append(msg)
        
        exp_min_year = data.get("exp_min_year")
        if exp_min_year is not None:
            valid, msg = self.validator.validate_float(exp_min_year, "exp_min_year", 0, 50)
            if not valid: errors.append(msg)
        
        return len(errors) == 0, errors
    
    def _validate_skill(self, data: Dict[str, Any]) -> Tuple[bool, List[str]]:
        """验证Skill实体数据"""
        errors = []
        
        valid, msg = self.validator.validate_string(data.get("skill_id"), "skill_id")
        if not valid: errors.append(msg)
        elif not re.match(r'^S\d+$', data.get("skill_id", "")):
            errors.append("skill_id格式错误，应为S+数字，如S01")
        
        valid, msg = self.validator.validate_string(data.get("skill_name"), "skill_name")
        if not valid: errors.append(msg)
        
        valid_skill_types = ["编程语言", "AI框架", "数据库", "中间件", "AI算法", "业务能力", "工程部署", "其他"]
        skill_type = data.get("skill_type")
        if skill_type and skill_type not in valid_skill_types:
            errors.append(f"skill_type '{skill_type}' 不在允许的范围内: {valid_skill_types}")
        
        return len(errors) == 0, errors
    
    # ==================== 关系验证方法 ====================
    
    def validate_relation_data(self, relation_type: str, source_type: str, 
                               target_type: str, properties: Optional[Dict[str, Any]] = None) -> Tuple[bool, List[str]]:
        """
        验证关系数据是否符合Schema定义
        
        Args:
            relation_type: 关系类型名称
            source_type: 源实体类型
            target_type: 目标实体类型
            properties: 关系属性字典
            
        Returns:
            Tuple[bool, List[str]]: (是否有效, 错误信息列表)
        """
        errors = []
        
        if relation_type not in self.schema["relations"]:
            return False, [f"未知关系类型: {relation_type}"]
        
        rel_def = self.schema["relations"][relation_type]
        
        # 验证源和目标实体类型
        if source_type != rel_def["source"]:
            errors.append(f"源实体类型不匹配: 期望 {rel_def['source']}, 实际 {source_type}")
        if target_type != rel_def["target"]:
            errors.append(f"目标实体类型不匹配: 期望 {rel_def['target']}, 实际 {target_type}")
        
        # 验证关系属性。Required checks must also run for ``None``/``{}``;
        # the previous truthiness guard accepted an entirely missing property
        # map even when the schema marked fields as mandatory.
        if properties is None:
            properties = {}
        elif not isinstance(properties, dict):
            return False, ["关系属性必须为字典类型"]

        property_defs = rel_def.get("properties", {})
        for prop_name in properties:
            if prop_name not in property_defs:
                errors.append(f"关系 '{relation_type}' 不支持属性: {prop_name}")

        for prop_name, prop_def in property_defs.items():
            if prop_def.get("required", False) and prop_name not in properties:
                errors.append(f"关系 '{relation_type}' 缺少必填属性: {prop_name}")
                continue
            if prop_name not in properties or properties[prop_name] is None:
                continue

            value = properties[prop_name]
            prop_type = prop_def.get("type")
            if prop_type == "integer":
                valid, msg = self.validator.validate_integer(value, prop_name)
            elif prop_type == "float":
                valid, msg = self.validator.validate_float(value, prop_name)
            elif prop_type == "boolean":
                valid, msg = self.validator.validate_boolean(value, prop_name)
            elif prop_type in {"string", "text"}:
                valid, msg = self.validator.validate_string(value, prop_name)
            else:
                valid, msg = True, None
            if not valid:
                errors.append(msg)
                continue

            constraints = prop_def.get("constraints", {})
            if "min" in constraints and value < constraints["min"]:
                errors.append(f"'{prop_name}' 不能小于 {constraints['min']}")
            if "max" in constraints and value > constraints["max"]:
                errors.append(f"'{prop_name}' 不能大于 {constraints['max']}")
            if "max_length" in constraints and len(value) > constraints["max_length"]:
                errors.append(f"'{prop_name}' 长度不能超过 {constraints['max_length']}")
            if "enum" in constraints and value not in constraints["enum"]:
                errors.append(f"'{prop_name}' 不在允许范围: {constraints['enum']}")
        
        return len(errors) == 0, errors
    
    def validate_require_skill_properties(self, properties: Dict[str, Any]) -> Tuple[bool, List[str]]:
        """
        专门验证REQUIRES关系的属性
        
        Args:
            properties: 关系属性字典，必须包含skill_level, preferred, post_year
            
        Returns:
            Tuple[bool, List[str]]: (是否有效, 错误信息列表)
        """
        if not isinstance(properties, dict):
            return False, ["关系属性必须为字典类型"]
        errors = []
        
        # 验证skill_level
        skill_level = properties.get("skill_level")
        valid_levels = ["基础", "进阶", "高级"]
        if not skill_level:
            errors.append("缺少必填属性: skill_level")
        elif skill_level not in valid_levels:
            errors.append(f"skill_level '{skill_level}' 不在允许范围: {valid_levels}")
        
        # 验证preferred
        preferred = properties.get("preferred")
        if preferred is None:
            errors.append("缺少必填属性: preferred")
        elif not isinstance(preferred, bool):
            errors.append(f"preferred应为布尔类型，实际为 {type(preferred).__name__}")
        
        # 验证post_year
        post_year = properties.get("post_year")
        if post_year is None:
            errors.append("缺少必填属性: post_year")
        else:
            valid, msg = self.validator.validate_integer(post_year, "post_year", 2020, 2030)
            if not valid:
                errors.append(msg)
        
        return len(errors) == 0, errors
    
    # ==================== 通用接口方法 ====================
    
    def get_entity_types(self) -> List[str]:
        """获取所有实体类型列表"""
        return list(self.schema["entities"].keys())
    
    def get_relation_types(self) -> List[str]:
        """获取所有关系类型列表"""
        return list(self.schema["relations"].keys())
    
    def get_entity_definition(self, entity_type: str) -> Dict[str, Any]:
        """获取指定实体类型的完整定义"""
        if entity_type not in self.schema["entities"]:
            raise ValueError(f"实体类型 '{entity_type}' 不存在")
        return self.schema["entities"][entity_type]
    
    def get_entity_properties(self, entity_type: str) -> Dict[str, Any]:
        """获取指定实体类型的属性定义"""
        return self.get_entity_definition(entity_type)["properties"]
    
    def get_required_properties(self, entity_type: str) -> List[str]:
        """获取指定实体类型的必填属性列表"""
        props = self.get_entity_properties(entity_type)
        return [name for name, defn in props.items() if defn.get("required", False)]
    
    def get_relation_definition(self, relation_type: str) -> Dict[str, Any]:
        """获取指定关系类型的完整定义"""
        if relation_type not in self.schema["relations"]:
            raise ValueError(f"关系类型 '{relation_type}' 不存在")
        return self.schema["relations"][relation_type]
    
    def get_relation_pair(self, relation_type: str) -> Tuple[str, str]:
        """获取关系连接的实体类型对"""
        rel_def = self.get_relation_definition(relation_type)
        return (rel_def["source"], rel_def["target"])
    
    def get_relations_by_group(self, group: str) -> List[str]:
        """按分组获取关系类型"""
        return [
            rel_type for rel_type, rel_def in self.schema["relations"].items()
            if rel_def.get("group") == group
        ]
    
    def get_entity_example(self, entity_type: str) -> Dict[str, Any]:
        """获取实体的示例数据"""
        props = self.get_entity_properties(entity_type)
        example = {}
        for prop_name, prop_def in props.items():
            if "example" in prop_def:
                example[prop_name] = prop_def["example"]
        return example
    
    def validate_entity_data(self, entity_type: str, data: Dict[str, Any]) -> Tuple[bool, List[str]]:
        """
        验证实体数据是否符合Schema定义
        
        Args:
            entity_type: 实体类型
            data: 实体数据字典
            
        Returns:
            Tuple[bool, List[str]]: (是否有效, 错误信息列表)
        """
        if entity_type not in self.entity_validators:
            return False, [f"未知实体类型: {entity_type}"]
        if not isinstance(data, dict):
            return False, ["实体数据必须为字典类型"]
        
        # 检查必填属性
        errors = []
        required_props = self.get_required_properties(entity_type)
        for prop in required_props:
            if prop not in data or data[prop] is None:
                # 检查是否允许nullable
                prop_def = self.get_entity_properties(entity_type)[prop]
                if not prop_def.get("nullable", False):
                    errors.append(f"缺少必填属性: {prop}")
        
        # 执行特定实体验证
        valid, specific_errors = self.entity_validators[entity_type](data)
        errors.extend(specific_errors)
        
        return len(errors) == 0, errors
    
    # ==================== 输出方法 ====================
    
    def to_dict(self) -> Dict[str, Any]:
        """返回Schema的完整字典表示"""
        return self.schema
    
    def to_json(self, indent: int = 2, ensure_ascii: bool = False) -> str:
        """返回Schema的JSON字符串"""
        return json.dumps(self.schema, indent=indent, ensure_ascii=ensure_ascii)
    
    def to_simple_format(self) -> Dict[str, Any]:
        """返回简化版Schema（兼容基础格式）"""
        return {
            "entities": self.get_entity_types(),
            "relations": {
                rel: self.get_relation_pair(rel)
                for rel in self.get_relation_types()
            }
        }
    
    def to_neo4j_schema(self) -> Dict[str, Any]:
        """
        导出为Neo4j图数据库Schema格式
        
        Returns:
            Dict: Neo4j兼容的Schema定义
        """
        neo4j_schema = {
            "node_labels": {},
            "relationship_types": {}
        }
        
        for entity_type, entity_def in self.schema["entities"].items():
            neo4j_schema["node_labels"][entity_type] = {
                "label": entity_def["label"],
                "properties": {
                    name: prop_def["type"] 
                    for name, prop_def in entity_def["properties"].items()
                },
                "primary_key": entity_def["primary_key"]
            }
        
        for rel_type, rel_def in self.schema["relations"].items():
            neo4j_schema["relationship_types"][rel_type] = {
                "label": rel_def["label"],
                "direction": f"({rel_def['source']})-[:{rel_type}]->({rel_def['target']})",
                "properties": {
                    name: prop_def["type"]
                    for name, prop_def in rel_def.get("properties", {}).items()
                } if rel_def.get("properties") else {}
            }
        
        return neo4j_schema
    
    def print_schema_summary(self) -> None:
        """打印Schema摘要信息"""
        print("=" * 70)
        print(f"📊 {self.schema['schema_name']}")
        print(f"版本: {self.schema['schema_version']} | 领域: {self.schema['domain']}")
        print("=" * 70)
        
        print(f"\n📦 实体类型 ({len(self.schema['entities'])}类):")
        for entity_type, entity_def in self.schema["entities"].items():
            props = entity_def["properties"]
            required = [k for k, v in props.items() if v.get("required")]
            nullable = [k for k, v in props.items() if v.get("nullable")]
            pk = entity_def.get("primary_key", "无")
            print(f"  • {entity_type} ({entity_def['label']})")
            print(f"    - 主键: {pk}")
            print(f"    - 属性数: {len(props)} (必填: {len(required)}, 可空: {len(nullable)})")
        
        print(f"\n🔗 关系类型 ({len(self.schema['relations'])}种):")
        for rel_type, rel_def in self.schema["relations"].items():
            group = rel_def.get("group", "未分组")
            props = rel_def.get("properties", {})
            print(f"  • {rel_type}: ({rel_def['source']})-[{rel_type}]->({rel_def['target']})")
            print(f"    - 分组: {group}")
            print(f"    - 关系属性数: {len(props)}")
        
        print(f"\n📋 约束规则: {len(self.schema['constraints'])}组")
        for constraint_name, constraint_def in self.schema["constraints"].items():
            print(f"  • {constraint_name}: {constraint_def['description']}")
        
        print(f"\n📝 使用场景:")
        for i, scenario in enumerate(self.schema["metadata"]["usage_scenarios"], 1):
            print(f"  {i}. {scenario}")
        
        print("-" * 70)


# ==================== 使用示例 ====================

if __name__ == "__main__":
    # 创建Schema实例
    schema = RecruitmentKnowledgeGraphSchema()
    
    # 打印摘要
    schema.print_schema_summary()
    
    # ===== 示例1：验证实体数据 =====
    print("\n" + "=" * 50)
    print("数据验证示例")
    print("=" * 50)
    
    # 有效数据
    valid_job = {
        "job_id": "J01",
        "job_name": "Java开发工程师（智能客服方向）",
        "min_salary": 20000,
        "max_salary": 30000,
        "publish_date": "2026-03-02",
        "publish_year": 2026,
        "data_source": "平台2"
    }
    is_valid, errors = schema.validate_entity_data("Job", valid_job)
    print(f"✅ 有效Job数据: {is_valid}")
    
    # 无效数据（缺少必填字段、薪资错误）
    invalid_job = {
        "job_id": "J02",
        "job_name": "算法工程师",
        "min_salary": 50000,  # 高于max_salary
        "max_salary": 30000,
        "publish_year": 2035   # 超出范围
        # 缺少publish_date和data_source
    }
    is_valid, errors = schema.validate_entity_data("Job", invalid_job)
    print(f"❌ 无效Job数据: {is_valid}")
    for err in errors:
        print(f"   - {err}")
    
    # ===== 示例2：验证关系数据 =====
    print("\n关系验证示例:")
    
    # 正确关系
    is_valid, errors = schema.validate_relation_data(
        "REQUIRES", "Job", "Skill"
    )
    print(f"✅ 正确关系: {is_valid}")
    
    # 错误关系（源和目标颠倒）
    is_valid, errors = schema.validate_relation_data(
        "REQUIRES", "Skill", "Job"
    )
    print(f"❌ 错误关系: {is_valid}")
    for err in errors:
        print(f"   - {err}")
    
    # ===== 示例3：验证REQUIRES属性 =====
    print("\nREQUIRES属性验证:")
    valid_skill_props = {
        "skill_level": "高级",
        "preferred": True,
        "post_year": 2026
    }
    is_valid, errors = schema.validate_require_skill_properties(valid_skill_props)
    print(f"✅ 有效属性: {is_valid}")
    
    invalid_skill_props = {
        "skill_level": "专家",  # 无效等级
        "preferred": "yes",     # 非布尔值
        # 缺少post_year
    }
    is_valid, errors = schema.validate_require_skill_properties(invalid_skill_props)
    print(f"❌ 无效属性: {is_valid}")
    for err in errors:
        print(f"   - {err}")
    
    # ===== 示例4：导出格式 =====
    print("\n" + "=" * 50)
    print("导出格式示例")
    print("=" * 50)
    
    print("\n简化格式:")
    simple = schema.to_simple_format()
    print(json.dumps(simple, indent=2, ensure_ascii=False))
    
    print("\nNeo4j格式（部分）:")
    neo4j = schema.to_neo4j_schema()
    print(json.dumps(neo4j["node_labels"], indent=2, ensure_ascii=False)[:300] + "...")
    
    # ===== 示例5：获取实体示例 =====
    print("\nSkill实体示例数据:")
    skill_example = schema.get_entity_example("Skill")
    print(json.dumps(skill_example, indent=2, ensure_ascii=False))
    
    # ===== 示例6：按分组获取关系 =====
    print("\n按分组获取关系:")
    for group in ["岗位-技能核心关系", "岗位-招聘门槛类关系"]:
        relations = schema.get_relations_by_group(group)
        print(f"  {group}: {relations}")
