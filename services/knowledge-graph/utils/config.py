"""
项目全局配置管理模块 - utils/config.py
统一管理知识图谱项目的所有配置参数

功能：
1. Neo4j数据库连接配置
2. 数据路径管理
3. 实体与关系Schema定义
4. 数据清洗参数
5. 实体映射参数
6. 知识图谱构建参数
7. API服务配置
8. 日志配置
9. 环境变量支持

使用方式：
    from utils.config import Config
    
    # 使用默认配置
    config = Config()
    
    # 使用环境变量覆盖
    config = Config.from_env()
    
    # 从JSON文件加载
    config = Config.from_json("config.json")

Author: 知识图谱团队
Version: 1.0.0
"""

import os
import json
import logging
from pathlib import Path
from typing import Dict, List, Optional, Any, Union
from dataclasses import dataclass, field, asdict
from enum import Enum


# ==================== 项目路径常量 ====================

# 项目根目录
PROJECT_ROOT = Path(__file__).parent.parent

# 各子目录
DATA_DIR = PROJECT_ROOT / "data"
RAW_DATA_DIR = DATA_DIR / "raw"
CLEAN_DATA_DIR = DATA_DIR / "clean"
GRAPH_DATA_DIR = DATA_DIR / "graph"
OUTPUT_DIR = PROJECT_ROOT / "output"
SCHEMA_DIR = PROJECT_ROOT / "schema"
LOG_DIR = PROJECT_ROOT / "logs"
UTILS_DIR = PROJECT_ROOT / "utils"
SRC_DIR = PROJECT_ROOT / "src"

# Directories are created by the operations that actually write to them.
# Keeping path constants side-effect free makes this module safe to import from
# tests, API workers, and read-only tooling.


# ==================== 主配置类 ====================

@dataclass
class Neo4jConfig:
    """Neo4j数据库连接配置"""
    uri: str = "bolt://localhost:7687"
    username: str = "neo4j"
    password: str = ""
    database: str = "neo4j"
    
    # 连接池配置
    max_connection_lifetime: int = 3600
    max_connection_pool_size: int = 50
    connection_acquisition_timeout: int = 60
    connection_timeout: int = 30
    
    # 重试配置
    max_retry_attempts: int = 3
    retry_delay: float = 1.0
    retry_backoff: float = 2.0
    
    # SSL配置
    encrypted: bool = False
    trust_certificate: bool = False
    
    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["password"] = "******"  # 隐藏密码
        return d


@dataclass
class DataPathConfig:
    """数据路径配置"""
    raw_data: str = str(RAW_DATA_DIR)
    clean_data: str = str(CLEAN_DATA_DIR)
    graph_data: str = str(GRAPH_DATA_DIR)
    output: str = str(OUTPUT_DIR)
    
    # 具体文件路径
    schema_file: str = str(SCHEMA_DIR / "schema.json")
    standard_entity_file: str = str(SCHEMA_DIR / "standard_entity.json")
    cleaned_data_file: str = str(CLEAN_DATA_DIR / "cleaned_data.json")
    mapped_data_file: str = str(CLEAN_DATA_DIR / "mapped_data.json")
    triples_file: str = str(GRAPH_DATA_DIR / "triples.json")
    nodes_file: str = str(GRAPH_DATA_DIR / "nodes.json")
    relations_file: str = str(GRAPH_DATA_DIR / "relations.json")
    cypher_scripts_dir: str = str(OUTPUT_DIR / "cypher_scripts")
    build_state_file: str = str(OUTPUT_DIR / "build_state.json")
    pending_entities_file: str = str(OUTPUT_DIR / "pending_entities.json")
    
    # CSV文件模式
    csv_pattern: str = "*.csv"


