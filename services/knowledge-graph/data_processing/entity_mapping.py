"""
实体映射模块 - entity_mapping.py
将非标准化实体映射到预先构建的标准知识库，消除同义词歧义

功能：
1. 词典规则匹配 - 精确匹配同义词集合
2. Embedding向量相似度匹配 - 模糊匹配长文本/口语化描述
3. 标准知识库管理 - 加载/更新/导出标准实体库
4. 新实体发现 - 未匹配实体自动记录待审核列表
5. 四大实体类型支持 - 技能、学历、地域、AI关键词

映射策略（分优先级）：
- 优先词典匹配：快速、准确
- 其次向量匹配：处理模糊/长文本
- 兜底新实体记录：人工审核扩充

Author: 知识图谱团队
Version: 1.0.0
"""

import json
import re
import logging
import hashlib
import math
from typing import Dict, List, Tuple, Any, Optional, Set, Union
from dataclasses import dataclass, field, asdict
from collections import defaultdict
from enum import Enum
from pathlib import Path
import warnings
import datetime

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


# ==================== 类型定义 ====================

class EntityType(str, Enum):
    """实体类型枚举"""
    SKILL = "skill"              # 技能实体
    EDUCATION = "education"       # 学历实体
    LOCATION = "location"         # 地域实体
    KEYWORD = "keyword"           # AI关键词实体
    CERTIFICATION = "certification"  # 证书实体


class MatchMethod(str, Enum):
    """匹配方法枚举"""
    DICTIONARY = "dictionary"     # 词典匹配
    EMBEDDING = "embedding"       # 向量相似度匹配
    UNMATCHED = "unmatched"       # 未匹配


@dataclass
class MappingResult:
    """实体映射结果"""
    original: str                          # 原始实体名称
    standard: str                          # 标准实体名称
    entity_type: EntityType                # 实体类型
    match_method: MatchMethod              # 匹配方法
    confidence: float = 1.0                # 匹配置信度 (0-1)
    synonyms_matched: Optional[str] = None # 匹配到的同义词
    metadata: Dict[str, Any] = field(default_factory=dict)  # 额外元数据
    
    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


@dataclass
class MappingStats:
    """映射统计信息"""
    total_entities: int = 0
    dictionary_matched: int = 0
    embedding_matched: int = 0
    unmatched: int = 0
    entity_type_stats: Dict[str, Dict[str, int]] = field(
        default_factory=lambda: defaultdict(lambda: defaultdict(int))
    )
    unmapped_list: List[Dict[str, Any]] = field(default_factory=list)
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_entities": self.total_entities,
            "dictionary_matched": self.dictionary_matched,
            "embedding_matched": self.embedding_matched,
            "unmatched": self.unmatched,
            # Convert both defaultdict levels.  Keeping an inner defaultdict
            # here makes consumers such as dataclasses.asdict/json encoders
            # fail in surprising ways on some Python versions.
            "entity_type_stats": {
                str(entity_type): dict(type_stats)
                for entity_type, type_stats in self.entity_type_stats.items()
            },
            "unmapped_count": len(self.unmapped_list),
            "unmatched_occurrences": self.unmatched,
        }


# ==================== 标准知识库管理 ====================