@dataclass
class CleaningConfig:
    """数据清洗配置"""
    # 文本清洗
    remove_extra_spaces: bool = True
    remove_special_chars: bool = True
    normalize_whitespace: bool = True
    
    # 字段解析
    parse_salary: bool = True
    parse_experience: bool = True
    normalize_education: bool = True
    standardize_dates: bool = True
    
    # 技能处理
    normalize_case_skills: bool = True
    remove_duplicate_skills: bool = True
    sort_skills: bool = True
    
    # 去重
    remove_duplicates: bool = True
    duplicate_keys: List[str] = field(default_factory=lambda: [
        "company_name", "job_name", "publish_date"
    ])
    
    # 空值表示
    null_representations: List[str] = field(default_factory=lambda: [
        "", "-", "--", "无", "不限", "null", "NULL", "None", "N/A", "NA"
    ])
    
    # 日期格式
    date_input_formats: List[str] = field(default_factory=lambda: [
        "%Y-%m-%d", "%Y/%m/%d", "%Y.%m.%d", "%Y年%m月%d日"
    ])
    date_output_format: str = "%Y-%m-%d"


@dataclass
class MappingConfig:
    """实体映射配置"""
    # 向量匹配
    embedding_model_name: str = "BAAI/bge-small-zh-v1.5"
    embedding_threshold: float = 0.75
    use_api_for_embedding: bool = False
    embedding_api_url: Optional[str] = None
    embedding_api_key: Optional[str] = None
    
    # 匹配策略
    enable_dictionary_match: bool = True
    enable_embedding_match: bool = True
    embedding_match_for_types: List[str] = field(default_factory=lambda: [
        "skill", "keyword"
    ])
    
    # 知识库
    standard_entity_file: str = str(SCHEMA_DIR / "standard_entity.json")
    auto_add_pending: bool = False


@dataclass
class BuildConfig:
    """知识图谱构建配置"""
    # 批量大小
    node_batch_size: int = 500
    relation_batch_size: int = 500
    cypher_batch_size: int = 1000
    
    # 构建选项
    clear_database_before_build: bool = False
    create_indexes: bool = True
    create_constraints: bool = True
    
    # 验证
    verify_after_build: bool = True
    
    # 断点续传
    enable_resume: bool = False
    save_state_interval: int = 1000


@dataclass
class APIConfig:
    """API服务配置"""
    host: str = "0.0.0.0"
    port: int = 8000
    reload: bool = False
    workers: int = 1
    
    # CORS
    cors_origins: List[str] = field(default_factory=lambda: ["*"])
    cors_methods: List[str] = field(default_factory=lambda: ["*"])
    cors_headers: List[str] = field(default_factory=lambda: ["*"])
    
    # 文档
    docs_url: str = "/docs"
    redoc_url: str = "/redoc"
    openapi_url: str = "/openapi.json"
    
    # 标题
    title: str = "AI招聘知识图谱API"
    version: str = "1.0.0"
    description: str = "2020-2026年人工智能招聘知识图谱查询服务"


@dataclass
class QueryConfig:
    """查询服务配置"""
    # 缓存
    enable_cache: bool = True
    cache_max_size: int = 100
    cache_ttl_seconds: int = 300
    
    # 分页
    default_page_size: int = 20
    max_page_size: int = 200
    
    # 查询限制
    max_query_result: int = 100
    max_batch_size: int = 50
    
    # 技能共现
    default_min_cooccurrence: int = 2
    
    # 趋势分析
    default_start_year: int = 2020
    default_end_year: int = 2026


@dataclass
class LogConfig:
    """日志配置"""
    level: str = "INFO"
    format: str = "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
    file: str = str(LOG_DIR / "graph.log")
    max_file_size: int = 10 * 1024 * 1024  # 10MB
    backup_count: int = 5
    console_output: bool = True


# ==================== 实体与关系Schema ====================

class EntityType(str, Enum):
    """实体类型枚举"""
    KEYWORD = "Keyword"
    COMPANY = "Company"
    JOB = "Job"
    WORKPLACE = "WorkPlace"
    EDUCATION = "Education"
    EXPERIENCE = "Experience"
    SKILL = "Skill"


class RelationType(str, Enum):
    """关系类型枚举"""
    RELEVANT_KEYWORD = "RELEVANT_KEYWORD"
    RELEASE_JOB = "RELEASE_JOB"
    WORK_AT = "WORK_AT"
    NEED_EDUCATION = "NEED_EDUCATION"
    NEED_EXPERIENCE = "NEED_EXPERIENCE"
    REQUIRES = "REQUIRES"


# 实体标签列表
NODE_LABELS = [e.value for e in EntityType]

# 关系类型列表
RELATION_TYPES = [r.value for r in RelationType]

# 实体Schema定义（主键、索引、必填字段）
ENTITY_SCHEMA = {
    EntityType.KEYWORD.value: {
        "primary_key": "name",
        "required_fields": ["name"],
        "optional_fields": ["keyword_id", "description"],
        "indexes": ["name", "keyword_id"],
    },
    EntityType.COMPANY.value: {
        "primary_key": "name",
        "required_fields": ["name"],
        "optional_fields": ["com_id", "company_location", "industry", "scale"],
        "indexes": ["name", "com_id"],
    },
    EntityType.JOB.value: {
        "primary_key": "name",
        "required_fields": ["name"],
        "optional_fields": [
            "job_id", "job_category", "primary_class",
            "min_salary", "max_salary", "recruit_num",
            "job_desc", "publish_date", "end_date",
            "publish_year", "end_year", "data_source"
        ],
        "indexes": ["name", "job_id", "publish_year"],
    },
    EntityType.WORKPLACE.value: {
        "primary_key": "name",
        "required_fields": ["name"],
        "optional_fields": ["place_id", "city", "district", "work_address"],
        "indexes": ["name", "place_id", "city"],
    },
    EntityType.EDUCATION.value: {
        "primary_key": "name",
        "required_fields": ["name"],
        "optional_fields": ["edu_id", "level"],
        "indexes": ["name", "edu_id"],
    },
    EntityType.EXPERIENCE.value: {
        "primary_key": "name",
        "required_fields": ["name"],
        "optional_fields": ["exp_id", "exp_min_year"],
        "indexes": ["name", "exp_id"],
    },
    EntityType.SKILL.value: {
        "primary_key": "name",
        "required_fields": ["name"],
        "optional_fields": ["skill_id", "skill_type", "category"],
        "indexes": ["name", "skill_id", "skill_type"],
    },
}

# 关系Schema定义
RELATION_SCHEMA = {
    RelationType.RELEVANT_KEYWORD.value: {
        "head_label": EntityType.JOB.value,
        "tail_label": EntityType.KEYWORD.value,
        "description": "岗位隶属于该AI关键词赛道",
        "properties": [],
        "required_properties": [],
        "direction": "(Job)-[:RELEVANT_KEYWORD]->(Keyword)",
    },
    RelationType.RELEASE_JOB.value: {
        "head_label": EntityType.COMPANY.value,
        "tail_label": EntityType.JOB.value,
        "description": "企业发布该招聘岗位",
        "properties": ["publish_year", "source"],
        "required_properties": ["publish_year"],
        "direction": "(Company)-[:RELEASE_JOB]->(Job)",
    },
    RelationType.WORK_AT.value: {
        "head_label": EntityType.JOB.value,
        "tail_label": EntityType.WORKPLACE.value,
        "description": "岗位的工作所在地",
        "properties": [],
        "required_properties": [],
        "direction": "(Job)-[:WORK_AT]->(WorkPlace)",
    },
    RelationType.NEED_EDUCATION.value: {
        "head_label": EntityType.JOB.value,
        "tail_label": EntityType.EDUCATION.value,
        "description": "岗位设置对应的学历门槛",
        "properties": [],
        "required_properties": [],
        "direction": "(Job)-[:NEED_EDUCATION]->(Education)",
    },
    RelationType.NEED_EXPERIENCE.value: {
        "head_label": EntityType.JOB.value,
        "tail_label": EntityType.EXPERIENCE.value,
        "description": "岗位要求对应工作经验",
        "properties": ["min_exp_year"],
        "required_properties": [],
        "direction": "(Job)-[:NEED_EXPERIENCE]->(Experience)",
    },
    RelationType.REQUIRES.value: {
        "head_label": EntityType.JOB.value,
        "tail_label": EntityType.SKILL.value,
        "description": "岗位要求求职者掌握对应技能",
        "properties": ["skill_level", "preferred", "post_year"],
        "required_properties": [],
        "direction": "(Job)-[:REQUIRES]->(Skill)",
    },
}


# ==================== 主配置类 ====================