class StandardKnowledgeBase:
    """
    标准知识库管理器
    
    功能：
    - 加载/保存标准实体库
    - 管理同义词集合
    - 支持增量更新
    - 导出知识库快照
    """
    
    def __init__(self, knowledge_base_path: Optional[str] = None):
        """
        初始化知识库
        
        Args:
            knowledge_base_path: 标准知识库JSON文件路径
        """
        # 标准实体库结构: {entity_type: {standard_name: [synonyms]}}
        self.knowledge_base: Dict[str, Dict[str, List[str]]] = {
            EntityType.SKILL.value: {},
            EntityType.EDUCATION.value: {},
            EntityType.LOCATION.value: {},
            EntityType.KEYWORD.value: {},
            EntityType.CERTIFICATION.value: {},
        }
        
        # 反向索引: {entity_type: {synonym_lower: standard_name}}
        self.reverse_index: Dict[str, Dict[str, str]] = {
            EntityType.SKILL.value: {},
            EntityType.EDUCATION.value: {},
            EntityType.LOCATION.value: {},
            EntityType.KEYWORD.value: {},
            EntityType.CERTIFICATION.value: {},
        }
        
        # 标准实体集合（用于向量匹配）
        self.standard_entities: Dict[str, List[str]] = {
            EntityType.SKILL.value: [],
            EntityType.EDUCATION.value: [],
            EntityType.LOCATION.value: [],
            EntityType.KEYWORD.value: [],
            EntityType.CERTIFICATION.value: [],
        }
        
        # 加载预置知识库
        self._load_preset_knowledge()
        
        # 加载外部知识库（如果提供）
        if knowledge_base_path:
            self.load_from_file(knowledge_base_path)
        
        # 构建反向索引
        self._build_reverse_index()
    
    def _load_preset_knowledge(self):
        """加载预置的标准知识库"""
        
        # ===== 技能实体标准库 =====
        self.knowledge_base[EntityType.SKILL.value] = {
            # 编程语言
            "Python": [
                "python", "py", "python3", "python语言", "python编程",
                "python开发", "python脚本"
            ],
            "Java": [
                "java", "j2ee", "j2se", "javaee", "javase",
                "java语言", "java开发", "java编程", "java框架"
            ],
            "JavaScript": [
                "javascript", "js", "node.js", "nodejs",
                "javascript语言", "js脚本", "前端js"
            ],
            "TypeScript": [
                "typescript", "ts", "typescript语言"
            ],
            "C++": [
                "c++", "cpp", "cplusplus", "c++语言", "c++开发",
                "c++编程"
            ],
            "C#": [
                "c#", "csharp", "c#语言", "c#开发", ".net"
            ],
            "Go": [
                "go", "golang", "go语言", "go开发", "go编程"
            ],
            "Rust": [
                "rust", "rust语言", "rust开发"
            ],
            "SQL": [
                "sql", "sql语言", "sql查询", "sql数据库"
            ],
            "Shell": [
                "shell", "bash", "shell脚本", "bash脚本",
                "linux shell", "命令行脚本"
            ],
            
            # AI框架/深度学习框架
            "PyTorch": [
                "pytorch", "torch", "pytorch框架",
                "pytorch深度学习框架", "pytorch库",
                "torch框架", "pytorch模型"
            ],
            "TensorFlow": [
                "tensorflow", "tf", "tensorflow框架",
                "tensorflow深度学习", "tf框架",
                "google tensorflow"
            ],
            "MindSpore": [
                "mindspore", "华为自研mindspore框架",
                "mindspore框架", "昇思mindspore",
                "华为mindspore", "mindspore ai框架"
            ],
            "PaddlePaddle": [
                "paddlepaddle", "paddle", "百度paddlepaddle",
                "飞桨", "paddlepaddle框架", "飞桨框架"
            ],
            "Keras": [
                "keras", "keras框架", "keras库"
            ],
            "Scikit-learn": [
                "scikit-learn", "sklearn", "scikit learn",
                "sklearn库", "scikit-learn库"
            ],
            "XGBoost": [
                "xgboost", "xgb", "xgboost框架",
                "xgboost模型", "xgb模型"
            ],
            "LightGBM": [
                "lightgbm", "lgb", "lightgbm框架",
                "lightgbm模型", "微软lightgbm"
            ],
            
            # LLM/大模型框架
            "LangChain": [
                "langchain", "lang-chain", "langchain框架",
                "langchain库", "langchain开发", "lc"
            ],
            "LangGraph": [
                "langgraph", "lang-graph", "langgraph框架",
                "langgraph库"
            ],
            "LlamaIndex": [
                "llamaindex", "llama-index", "llamaindex框架",
                "llama索引"
            ],
            "Spring-AI": [
                "spring-ai", "springai", "spring人工智能框架",
                "spring ai框架", "spring-ai框架"
            ],
            "HuggingFace": [
                "huggingface", "hugging face", "huggingface库",
                "huggingface框架", "hf"
            ],
            
            # AI模型/算法
            "Transformer": [
                "transformer", "transformers", "transformer模型",
                "transformer架构", "transformers库"
            ],
            "BERT": [
                "bert", "bert模型", "bert预训练",
                "google bert"
            ],
            "GPT": [
                "gpt", "gpt模型", "openai gpt",
                "gpt系列"
            ],
            "LLaMA": [
                "llama", "llama模型", "meta llama",
                "llama系列"
            ],
            "TTS": [
                "tts", "t-ts", "语音合成", "text to speech",
                "tts模型", "语音合成模型"
            ],
            "ASR": [
                "asr", "语音识别", "automatic speech recognition",
                "asr模型", "语音识别模型"
            ],
            "OCR": [
                "ocr", "光学字符识别", "ocr模型",
                "文字识别"
            ],
            "NLP": [
                "nlp", "自然语言处理", "nlp模型",
                "自然语言理解", "nlp算法"
            ],
            "CV": [
                "cv", "计算机视觉", "cv模型",
                "图像识别", "视觉算法"
            ],
            
            # 数据库
            "MySQL": [
                "mysql", "mysql数据库", "mysql关系型数据库"
            ],
            "PostgreSQL": [
                "postgresql", "pg", "postgresql数据库",
                "pg数据库"
            ],
            "MongoDB": [
                "mongodb", "mongo", "mongodb数据库",
                "mongo数据库", "文档数据库"
            ],
            "Redis": [
                "redis", "redis缓存", "redis数据库",
                "缓存redis"
            ],
            "Elasticsearch": [
                "elasticsearch", "es", "elastic", "es搜索引擎",
                "elasticsearch搜索引擎", "elk", "es数据库"
            ],
            "Oracle": [
                "oracle", "oracle数据库", "甲骨文数据库"
            ],
            "SQLite": [
                "sqlite", "sqlite数据库", "轻量数据库sqlite"
            ],
            "Hive": [
                "hive", "hive数据仓库", "apache hive"
            ],
            "HBase": [
                "hbase", "hbase数据库", "apache hbase"
            ],
            "Neo4j": [
                "neo4j", "neo4j图数据库", "图数据库neo4j"
            ],
            
            # 消息队列/中间件
            "Kafka": [
                "kafka", "kafka消息队列", "apache kafka",
                "kafka中间件"
            ],
            "RabbitMQ": [
                "rabbitmq", "rabbit mq", "rabbitmq消息队列"
            ],
            "RocketMQ": [
                "rocketmq", "rocket mq", "rocketmq消息队列"
            ],
            
            # 容器/云原生
            "Docker": [
                "docker", "docker容器", "docker容器化"
            ],
            "Kubernetes": [
                "kubernetes", "k8s", "k8s集群",
                "kubernetes容器编排", "k8s编排"
            ],
            
            # 大数据
            "Hadoop": [
                "hadoop", "hadoop生态", "hadoop大数据",
                "apache hadoop"
            ],
            "Spark": [
                "spark", "spark大数据", "apache spark",
                "spark计算"
            ],
            "Flink": [
                "flink", "flink流处理", "apache flink",
                "flink实时计算"
            ],
            
            # 云平台
            "AWS": [
                "aws", "亚马逊云", "amazon web services",
                "aws云服务"
            ],
            "Azure": [
                "azure", "微软云", "microsoft azure",
                "azure云平台"
            ],
            "阿里云": [
                "阿里云", "aliyun", "alibaba cloud",
                "阿里云计算"
            ],
            "腾讯云": [
                "腾讯云", "tencent cloud", "腾讯云计算"
            ],
            "华为云": [
                "华为云", "huawei cloud", "华为云计算"
            ],
            
            # 昇腾/Ascend
            "Ascend-AI": [
                "ascend", "昇腾", "昇腾ai", "ascend-ai",
                "华为昇腾", "昇腾芯片", "ascend芯片",
                "昇腾处理器", "ascend处理器", "华为ascend"
            ],
            
            # 开发工具
            "Git": [
                "git", "git版本控制", "git版本管理"
            ],
            "SVN": [
                "svn", "svn版本控制", "subversion"
            ],
            "Jenkins": [
                "jenkins", "jenkins ci", "jenkins持续集成"
            ],
            "Maven": [
                "maven", "maven构建", "apache maven"
            ],
            
            # 操作系统
            "Linux": [
                "linux", "linux系统", "linux操作系统",
                "linux环境"
            ],
            
            # Web框架
            "Spring": [
                "spring", "spring框架", "spring boot",
                "springboot", "spring mvc", "springmvc"
            ],
            "Spring Boot": [
                "springboot", "spring-boot", "spring boot框架"
            ],
            "Spring Cloud": [
                "springcloud", "spring-cloud", "spring cloud框架"
            ],
            "MyBatis": [
                "mybatis", "mybatis框架", "mybatis orm"
            ],
            "Django": [
                "django", "django框架", "python django"
            ],
            "Flask": [
                "flask", "flask框架", "python flask"
            ],
            "FastAPI": [
                "fastapi", "fast api", "fastapi框架"
            ],
            "Vue.js": [
                "vue", "vuejs", "vue.js", "vue框架",
                "vue前端框架", "vue3"
            ],
            "React": [
                "react", "reactjs", "react.js",
                "react框架", "react前端"
            ],
            "Angular": [
                "angular", "angularjs", "angular框架",
                "angular前端"
            ],
            
            # 数据科学
            "NumPy": [
                "numpy", "numpy库", "python numpy"
            ],
            "Pandas": [
                "pandas", "pandas库", "python pandas"
            ],
            "Matplotlib": [
                "matplotlib", "matplotlib库", "python matplotlib"
            ],
            
            # 业务能力
            "智能客服开发": [
                "智能客服", "智能客服系统开发", "客服系统开发",
                "智能客服平台"
            ],
            "大数据分析": [
                "大数据分析", "大数据处理", "大数据开发",
                "大数据平台"
            ],
            "舆情分析": [
                "舆情分析", "舆情监控", "舆情系统",
                "舆情数据分析"
            ],
            "推荐系统": [
                "推荐系统", "推荐算法", "个性化推荐",
                "推荐引擎"
            ],
            "风控模型": [
                "风控模型", "风险控制", "风控系统",
                "风控算法"
            ],
        }
        
        # ===== 学历实体标准库 =====
        self.knowledge_base[EntityType.EDUCATION.value] = {
            "不限": [
                "不限", "学历不限", "无学历要求", "无"
            ],
            "高中": [
                "高中", "高中及以上", "高中以上", "高中学历"
            ],
            "中专": [
                "中专", "中技", "中专及以上", "中专以上",
                "中专学历", "中技学历"
            ],
            "大专": [
                "大专", "专科", "大专及以上", "大专以上",
                "专科学历", "大专学历", "专科及以上"
            ],
            "本科": [
                "本科", "学士", "本科学历", "大学本科"
            ],
            "本科及以上": [
                "本科及以上", "本科以上", "学士及以上",
                "本科或以上", "本科含以上", "本科及其以上"
            ],
            "硕士": [
                "硕士", "硕士研究生", "硕士学位", "硕士学历"
            ],
            "硕士及以上": [
                "硕士及以上", "硕士以上", "硕士研究生及以上",
                "硕士或以上"
            ],
            "博士": [
                "博士", "博士研究生", "博士学位", "博士学历"
            ],
        }
        
        # ===== 地域实体标准库 =====
        self.knowledge_base[EntityType.LOCATION.value] = {
            # 北京
            "北京-朝阳区": [
                "北京朝阳", "朝阳区-北京", "北京·朝阳区",
                "朝阳区", "北京朝阳区"
            ],
            "北京-海淀区": [
                "北京海淀", "海淀区-北京", "北京·海淀区",
                "海淀区", "北京海淀区"
            ],
            "北京-通州区": [
                "北京通州", "通州区-北京", "北京·通州区",
                "通州区", "北京通州区", "通州"
            ],
            "北京-大兴区": [
                "北京大兴", "大兴区-北京", "北京·大兴区",
                "大兴区", "北京大兴区"
            ],
            "北京-昌平区": [
                "北京昌平", "昌平区-北京", "北京·昌平区",
                "昌平区", "北京昌平区"
            ],
            
            # 上海
            "上海-浦东新区": [
                "上海浦东", "浦东新区-上海", "上海·浦东新区",
                "浦东新区", "上海浦东新区", "浦东"
            ],
            "上海-徐汇区": [
                "上海徐汇", "徐汇区-上海", "上海·徐汇区",
                "徐汇区", "上海徐汇区"
            ],
            
            # 深圳
            "深圳-南山区": [
                "深圳南山", "南山区-深圳", "深圳·南山区",
                "南山区", "深圳南山区", "南山"
            ],
            "深圳-福田区": [
                "深圳福田", "福田区-深圳", "深圳·福田区",
                "福田区", "深圳福田区"
            ],
            "深圳-宝安区": [
                "深圳宝安", "宝安区-深圳", "深圳·宝安区",
                "宝安区", "深圳宝安区"
            ],
            
            # 广州
            "广州-天河区": [
                "广州天河", "天河区-广州", "广州·天河区",
                "天河区", "广州天河区"
            ],
            
            # 杭州
            "杭州-西湖区": [
                "杭州西湖", "西湖区-杭州", "杭州·西湖区",
                "西湖区", "杭州西湖区"
            ],
            "杭州-余杭区": [
                "杭州余杭", "余杭区-杭州", "杭州·余杭区",
                "余杭区", "杭州余杭区"
            ],
            
            # 成都
            "成都-高新区": [
                "成都高新", "高新区-成都", "成都·高新区",
                "成都高新区", "成都高新南区"
            ],
            
            # 武汉
            "武汉-洪山区": [
                "武汉洪山", "洪山区-武汉", "武汉·洪山区",
                "洪山区", "武汉洪山区"
            ],
            "武汉-光谷": [
                "武汉光谷", "光谷-武汉", "武汉·光谷",
                "光谷", "东湖高新区"
            ],
            
            # 南京
            "南京-江宁区": [
                "南京江宁", "江宁区-南京", "南京·江宁区",
                "江宁区", "南京江宁区"
            ],
            
            # 其他城市
            "郑州-金水区": [
                "郑州金水", "金水区-郑州", "郑州·金水区",
                "金水区", "郑州金水区"
            ],
            "西安-雁塔区": [
                "西安雁塔", "雁塔区-西安", "西安·雁塔区",
                "雁塔区", "西安雁塔区"
            ],
            "合肥-高新区": [
                "合肥高新", "高新区-合肥", "合肥·高新区",
                "合肥高新区"
            ],
            "长沙-岳麓区": [
                "长沙岳麓", "岳麓区-长沙", "长沙·岳麓区",
                "岳麓区", "长沙岳麓区"
            ],
        }
        
        # ===== AI关键词实体标准库 =====
        self.knowledge_base[EntityType.KEYWORD.value] = {
            "智能客服": [
                "智能客服", "智能客服系统", "智能客服平台",
                "ai客服", "人工智能客服", "智慧客服"
            ],
            "机器学习": [
                "机器学习", "机器学习算法", "机器学习模型",
                "machine learning", "ml"
            ],
            "深度学习": [
                "深度学习", "深度学习算法", "深度学习模型",
                "deep learning", "dl"
            ],
            "自然语言处理": [
                "自然语言处理", "nlp", "自然语言理解",
                "自然语言生成", "文本处理"
            ],
            "计算机视觉": [
                "计算机视觉", "cv", "图像识别",
                "视觉算法", "图像处理"
            ],
            "语音识别": [
                "语音识别", "asr", "语音识别技术",
                "语音转文字"
            ],
            "语音合成": [
                "语音合成", "tts", "文字转语音",
                "语音合成技术"
            ],
            "推荐系统": [
                "推荐系统", "推荐算法", "个性化推荐",
                "推荐引擎", "智能推荐"
            ],
            "大数据分析": [
                "大数据分析", "大数据", "大数据处理",
                "大数据平台", "数据分析"
            ],
            "数据挖掘": [
                "数据挖掘", "数据挖掘算法", "数据挖掘技术",
                "data mining"
            ],
            "知识图谱": [
                "知识图谱", "知识图谱构建", "知识图谱应用",
                "knowledge graph"
            ],
            "大模型": [
                "大模型", "大语言模型", "llm",
                "大规模语言模型", "大模型应用"
            ],
            "AIGC": [
                "aigc", "ai生成", "人工智能生成",
                "生成式ai", "生成式人工智能"
            ],
            "自动驾驶": [
                "自动驾驶", "无人驾驶", "自动驾驶技术",
                "智能驾驶"
            ],
            "人机交互": [
                "人机交互", "人机交互技术", "hci",
                "人机界面"
            ],
            "区块链": [
                "区块链", "区块链技术", "blockchain",
                "分布式账本"
            ],
            "云计算": [
                "云计算", "云服务", "cloud computing",
                "云平台"
            ],
            "边缘计算": [
                "边缘计算", "边缘计算技术", "edge computing",
                "边缘智能"
            ],
            "物联网": [
                "物联网", "iot", "物联网技术",
                "物联网平台"
            ],
            "机器人": [
                "机器人", "机器人技术", "智能机器人",
                "robotics"
            ],
        }
        
        # ===== 证书实体标准库 =====
        self.knowledge_base[EntityType.CERTIFICATION.value] = {
            "PMP": [
                "pmp", "pmp认证", "项目管理专业人士",
                "pmp证书"
            ],
            "AWS认证": [
                "aws认证", "aws证书", "亚马逊云认证",
                "aws certified"
            ],
            "CPA": [
                "cpa", "注册会计师", "cpa证书"
            ],
            "CFA": [
                "cfa", "特许金融分析师", "cfa证书"
            ],
            "软考": [
                "软考", "计算机技术与软件专业技术资格",
                "软考证书", "计算机软考"
            ],
        }
    
    def _build_reverse_index(self):
        """构建反向索引（同义词→标准实体）"""
        for entity_type, entities in self.knowledge_base.items():
            self.reverse_index[entity_type] = {}
            self.standard_entities[entity_type] = []
            
            for standard_name, synonyms in entities.items():
                self.standard_entities[entity_type].append(standard_name)
                
                # 标准实体自身也加入索引
                self.reverse_index[entity_type][standard_name.lower().strip()] = standard_name
                
                # 同义词加入索引
                for syn in synonyms:
                    key = syn.lower().strip()
                    self.reverse_index[entity_type][key] = standard_name
        
        logger.info(f"反向索引构建完成")
        for entity_type in EntityType:
            count = len(self.standard_entities[entity_type.value])
            logger.info(f"  {entity_type.value}: {count} 个标准实体")
    
    def load_from_file(self, filepath: str):
        """从JSON文件加载知识库"""
        try:
            with open(filepath, 'r', encoding='utf-8') as f:
                data = json.load(f)
            
            for entity_type, entities in data.items():
                if entity_type in self.knowledge_base:
                    self.knowledge_base[entity_type].update(entities)
            
            self._build_reverse_index()
            logger.info(f"从文件加载知识库: {filepath}")
        except Exception as e:
            logger.error(f"加载知识库文件失败: {e}")
    
    def save_to_file(self, filepath: str):
        """保存知识库到JSON文件"""
        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(self.knowledge_base, f, ensure_ascii=False, indent=2)
        logger.info(f"知识库保存至: {filepath}")
    
    def add_entity(self, entity_type: EntityType, standard_name: str, 
                   synonyms: List[str]):
        """添加新实体到知识库"""
        if not isinstance(entity_type, EntityType):
            entity_type = EntityType(entity_type)
        standard_name = str(standard_name).strip()
        if not standard_name:
            raise ValueError("standard_name must not be empty")
        if isinstance(synonyms, str):
            synonyms = [synonyms]

        if standard_name not in self.knowledge_base[entity_type.value]:
            self.knowledge_base[entity_type.value][standard_name] = []
        
        for syn in synonyms:
            cleaned_synonym = str(syn).strip()
            if (cleaned_synonym and
                    cleaned_synonym not in self.knowledge_base[entity_type.value][standard_name]):
                self.knowledge_base[entity_type.value][standard_name].append(cleaned_synonym)
        
        self._build_reverse_index()
        logger.info(f"添加实体: [{entity_type.value}] {standard_name} -> {synonyms}")
    
    def dictionary_lookup(self, entity_name: str, entity_type: EntityType) -> Optional[str]:
        """
        词典匹配查找
        
        Args:
            entity_name: 待匹配实体名称
            entity_type: 实体类型
            
        Returns:
            Optional[str]: 标准实体名称，未匹配返回None
        """
        # 1. 精确匹配（清理后的文本）
        cleaned = entity_name.lower().strip()
        cleaned = re.sub(r'\s+', ' ', cleaned)
        
        if cleaned in self.reverse_index[entity_type.value]:
            return self.reverse_index[entity_type.value][cleaned]
        
        # 2. 去除常见后缀后匹配
        suffixes = [
            '框架', '库', '数据库', '系统', '平台', '技术',
            '模型', '算法', '语言', '工具', '引擎', '服务',
            '组件', '中间件', '缓存', '队列', '处理器',
            '芯片', '模块', '平台', '环境', '体系'
        ]
        
        for suffix in suffixes:
            if cleaned.endswith(suffix):
                stripped = cleaned[:-len(suffix)].strip()
                if stripped in self.reverse_index[entity_type.value]:
                    return self.reverse_index[entity_type.value][stripped]
        
        # 3. 去除前缀后匹配
        prefixes = ['华为', '百度', '阿里', '腾讯', 'apache', 'google']
        for prefix in prefixes:
            if cleaned.startswith(prefix.lower()):
                stripped = cleaned[len(prefix):].strip()
                if stripped in self.reverse_index[entity_type.value]:
                    return self.reverse_index[entity_type.value][stripped]
        
        return None
    
    def get_standard_entities(self, entity_type: EntityType) -> List[str]:
        """获取指定类型的所有标准实体"""
        return self.standard_entities[entity_type.value]
    
    def get_all_standard_entities(self) -> Dict[str, List[str]]:
        """获取所有标准实体"""
        return dict(self.standard_entities)