class Config:
    """
    全局配置管理类
    
    整合所有子配置，支持：
    - 默认配置
    - 环境变量覆盖
    - JSON文件加载
    - 字典更新
    """
    
    def __init__(self, **kwargs):
        """
        初始化配置
        
        Args:
            **kwargs: 可覆盖任意配置项
        """
        # 子配置实例
        self.neo4j = Neo4jConfig()
        self.data_path = DataPathConfig()
        self.cleaning = CleaningConfig()
        self.mapping = MappingConfig()
        self.build = BuildConfig()
        self.api = APIConfig()
        self.query = QueryConfig()
        self.log = LogConfig()
        
        # 实体与关系Schema
        self.node_labels = NODE_LABELS
        self.relation_types = RELATION_TYPES
        self.entity_schema = ENTITY_SCHEMA
        self.relation_schema = RELATION_SCHEMA
        
        # 项目信息
        self.project_name = "AI招聘知识图谱"
        self.project_version = "1.0.0"
        self.project_description = "基于2020-2026年AI招聘数据的知识图谱系统"
        
        # 年份范围
        self.data_year_start = 2020
        self.data_year_end = 2026
        
        # 薪资范围（用于异常检测）
        self.salary_min = 0
        self.salary_max = 1000000
        
        # 经验范围
        self.experience_min = 0
        self.experience_max = 50
        
        # 应用自定义配置
        self._apply_kwargs(kwargs)
    
    def _apply_kwargs(self, kwargs: Dict[str, Any]):
        """应用关键字参数"""
        for key, value in kwargs.items():
            # 检查是否为子配置
            if hasattr(self, key) and isinstance(getattr(self, key), 
                (Neo4jConfig, DataPathConfig, CleaningConfig, MappingConfig,
                 BuildConfig, APIConfig, QueryConfig, LogConfig)):
                sub_config = getattr(self, key)
                if isinstance(value, dict):
                    for sub_key, sub_value in value.items():
                        if hasattr(sub_config, sub_key):
                            setattr(sub_config, sub_key, sub_value)
            elif hasattr(self, key):
                setattr(self, key, value)
    
    # ==================== 环境变量加载 ====================
    
    @classmethod
    def from_env(cls, env_prefix: str = "KG_") -> 'Config':
        """
        从环境变量加载配置
        
        环境变量映射规则：
        - KG_NEO4J_URI → neo4j.uri
        - KG_NEO4J_USER → neo4j.username
        - KG_NEO4J_PASSWORD → neo4j.password
        - KG_NEO4J_DATABASE → neo4j.database
        - KG_DATA_RAW → data_path.raw_data
        - KG_API_PORT → api.port
        - KG_LOG_LEVEL → log.level
        
        Args:
            env_prefix: 环境变量前缀
            
        Returns:
            Config: 配置实例
        """
        config = cls()
        
        # 环境变量映射表
        env_map = {
            # Neo4j
            f"{env_prefix}NEO4J_URI": ("neo4j", "uri"),
            f"{env_prefix}NEO4J_USER": ("neo4j", "username"),
            f"{env_prefix}NEO4J_PASSWORD": ("neo4j", "password"),
            f"{env_prefix}NEO4J_DATABASE": ("neo4j", "database"),
            f"{env_prefix}NEO4J_POOL_SIZE": ("neo4j", "max_connection_pool_size"),
            
            # 数据路径
            f"{env_prefix}DATA_RAW": ("data_path", "raw_data"),
            f"{env_prefix}DATA_CLEAN": ("data_path", "clean_data"),
            f"{env_prefix}DATA_GRAPH": ("data_path", "graph_data"),
            f"{env_prefix}OUTPUT_DIR": ("data_path", "output"),
            
            # API
            f"{env_prefix}API_HOST": ("api", "host"),
            f"{env_prefix}API_PORT": ("api", "port"),
            f"{env_prefix}API_WORKERS": ("api", "workers"),
            
            # 查询
            f"{env_prefix}MAX_QUERY_RESULT": ("query", "max_query_result"),
            f"{env_prefix}CACHE_ENABLE": ("query", "enable_cache"),
            f"{env_prefix}CACHE_TTL": ("query", "cache_ttl_seconds"),
            
            # 日志
            f"{env_prefix}LOG_LEVEL": ("log", "level"),
            f"{env_prefix}LOG_FILE": ("log", "file"),
            
            # 构建
            f"{env_prefix}CLEAR_DB": ("build", "clear_database_before_build"),
            f"{env_prefix}NODE_BATCH_SIZE": ("build", "node_batch_size"),
            f"{env_prefix}RELATION_BATCH_SIZE": ("build", "relation_batch_size"),
            
            # 映射
            f"{env_prefix}EMBEDDING_THRESHOLD": ("mapping", "embedding_threshold"),
        }
        
        # 读取环境变量
        for env_key, (config_attr, sub_attr) in env_map.items():
            env_value = os.getenv(env_key)
            if env_value is not None:
                sub_config = getattr(config, config_attr)
                # 类型转换
                current_value = getattr(sub_config, sub_attr)
                if isinstance(current_value, bool):
                    env_value = env_value.lower() in ("true", "1", "yes")
                elif isinstance(current_value, int):
                    env_value = int(env_value)
                elif isinstance(current_value, float):
                    env_value = float(env_value)
                
                setattr(sub_config, sub_attr, env_value)
        
        return config
    
    # ==================== JSON文件加载 ====================
    
    @classmethod
    def from_json(cls, filepath: str) -> 'Config':
        """
        从JSON文件加载配置
        
        JSON格式示例：
        {
            "neo4j": {
                "uri": "bolt://localhost:7687",
                "username": "neo4j",
                "password": "<your-neo4j-password>"
            },
            "data_path": {
                "raw_data": "./data/raw/"
            },
            "api": {
                "port": 8080
            }
        }
        
        Args:
            filepath: JSON配置文件路径
            
        Returns:
            Config: 配置实例
        """
        with open(filepath, 'r', encoding='utf-8') as f:
            data = json.load(f)
        if not isinstance(data, dict):
            raise ValueError("配置文件顶层必须是JSON对象")

        # Reuse the same application path as keyword/update configuration.
        # The old bespoke loop handled nested sections but silently ignored
        # every scalar top-level option (for example data_year_start).
        return cls(**data)
    
    # ==================== 配置导出 ====================
    
    def to_dict(self, hide_secrets: bool = True) -> Dict[str, Any]:
        """
        导出配置为字典
        
        Args:
            hide_secrets: 是否隐藏敏感信息
            
        Returns:
            Dict: 配置字典
        """
        config_dict = {
            "project_name": self.project_name,
            "project_version": self.project_version,
            "neo4j": self.neo4j.to_dict() if hide_secrets else asdict(self.neo4j),
            "data_path": asdict(self.data_path),
            "cleaning": asdict(self.cleaning),
            "mapping": asdict(self.mapping),
            "build": asdict(self.build),
            "api": asdict(self.api),
            "query": asdict(self.query),
            "log": asdict(self.log),
            "node_labels": self.node_labels,
            "relation_types": self.relation_types,
            "data_year_start": self.data_year_start,
            "data_year_end": self.data_year_end,
        }
        return config_dict
    
    def to_json(self, filepath: str, hide_secrets: bool = True):
        """
        导出配置到JSON文件
        
        Args:
            filepath: 输出文件路径
            hide_secrets: 是否隐藏敏感信息
        """
        config_dict = self.to_dict(hide_secrets=hide_secrets)
        Path(filepath).parent.mkdir(parents=True, exist_ok=True)
        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(config_dict, f, ensure_ascii=False, indent=2)
    
    def save(self, filepath: str):
        """保存配置（同to_json）"""
        self.to_json(filepath)
    
    # ==================== 便捷属性 ====================
    
    # Neo4j便捷属性
    @property
    def NEO4J_URI(self) -> str:
        return self.neo4j.uri
    
    @property
    def NEO4J_USER(self) -> str:
        return self.neo4j.username
    
    @property
    def NEO4J_PASSWORD(self) -> str:
        return self.neo4j.password
    
    @property
    def NEO4J_DATABASE(self) -> str:
        return self.neo4j.database
    
    # 数据路径便捷属性
    @property
    def RAW_DATA_PATH(self) -> str:
        return self.data_path.raw_data
    
    @property
    def CLEAN_DATA_PATH(self) -> str:
        return self.data_path.clean_data
    
    @property
    def GRAPH_DATA_PATH(self) -> str:
        return self.data_path.graph_data
    
    @property
    def SCHEMA_FILE(self) -> str:
        return self.data_path.schema_file
    
    @property
    def LOG_PATH(self) -> str:
        return self.log.file
    
    # 查询便捷属性
    @property
    def MAX_QUERY_RESULT(self) -> int:
        return self.query.max_query_result
    
    # Schema便捷属性
    @property
    def NODE_LABELS(self) -> List[str]:
        return self.node_labels
    
    @property
    def RELATION_TYPES(self) -> List[str]:
        return self.relation_types
    
    # ==================== 工具方法 ====================
    
    def update(self, updates: Dict[str, Any]):
        """
        批量更新配置
        
        Args:
            updates: 更新字典
        """
        self._apply_kwargs(updates)
    
    def print_config(self, hide_secrets: bool = True):
        """打印当前配置"""
        config_dict = self.to_dict(hide_secrets=hide_secrets)
        print(json.dumps(config_dict, ensure_ascii=False, indent=2))
    
    def get_entity_schema(self, entity_type: str) -> Dict[str, Any]:
        """获取指定实体类型的Schema"""
        return self.entity_schema.get(entity_type, {})
    
    def get_relation_schema(self, relation_type: str) -> Dict[str, Any]:
        """获取指定关系类型的Schema"""
        return self.relation_schema.get(relation_type, {})
    
    def __repr__(self) -> str:
        return f"Config(neo4j={self.neo4j.uri}, api_port={self.api.port})"