# ==================== 向量相似度匹配器 ====================

class EmbeddingMatcher:
    """
    基于Embedding向量的相似度匹配器
    
    使用文本向量模型计算语义相似度，
    支持可选的本地模型和API模式
    """
    
    def __init__(self, 
                 model_name: str = "BAAI/bge-small-zh-v1.5",
                 threshold: float = 0.75,
                 use_api: bool = False,
                 api_url: Optional[str] = None,
                 api_key: Optional[str] = None):
        """
        初始化向量匹配器
        
        Args:
            model_name: 向量模型名称
            threshold: 相似度阈值（0-1）
            use_api: 是否使用API模式
            api_url: API地址
            api_key: API密钥
        """
        self.threshold = threshold
        self.use_api = use_api
        self.api_url = api_url
        self.api_key = api_key
        
        self.model = None
        self.embeddings_cache: Dict[str, List[float]] = {}
        
        if not use_api:
            self._init_local_model(model_name)
        else:
            logger.info(f"使用API模式进行向量匹配: {api_url}")
    
    def _init_local_model(self, model_name: str):
        """初始化本地向量模型"""
        try:
            from sentence_transformers import SentenceTransformer
            self.model = SentenceTransformer(model_name)
            logger.info(f"本地向量模型加载成功: {model_name}")
        except ImportError:
            logger.warning("sentence-transformers未安装，回退到伪向量模式")
            self.model = None
        except Exception as e:
            logger.error(f"模型加载失败: {e}")
            self.model = None
    
    def _get_embedding(self, text: str) -> List[float]:
        """
        获取文本的向量表示
        
        Args:
            text: 输入文本
            
        Returns:
            List[float]: 向量表示
        """
        # 检查缓存
        cache_key = hashlib.md5(text.encode('utf-8')).hexdigest()
        if cache_key in self.embeddings_cache:
            return self.embeddings_cache[cache_key]
        
        if self.use_api and self.api_url:
            embedding = self._get_embedding_api(text)
        elif self.model:
            embedding = self.model.encode(text, normalize_embeddings=True).tolist()
        else:
            # 回退：使用字符级简单哈希向量
            embedding = self._fallback_embedding(text)
        
        self.embeddings_cache[cache_key] = embedding
        return embedding
    
    def _get_embedding_api(self, text: str) -> List[float]:
        """通过API获取向量"""
        import requests
        
        try:
            headers = {"Content-Type": "application/json"}
            if self.api_key:
                headers["Authorization"] = f"Bearer {self.api_key}"
            
            response = requests.post(
                self.api_url,
                json={"input": text},
                headers=headers,
                timeout=10
            )
            if response.status_code == 200:
                return response.json()["data"][0]["embedding"]
            else:
                logger.error(f"API请求失败: {response.status_code}")
                return self._fallback_embedding(text)
        except Exception as e:
            logger.error(f"API请求异常: {e}")
            return self._fallback_embedding(text)
    
    def _fallback_embedding(self, text: str) -> List[float]:
        """
        回退伪向量方法（基于字符ngram的Jaccard相似度）
        
        当模型不可用时使用
        """
        # 生成2-gram特征
        text = text.lower()
        ngrams = set()
        for i in range(len(text) - 1):
            ngrams.add(text[i:i+2])
        
        # 简单哈希映射到固定维度
        dim = 128
        vector = [0.0] * dim
        for ng in ngrams:
            # Python's built-in hash is salted per process, so it can map the
            # same input to different entities on every run.  A stable digest
            # keeps fallback matching reproducible.
            digest = hashlib.blake2b(ng.encode("utf-8"), digest_size=8).digest()
            idx = int.from_bytes(digest, byteorder="big") % dim
            vector[idx] += 1
        
        # 归一化
        norm = math.sqrt(math.fsum(value * value for value in vector))
        if norm > 0:
            vector = [value / norm for value in vector]
        
        return vector
    
    def cosine_similarity(self, vec1: List[float], vec2: List[float]) -> float:
        """使用标准库计算余弦相似度。"""
        if len(vec1) != len(vec2) or not vec1:
            return 0.0
        try:
            v1 = [float(value) for value in vec1]
            v2 = [float(value) for value in vec2]
        except (TypeError, ValueError, OverflowError):
            return 0.0
        if (not all(math.isfinite(value) for value in v1) or
                not all(math.isfinite(value) for value in v2)):
            return 0.0

        dot_product = math.fsum(left * right for left, right in zip(v1, v2))
        norm1 = math.sqrt(math.fsum(value * value for value in v1))
        norm2 = math.sqrt(math.fsum(value * value for value in v2))
        if norm1 == 0 or norm2 == 0:
            return 0.0

        # Floating-point rounding can put an otherwise valid result a few ulps
        # outside cosine similarity's documented [-1, 1] range.
        return max(-1.0, min(1.0, dot_product / (norm1 * norm2)))
    
    def find_best_match(self, entity_name: str, 
                        candidates: List[str]) -> Tuple[Optional[str], float]:
        """
        在候选列表中找到最佳匹配
        
        Args:
            entity_name: 待匹配实体
            candidates: 候选标准实体列表
            
        Returns:
            Tuple[Optional[str], float]: (最佳匹配实体, 相似度)
        """
        if not candidates:
            return None, 0.0
        
        # 获取待匹配实体的向量
        query_vec = self._get_embedding(entity_name)
        
        best_match = None
        best_score = 0.0
        
        for candidate in candidates:
            candidate_vec = self._get_embedding(candidate)
            score = self.cosine_similarity(query_vec, candidate_vec)
            
            if score > best_score:
                best_score = score
                best_match = candidate
        
        if best_score >= self.threshold:
            return best_match, best_score
        
        return None, best_score
    
    def precompute_embeddings(self, entities: List[str]):
        """预计算实体向量（加速批量匹配）"""
        for entity in entities:
            self._get_embedding(entity)
        logger.info(f"预计算 {len(entities)} 个实体向量完成")
    
    def clear_cache(self):
        """清除向量缓存"""
        self.embeddings_cache.clear()


# ==================== 实体映射引擎 ====================

class EntityMapper:
    """
    实体映射引擎
    
    整合词典匹配和向量匹配两种策略，
    支持批量映射和增量学习
    """
    
    def __init__(self, 
                 knowledge_base_path: Optional[str] = None,
                 embedding_threshold: float = 0.75,
                 use_embedding_for: Optional[List[EntityType]] = None):
        """
        初始化实体映射器
        
        Args:
            knowledge_base_path: 知识库文件路径
            embedding_threshold: 向量相似度阈值
            use_embedding_for: 使用向量匹配的实体类型（默认仅SKILL和KEYWORD）
        """
        self.kb = StandardKnowledgeBase(knowledge_base_path)
        self.embedding_matcher = EmbeddingMatcher(threshold=embedding_threshold)
        
        # 默认仅对技能和关键词使用向量匹配
        if use_embedding_for is None:
            use_embedding_for = [EntityType.SKILL, EntityType.KEYWORD]
        self.use_embedding_for = use_embedding_for
        
        # 统计信息
        self.stats = MappingStats()
        
        # 待审核新实体列表
        self.pending_entities: Dict[str, List[Dict[str, Any]]] = defaultdict(list)
        self._pending_index: Dict[Tuple[str, str], Dict[str, Any]] = {}

        # Mapping is heavily repetitive in recruitment data (for example,
        # only a few dozen education values occur in hundreds of thousands of
        # rows).  Cache the decision, while still recording occurrence stats.
        self._mapping_cache: Dict[Tuple[str, str], MappingResult] = {}
        
        # 预计算标准实体向量
        self._precompute_embeddings()
    
    def _precompute_embeddings(self):
        """预计算所有需要向量匹配的标准实体向量"""
        all_entities = []
        for entity_type in self.use_embedding_for:
            entities = self.kb.get_standard_entities(entity_type)
            all_entities.extend(entities)
        
        if all_entities:
            self.embedding_matcher.precompute_embeddings(all_entities)
    
    @staticmethod
    def _clean_entity_name(entity_name: Any) -> str:
        """Convert supported scalar input to a normalized, non-null string."""
        if entity_name is None:
            return ""
        if isinstance(entity_name, float) and entity_name != entity_name:  # NaN
            return ""
        text = entity_name if isinstance(entity_name, str) else str(entity_name)
        return re.sub(r'\s+', ' ', text).strip()

    @staticmethod
    def split_entity_values(values: Any) -> List[str]:
        """Split a scalar or collection on common Chinese/ASCII separators."""
        if values is None:
            return []
        if isinstance(values, (list, tuple, set)):
            parts: List[str] = []
            for value in values:
                parts.extend(EntityMapper.split_entity_values(value))
            return parts

        text = EntityMapper._clean_entity_name(values)
        if not text:
            return []
        return [
            part.strip()
            for part in re.split(r'[,，;；、|/]+', text)
            if part.strip()
        ]

    def _record_result(self, result: MappingResult, cleaned_name: str):
        """Update occurrence statistics and the unique pending-entity list."""
        method = result.match_method
        entity_type = result.entity_type.value

        if method == MatchMethod.DICTIONARY:
            self.stats.dictionary_matched += 1
            self.stats.entity_type_stats[entity_type]["dictionary"] += 1
            return
        if method == MatchMethod.EMBEDDING:
            self.stats.embedding_matched += 1
            self.stats.entity_type_stats[entity_type]["embedding"] += 1
            return

        self.stats.unmatched += 1
        self.stats.entity_type_stats[entity_type]["unmatched"] += 1
        if not cleaned_name:
            return

        pending_key = (entity_type, cleaned_name.casefold())
        pending = self._pending_index.get(pending_key)
        if pending is not None:
            pending["occurrence_count"] += 1
            return

        pending = {
            "original": result.original,
            "cleaned": cleaned_name,
            "entity_type": entity_type,
            "first_seen": datetime.datetime.now().isoformat(timespec="seconds"),
            "occurrence_count": 1,
        }
        self._pending_index[pending_key] = pending
        self.pending_entities[entity_type].append(pending)
        self.stats.unmapped_list.append(pending)

    @staticmethod
    def _copy_cached_result(cached: MappingResult, original: str,
                            cleaned_name: str) -> MappingResult:
        return MappingResult(
            original=original,
            standard=cached.standard,
            entity_type=cached.entity_type,
            match_method=cached.match_method,
            confidence=cached.confidence,
            synonyms_matched=(cleaned_name
                              if cached.match_method == MatchMethod.DICTIONARY
                              else cached.synonyms_matched),
            metadata=dict(cached.metadata),
        )

    def map_entity(self, entity_name: Any, entity_type: EntityType) -> MappingResult:
        """
        映射单个实体到标准实体
        
        映射策略（分优先级）：
        1. 词典精确匹配
        2. 向量相似度匹配（仅限指定类型）
        3. 新实体记录
        
        Args:
            entity_name: 待映射实体名称
            entity_type: 实体类型
            
        Returns:
            MappingResult: 映射结果
        """
        if not isinstance(entity_type, EntityType):
            entity_type = EntityType(entity_type)

        self.stats.total_entities += 1

        original_name = self._clean_entity_name(entity_name)
        cleaned_name = original_name
        # Preserve unknown entities exactly as cleaned.  A case-folded cache
        # made the chosen spelling depend on which source row happened to be
        # processed first (for example AI产品 vs ai产品).
        cache_key = (entity_type.value, cleaned_name)
        cached = self._mapping_cache.get(cache_key)
        if cached is not None:
            result = self._copy_cached_result(cached, original_name, cleaned_name)
            self._record_result(result, cleaned_name)
            return result

        if not cleaned_name:
            result = MappingResult(
                original=original_name,
                standard="",
                entity_type=entity_type,
                match_method=MatchMethod.UNMATCHED,
                confidence=0.0
            )
            self._mapping_cache[cache_key] = result
            self._record_result(result, cleaned_name)
            return result
        
        # 策略1：词典匹配
        dict_result = self.kb.dictionary_lookup(cleaned_name, entity_type)
        if dict_result:
            result = MappingResult(
                original=original_name,
                standard=dict_result,
                entity_type=entity_type,
                match_method=MatchMethod.DICTIONARY,
                confidence=1.0,
                synonyms_matched=cleaned_name
            )
            self._mapping_cache[cache_key] = result
            self._record_result(result, cleaned_name)
            return result
        
        # 策略2：向量相似度匹配（仅限指定类型）
        if entity_type in self.use_embedding_for:
            candidates = self.kb.get_standard_entities(entity_type)
            best_match, score = self.embedding_matcher.find_best_match(
                cleaned_name, candidates
            )
            
            if best_match:
                result = MappingResult(
                    original=original_name,
                    standard=best_match,
                    entity_type=entity_type,
                    match_method=MatchMethod.EMBEDDING,
                    confidence=round(score, 4)
                )
                self._mapping_cache[cache_key] = result
                self._record_result(result, cleaned_name)
                return result
        
        # 策略3：未匹配，记录待审核
        result = MappingResult(
            original=original_name,
            standard=cleaned_name,  # 保留原名
            entity_type=entity_type,
            match_method=MatchMethod.UNMATCHED,
            confidence=0.0
        )
        self._mapping_cache[cache_key] = result
        self._record_result(result, cleaned_name)
        return result
    
    def map_entities_batch(self, entities: List[str], 
                           entity_type: EntityType) -> List[MappingResult]:
        """
        批量映射实体
        
        Args:
            entities: 待映射实体列表
            entity_type: 实体类型
            
        Returns:
            List[MappingResult]: 映射结果列表
        """
        results = []
        for entity in entities:
            result = self.map_entity(entity, entity_type)
            results.append(result)
        return results
    
    def map_skill(self, skill_name: str) -> str:
        """
        映射技能实体（便捷方法）
        
        Args:
            skill_name: 技能名称
            
        Returns:
            str: 标准技能名称
        """
        result = self.map_entity(skill_name, EntityType.SKILL)
        return result.standard
    
    def map_skills_batch(self, skills: List[str]) -> List[str]:
        """
        批量映射技能
        
        Args:
            skills: 技能列表
            
        Returns:
            List[str]: 标准技能列表（去重）
        """
        seen = set()
        unique_skills = []
        
        for skill in skills:
            standard = self.map_skill(skill)
            if standard and standard.lower() not in seen:
                seen.add(standard.lower())
                unique_skills.append(standard)
        
        return unique_skills
    
    def map_education(self, edu_text: str) -> str:
        """映射学历实体"""
        result = self.map_entity(edu_text, EntityType.EDUCATION)
        return result.standard
    
    def map_location(self, location_text: str) -> str:
        """映射地域实体"""
        result = self.map_entity(location_text, EntityType.LOCATION)
        return result.standard
    
    def map_keyword(self, keyword_text: Any) -> str:
        """映射AI关键词实体"""
        result = self.map_entity(keyword_text, EntityType.KEYWORD)
        return result.standard

    def map_keywords_batch(self, keywords: Any) -> List[str]:
        """Split, map, and order-deduplicate one or more AI keywords."""
        mapped: List[str] = []
        seen: Set[str] = set()
        for keyword in self.split_entity_values(keywords):
            standard = self.map_keyword(keyword)
            key = standard.casefold()
            if standard and key not in seen:
                seen.add(key)
                mapped.append(standard)
        return mapped
    
    def get_stats(self) -> Dict[str, Any]:
        """获取映射统计"""
        return self.stats.to_dict()
    
    def get_pending_entities(self) -> Dict[str, List[Dict[str, Any]]]:
        """获取待审核实体列表"""
        return {
            entity_type: [dict(item) for item in items]
            for entity_type, items in self.pending_entities.items()
        }
    
    def export_pending_entities(self, filepath: str):
        """导出待审核实体到文件"""
        Path(filepath).parent.mkdir(parents=True, exist_ok=True)
        with open(filepath, 'w', encoding='utf-8') as f:
            json.dump(self.get_pending_entities(), f, ensure_ascii=False, indent=2)
        logger.info(f"待审核实体导出至: {filepath}")
    
    def print_stats(self):
        """打印映射统计报告"""
        stats = self.get_stats()
        print("\n" + "=" * 60)
        print("📊 实体映射统计报告")
        print("=" * 60)
        print(f"总实体数: {stats['total_entities']}")
        print(f"词典匹配: {stats['dictionary_matched']} "
              f"({stats['dictionary_matched']/max(stats['total_entities'],1)*100:.1f}%)")
        print(f"向量匹配: {stats['embedding_matched']} "
              f"({stats['embedding_matched']/max(stats['total_entities'],1)*100:.1f}%)")
        print(f"未匹配: {stats['unmatched']} "
              f"({stats['unmatched']/max(stats['total_entities'],1)*100:.1f}%)")
        print(f"\n各实体类型统计:")
        for entity_type, type_stats in stats['entity_type_stats'].items():
            print(f"  {entity_type}: 词典={type_stats.get('dictionary',0)}, "
                  f"向量={type_stats.get('embedding',0)}, "
                  f"未匹配={type_stats.get('unmatched',0)}")
        print(f"\n待审核新实体: {stats['unmapped_count']}")
        print("-" * 60)
    
    def add_to_knowledge_base(self, entity_type: EntityType, 
                              standard_name: str, original_name: str):
        """
        将新实体添加到知识库
        
        Args:
            entity_type: 实体类型
            standard_name: 标准名称
            original_name: 原始名称（作为同义词添加）
        """
        if not isinstance(entity_type, EntityType):
            entity_type = EntityType(entity_type)
        cleaned_original = self._clean_entity_name(original_name)
        self.kb.add_entity(entity_type, standard_name, [cleaned_original])

        # A knowledge-base update can change both exact and embedding matches.
        # Keeping old decisions made incremental learning appear successful
        # while subsequent lookups still returned the cached unmatched value.
        self._mapping_cache.clear()

        pending_key = (entity_type.value, cleaned_original.casefold())
        resolved = self._pending_index.pop(pending_key, None)
        if resolved is not None:
            self.pending_entities[entity_type.value] = [
                item for item in self.pending_entities[entity_type.value]
                if item is not resolved
            ]
            self.stats.unmapped_list = [
                item for item in self.stats.unmapped_list if item is not resolved
            ]

        # 更新向量缓存
        self._precompute_embeddings()
    
    def save_knowledge_base(self, filepath: str):
        """保存知识库"""
        self.kb.save_to_file(filepath)