# ==================== 全局配置实例 ====================

# 默认配置实例（优先从环境变量加载）
try:
    config = Config.from_env()
except Exception:
    config = Config()

# 如果存在.env文件，加载环境变量
try:
    from dotenv import load_dotenv
    env_file = PROJECT_ROOT / ".env"
    if env_file.exists():
        load_dotenv(env_file)
        config = Config.from_env()
except ImportError:
    pass


# ==================== 使用示例 ====================

if __name__ == "__main__":
    # 示例1：使用默认配置
    print("=" * 60)
    print("默认配置")
    print("=" * 60)
    default_config = Config()
    print(f"Neo4j URI: {default_config.NEO4J_URI}")
    print(f"数据目录: {default_config.RAW_DATA_PATH}")
    print(f"API端口: {default_config.api.port}")
    print(f"最大查询结果: {default_config.MAX_QUERY_RESULT}")
    
    # 示例2：使用环境变量
    print("\n" + "=" * 60)
    print("环境变量配置（设置KG_API_PORT=9090后）")
    print("=" * 60)
    os.environ["KG_API_PORT"] = "9090"
    env_config = Config.from_env()
    print(f"API端口: {env_config.api.port}")
    
    # 示例3：从JSON加载
    print("\n" + "=" * 60)
    print("JSON配置加载")
    print("=" * 60)
    sample_json = {
        "neo4j": {"uri": "bolt://192.168.1.100:7687"},
        "api": {"port": 8080},
        "query": {"max_query_result": 200}
    }
    # 保存示例配置
    sample_path = str(OUTPUT_DIR / "sample_config.json")
    with open(sample_path, 'w') as f:
        json.dump(sample_json, f, indent=2)
    
    json_config = Config.from_json(sample_path)
    print(f"Neo4j URI: {json_config.NEO4J_URI}")
    print(f"API端口: {json_config.api.port}")
    
    # 示例4：查看Schema
    print("\n" + "=" * 60)
    print("实体Schema")
    print("=" * 60)
    for label, schema in ENTITY_SCHEMA.items():
        print(f"\n[{label}]")
        print(f"  主键: {schema['primary_key']}")
        print(f"  必填: {schema['required_fields']}")
        print(f"  索引: {schema['indexes']}")
    
    # 示例5：导配置
    print("\n" + "=" * 60)
    print("导出配置（隐藏密码）")
    print("=" * 60)
    default_config.print_config()
    
    # 示例6：关系Schema
    print("\n" + "=" * 60)
    print("关系Schema")
    print("=" * 60)
    for rel, schema in RELATION_SCHEMA.items():
        print(f"\n[{rel}]")
        print(f"  方向: {schema['direction']}")
        print(f"  属性: {schema['properties']}")