# ==================== 便捷函数 ====================

def create_default_mapper() -> EntityMapper:
    """创建默认配置的实体映射器"""
    return EntityMapper(
        embedding_threshold=0.75,
        use_embedding_for=[EntityType.SKILL, EntityType.KEYWORD]
    )


def map_skill_list(skills: List[str], 
                   mapper: Optional[EntityMapper] = None) -> List[str]:
    """
    映射技能列表（便捷函数）
    
    Args:
        skills: 原始技能列表
        mapper: 映射器实例（可选，不提供则自动创建）
        
    Returns:
        List[str]: 标准化技能列表
    """
    if mapper is None:
        mapper = create_default_mapper()
    return mapper.map_skills_batch(skills)


# ==================== 使用示例与测试 ====================

if __name__ == "__main__":
    # ===== 示例1：技能实体映射 =====
    print("=" * 60)
    print("示例1：技能实体映射")
    print("=" * 60)
    
    mapper = EntityMapper()
    
    test_skills = [
        "PyTorch", "torch", "pytorch框架",
        "python", "PYTHON", "Python语言",
        "mysql数据库", "MySQL",
        "ES", "Elasticsearch", "elk",
        "昇腾", "昇腾AI", "华为昇腾", "Ascend-AI",
        "langchain", "LangChain框架",
        "k8s", "Kubernetes",
        "spring-ai", "SpringAI",
        "bert模型", "BERT",
    ]
    
    print("\n技能映射结果:")
    for skill in test_skills:
        result = mapper.map_entity(skill, EntityType.SKILL)
        method_icon = {
            MatchMethod.DICTIONARY: "📖",
            MatchMethod.EMBEDDING: "🧮",
            MatchMethod.UNMATCHED: "❓"
        }
        print(f"  {method_icon[result.match_method]} "
              f"'{skill}' → '{result.standard}' "
              f"(方法: {result.match_method.value}, 置信度: {result.confidence})")
    
    # ===== 示例2：批量技能映射 =====
    print("\n" + "=" * 60)
    print("示例2：批量技能映射（去重）")
    print("=" * 60)
    
    raw_skills = ["Python", "python", "PYTHON", "Spring‑AI", "LangChain", 
                  "MySQL", "mysql", "ES", "Elasticsearch", "昇腾AI"]
    
    cleaned_skills = mapper.map_skills_batch(raw_skills)
    print(f"原始技能 ({len(raw_skills)}个): {raw_skills}")
    print(f"标准技能 ({len(cleaned_skills)}个): {cleaned_skills}")
    
    # ===== 示例3：学历实体映射 =====
    print("\n" + "=" * 60)
    print("示例3：学历实体映射")
    print("=" * 60)
    
    test_educations = [
        "本科", "本科及以上", "本科以上", 
        "硕士", "硕士研究生", "硕士及以上",
        "大专", "专科学历", "不限"
    ]
    
    for edu in test_educations:
        standard = mapper.map_education(edu)
        print(f"  '{edu}' → '{standard}'")
    
    # ===== 示例4：地域实体映射 =====
    print("\n" + "=" * 60)
    print("示例4：地域实体映射")
    print("=" * 60)
    
    test_locations = [
        "北京通州", "通州区-北京", "北京·通州区",
        "深圳南山", "南山区-深圳",
        "北京海淀区", "海淀区"
    ]
    
    for loc in test_locations:
        standard = mapper.map_location(loc)
        print(f"  '{loc}' → '{standard}'")
    
    # ===== 示例5：AI关键词映射 =====
    print("\n" + "=" * 60)
    print("示例5：AI关键词实体映射")
    print("=" * 60)
    
    test_keywords = [
        "智能客服系统", "智能客服平台",
        "nlp", "自然语言处理",
        "cv", "计算机视觉",
        "大语言模型", "llm"
    ]
    
    for kw in test_keywords:
        standard = mapper.map_keyword(kw)
        print(f"  '{kw}' → '{standard}'")
    
    # ===== 示例6：统计报告 =====
    print("\n" + "=" * 60)
    mapper.print_stats()
    
    # ===== 示例7：待审核实体 =====
    print("\n" + "=" * 60)
    print("示例7：待审核新实体")
    print("=" * 60)
    
    # 模拟一些未匹配的实体
    new_entities = ["Mojo语言", "CrewAI框架", "Groq芯片"]
    for entity in new_entities:
        mapper.map_skill(entity)
    
    pending = mapper.get_pending_entities()
    if pending.get("skill"):
        print("技能类待审核实体:")
        for item in pending["skill"]:
            print(f"  - {item['original']} (清洗后: {item['cleaned']})")
    
    # ===== 示例8：知识库扩展 =====
    print("\n" + "=" * 60)
    print("示例8：添加新实体到知识库")
    print("=" * 60)
    
    mapper.add_to_knowledge_base(
        EntityType.SKILL, 
        "Mojo", 
        "Mojo语言"
    )
    
    # 验证新添加的实体能否被识别
    result = mapper.map_entity("Mojo语言", EntityType.SKILL)
    print(f"  'Mojo语言' → '{result.standard}' (方法: {result.match_method.value})")
