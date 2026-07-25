"""
实体关系抽取模块 - relation_extraction.py
从标准化招聘数据中抽取三元组，适配Neo4j知识图谱格式

功能：
1. 基于预定义Schema的关系抽取
2. 三元组格式标准化（支持带属性关系）
3. 实体ID自动生成与管理
4. 关系属性附加（publish_year、source、preferred等）
5. 空实体过滤与数据验证
6. 批量处理与统计报告
7. Neo4j Cypher语句生成

7类实体：Keyword, Company, Job, WorkPlace, Education, Experience, Skill
6种关系：RELEVANT_KEYWORD, RELEASE_JOB, WORK_AT, 
          NEED_EDUCATION, NEED_EXPERIENCE, REQUIRES

Author: 知识图谱团队
Version: 1.0.0
"""

import json
import re
import logging
import math
from typing import Dict, Iterable, Iterator, List, Tuple, Any, Optional, Set, Union
from dataclasses import dataclass, field
from collections import defaultdict
from enum import Enum
from pathlib import Path

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


# ==================== 枚举与常量定义 ====================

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
    RELEVANT_KEYWORD = "RELEVANT_KEYWORD"    # 岗位-关键词
    RELEASE_JOB = "RELEASE_JOB"              # 企业-发布-岗位
    WORK_AT = "WORK_AT"                      # 岗位-工作地点
    NEED_EDUCATION = "NEED_EDUCATION"        # 岗位-学历要求
    NEED_EXPERIENCE = "NEED_EXPERIENCE"      # 岗位-经验要求
    REQUIRES = "REQUIRES"                    # 岗位-技能要求


VALID_RELATION_TYPES = frozenset(relation.value for relation in RelationType)


# 关系定义表（头实体类型，尾实体类型，关系含义）
RELATION_DEFINITIONS = {
    RelationType.RELEVANT_KEYWORD: {
        "head_type": EntityType.JOB,
        "tail_type": EntityType.KEYWORD,
        "description": "岗位隶属于该人工智能关键词赛道",
        "has_properties": False,
        "direction": "Job-[:RELEVANT_KEYWORD]->Keyword"
    },
    RelationType.RELEASE_JOB: {
        "head_type": EntityType.COMPANY,
        "tail_type": EntityType.JOB,
        "description": "企业发布该招聘岗位",
        "has_properties": True,
        "properties": ["publish_year", "source"],
        "direction": "Company-[:RELEASE_JOB]->Job"
    },
    RelationType.WORK_AT: {
        "head_type": EntityType.JOB,
        "tail_type": EntityType.WORKPLACE,
        "description": "岗位的工作所在地",
        "has_properties": False,
        "direction": "Job-[:WORK_AT]->WorkPlace"
    },
    RelationType.NEED_EDUCATION: {
        "head_type": EntityType.JOB,
        "tail_type": EntityType.EDUCATION,
        "description": "岗位设置对应的学历门槛",
        "has_properties": False,
        "direction": "Job-[:NEED_EDUCATION]->Education"
    },
    RelationType.NEED_EXPERIENCE: {
        "head_type": EntityType.JOB,
        "tail_type": EntityType.EXPERIENCE,
        "description": "岗位要求对应工作经验",
        "has_properties": True,
        "properties": ["min_exp_year"],
        "direction": "Job-[:NEED_EXPERIENCE]->Experience"
    },
    RelationType.REQUIRES: {
        "head_type": EntityType.JOB,
        "tail_type": EntityType.SKILL,
        "description": "岗位要求求职者掌握对应技能",
        "has_properties": True,
        "properties": ["skill_level", "preferred", "post_year"],
        "direction": "Job-[:REQUIRES]->Skill"
    },
}


# ==================== 数据类定义 ====================

@dataclass(slots=True)
class Triple:
    """
    三元组数据结构
    
    格式: (head_entity, relation, tail_entity, properties)
    """
    head_entity: str           # 头实体名称
    relation: str              # 关系类型
    tail_entity: str           # 尾实体名称
    properties: Optional[Dict[str, Any]] = None  # 关系属性

    def __post_init__(self):
        """Normalize values so malformed scalar input cannot leak downstream."""
        self.head_entity = "" if self.head_entity is None else str(self.head_entity).strip()
        self.tail_entity = "" if self.tail_entity is None else str(self.tail_entity).strip()
        self.relation = "" if self.relation is None else str(self.relation).strip().upper()
        if self.properties is not None and not isinstance(self.properties, dict):
            self.properties = {}
    
    def to_tuple(self) -> Tuple:
        """转换为元组格式"""
        if self.properties:
            return (self.head_entity, self.relation, self.tail_entity, self.properties)
        return (self.head_entity, self.relation, self.tail_entity)
    
    def to_dict(self) -> Dict[str, Any]:
        """转换为字典格式"""
        result = {
            "head_entity": self.head_entity,
            "relation": self.relation,
            "tail_entity": self.tail_entity,
        }
        if self.properties:
            result["properties"] = self.properties
        return result
    
    def to_neo4j_format(self) -> Dict[str, Any]:
        """
        转换为Neo4j导入格式
        
        Returns:
            Dict: Neo4j兼容的三元组格式
        """
        return {
            "head": {
                "name": self.head_entity,
                "label": self._get_head_label()
            },
            "relation": {
                "type": self.relation,
                "properties": self.properties or {}
            },
            "tail": {
                "name": self.tail_entity,
                "label": self._get_tail_label()
            }
        }
    
    def _get_head_label(self) -> str:
        """获取头实体标签"""
        for rel_type, rel_def in RELATION_DEFINITIONS.items():
            if rel_type.value == self.relation:
                return rel_def["head_type"].value
        return "Entity"
    
    def _get_tail_label(self) -> str:
        """获取尾实体标签"""
        for rel_type, rel_def in RELATION_DEFINITIONS.items():
            if rel_type.value == self.relation:
                return rel_def["tail_type"].value
        return "Entity"
    
    def is_valid(self) -> bool:
        """验证三元组是否有效"""
        if not self.head_entity or not self.tail_entity:
            return False
        if self.relation not in VALID_RELATION_TYPES:
            return False
        return True


@dataclass
class EntityNode:
    """实体节点数据"""
    entity_id: str             # 实体唯一ID
    entity_type: EntityType    # 实体类型
    name: str                  # 实体名称
    properties: Dict[str, Any] = field(default_factory=dict)  # 实体属性
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "entity_id": self.entity_id,
            "entity_type": self.entity_type.value,
            "name": self.name,
            "properties": self.properties
        }
    
    def to_neo4j_node(self) -> Dict[str, Any]:
        """生成Neo4j节点创建语句参数"""
        return {
            "id": self.entity_id,
            "label": self.entity_type.value,
            "name": self.name,
            **self.properties
        }


@dataclass
class ExtractionStats:
    """抽取统计信息"""
    total_records: int = 0
    total_triples: int = 0
    valid_triples: int = 0
    skipped_triples: int = 0
    duplicate_triples: int = 0
    relation_stats: Dict[str, int] = field(default_factory=lambda: defaultdict(int))
    entity_stats: Dict[str, int] = field(default_factory=lambda: defaultdict(int))
    error_count: int = 0
    error_records: List[Dict[str, Any]] = field(default_factory=list)
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_records": self.total_records,
            "total_triples": self.total_triples,
            "valid_triples": self.valid_triples,
            "skipped_triples": self.skipped_triples,
            "duplicate_triples": self.duplicate_triples,
            "relation_stats": dict(self.relation_stats),
            "entity_stats": dict(self.entity_stats),
            "error_count": self.error_count,
        }


# ==================== ID生成器 ====================

class EntityIDGenerator:
    """实体ID生成器"""
    
    # 实体ID前缀映射
    PREFIX_MAP = {
        EntityType.KEYWORD: "K",
        EntityType.COMPANY: "C",
        EntityType.JOB: "J",
        EntityType.WORKPLACE: "P",
        EntityType.EDUCATION: "E",
        EntityType.EXPERIENCE: "EXP",
        EntityType.SKILL: "S",
    }
    
    def __init__(self):
        """初始化ID生成器"""
        self._counters: Dict[EntityType, int] = defaultdict(int)
        self._name_to_id: Dict[str, str] = {}  # 实体名称 → ID映射（用于去重）
        self._id_to_entity: Dict[str, EntityNode] = {}  # ID → 实体节点映射
    
    def generate_id(self, entity_type: EntityType, entity_name: str) -> str:
        """
        为实体生成唯一ID
        
        优先使用已有ID（相同类型+名称的实体共享ID）
        
        Args:
            entity_type: 实体类型
            entity_name: 实体名称
            
        Returns:
            str: 实体唯一ID
        """
        # 构建缓存键
        cache_key = f"{entity_type.value}:{entity_name}"
        
        # 检查是否已存在
        if cache_key in self._name_to_id:
            return self._name_to_id[cache_key]
        
        # 生成新ID
        self._counters[entity_type] += 1
        prefix = self.PREFIX_MAP.get(entity_type, "X")
        entity_id = f"{prefix}{self._counters[entity_type]:04d}"
        
        # 缓存
        self._name_to_id[cache_key] = entity_id
        
        return entity_id
    
    def register_entity(self, entity_id: str, entity_node: EntityNode):
        """注册实体节点"""
        self._id_to_entity[entity_id] = entity_node
    
    def get_entity(self, entity_id: str) -> Optional[EntityNode]:
        """获取实体节点"""
        return self._id_to_entity.get(entity_id)
    
    def get_all_entities(self) -> List[EntityNode]:
        """获取所有实体节点"""
        return list(self._id_to_entity.values())
    
    def get_entity_count(self) -> Dict[str, int]:
        """获取各类型实体数量"""
        counts = defaultdict(int)
        for entity in self._id_to_entity.values():
            counts[entity.entity_type.value] += 1
        return dict(counts)
    
    def clear(self):
        """清除缓存"""
        self._counters.clear()
        self._name_to_id.clear()
        self._id_to_entity.clear()


# ==================== 三元组抽取器 ====================

class RelationExtractor:
    """
    实体关系抽取器
    
    从标准化招聘数据中抽取三元组，
    支持批量处理和多种输出格式
    """
    
    def __init__(self, id_generator: Optional[EntityIDGenerator] = None,
                 track_entities: bool = True,
                 max_error_records: int = 1000,
                 deduplicate: bool = True):
        """
        初始化抽取器
        
        Args:
            id_generator: ID生成器实例（可选）
            track_entities: 是否同时保留实体节点；只需要三元组时可关闭以节省内存
            max_error_records: 内存中保留的错误样本上限
            deduplicate: 是否合并相同头实体、关系和尾实体的重复三元组
        """
        self.id_generator = id_generator or EntityIDGenerator()
        self.track_entities = track_entities
        self.max_error_records = max(0, int(max_error_records))
        self.deduplicate = bool(deduplicate)
        self.stats = ExtractionStats()
        self.triples: List[Triple] = []
        self.entities: Dict[str, EntityNode] = {}

    def _record_error(self, error: Dict[str, Any]):
        """Count every error while bounding retained diagnostic samples."""
        self.stats.error_count += 1
        if len(self.stats.error_records) < self.max_error_records:
            self.stats.error_records.append(error)

    @staticmethod
    def _clean_text(value: Any) -> str:
        """Return a stripped scalar string, treating null/NaN as missing."""
        if value is None:
            return ""
        if isinstance(value, float) and math.isnan(value):
            return ""
        text = value if isinstance(value, str) else str(value)
        return re.sub(r'\s+', ' ', text).strip()

    @classmethod
    def _as_text_list(cls, values: Any, split_slash: bool = False) -> List[str]:
        """Normalize a scalar/collection and split compound taxonomy values."""
        if values is None:
            return []
        if isinstance(values, (list, tuple, set)):
            raw_values: List[str] = []
            for value in values:
                raw_values.extend(cls._as_text_list(value, split_slash=split_slash))
        else:
            text = cls._clean_text(values)
            separator_pattern = r'[,，;；、|/]+' if split_slash else r'[,，;；、|]+'
            raw_values = [
                item.strip()
                for item in re.split(separator_pattern, text)
                if item.strip()
            ]

        result: List[str] = []
        seen: Set[str] = set()
        for value in raw_values:
            cleaned = cls._clean_text(value)
            key = cleaned.casefold()
            if cleaned and key not in seen:
                seen.add(key)
                result.append(cleaned)
        return result

    @staticmethod
    def _safe_int(value: Any) -> Optional[int]:
        if value is None or isinstance(value, bool):
            return None
        try:
            number = float(value)
            return int(number) if math.isfinite(number) else None
        except (TypeError, ValueError, OverflowError):
            return None

    @staticmethod
    def _safe_float(value: Any) -> Optional[float]:
        if value is None or isinstance(value, bool):
            return None
        try:
            number = float(value)
            return number if math.isfinite(number) else None
        except (TypeError, ValueError, OverflowError):
            return None
    
    def extract_from_record(self, record: Dict[str, Any]) -> List[Triple]:
        """
        从单条招聘记录中抽取所有三元组
        
        抽取流程：
        1. 验证必要字段
        2. 构建各类型实体
        3. 根据关系定义生成三元组
        4. 附加关系属性
        5. 过滤无效三元组
        
        Args:
            record: 标准化招聘记录字典
            
        Returns:
            List[Triple]: 三元组列表
        """
        triples: List[Triple] = []

        if not isinstance(record, dict):
            self._record_error({
                "record": str(record)[:200],
                "error": "记录必须是字典",
            })
            return triples
        
        # 提取关键字段
        job_name = self._clean_text(self._safe_get(record, ["job_name", "job"], ""))
        job_entity = self._clean_text(record.get("job_key")) or job_name
        company_name = self._clean_text(
            self._safe_get(record, ["company_name", "company"], "")
        )
        keyword_values = self._safe_get(record, ["ai_keywords"], None)
        if not keyword_values:
            keyword_values = self._safe_get(record, ["ai_keyword", "keyword"], "")
        ai_keywords = self._as_text_list(keyword_values, split_slash=True)
        city = self._clean_text(self._safe_get(record, ["city"], ""))
        district = self._clean_text(self._safe_get(record, ["district"], ""))
        work_address = self._clean_text(
            self._safe_get(record, ["work_address", "workplace"], "")
        )
        edu_require = self._clean_text(
            self._safe_get(record, ["edu_require", "education"], "")
        )
        exp_require = self._clean_text(
            self._safe_get(record, ["exp_require", "experience"], "")
        )
        exp_min_year = self._safe_float(self._safe_get(record, ["exp_min_year"], None))
        skills = self._safe_get(record, ["skills"], [])
        publish_year = self._safe_int(self._safe_get(record, ["publish_year"], None))
        source = self._clean_text(
            self._safe_get(record, ["data_source", "source"], "")
        )
        
        # 验证核心字段
        if not job_name:
            logger.warning("缺少岗位名称，跳过该记录")
            self._record_error({
                "record": str(record)[:200],
                "error": "缺少岗位名称"
            })
            return triples
        
        # 构建地点实体名称
        location_name = self._build_location_name(city, district, work_address)
        
        # ===== 关系1: RELEVANT_KEYWORD (Job -> Keyword) =====
        for ai_keyword in ai_keywords:
            triples.append(Triple(
                head_entity=job_entity,
                relation=RelationType.RELEVANT_KEYWORD.value,
                tail_entity=ai_keyword
            ))
            self._register_entity(EntityType.KEYWORD, ai_keyword)
        
        # ===== 关系2: RELEASE_JOB (Company -> Job) =====
        if company_name:
            props = {}
            if publish_year is not None:
                props["publish_year"] = publish_year
            if source:
                props["source"] = source
            
            triples.append(Triple(
                head_entity=company_name,
                relation=RelationType.RELEASE_JOB.value,
                tail_entity=job_entity,
                properties=props if props else None
            ))
            self._register_entity(EntityType.COMPANY, company_name)
        
        # ===== 关系3: WORK_AT (Job -> WorkPlace) =====
        if location_name:
            triples.append(Triple(
                head_entity=job_entity,
                relation=RelationType.WORK_AT.value,
                tail_entity=location_name
            ))
            self._register_entity(EntityType.WORKPLACE, location_name, {
                "city": city,
                "district": district,
                "work_address": work_address
            })
        
        # ===== 关系4: NEED_EDUCATION (Job -> Education) =====
        if edu_require and edu_require != "不限":
            triples.append(Triple(
                head_entity=job_entity,
                relation=RelationType.NEED_EDUCATION.value,
                tail_entity=edu_require
            ))
            self._register_entity(EntityType.EDUCATION, edu_require)
        
        # ===== 关系5: NEED_EXPERIENCE (Job -> Experience) =====
        if exp_require:
            exp_props = {}
            if exp_min_year is not None:
                exp_props["min_exp_year"] = exp_min_year
            
            triples.append(Triple(
                head_entity=job_entity,
                relation=RelationType.NEED_EXPERIENCE.value,
                tail_entity=str(exp_require),
                properties=exp_props if exp_props else None
            ))
            self._register_entity(EntityType.EXPERIENCE, str(exp_require), {
                "min_exp_year": exp_min_year
            })
        
        # ===== 关系6: REQUIRES (Job -> Skill) =====
        if skills:
            for skill_name in self._as_text_list(skills):
                # 构建REQUIRES关系属性
                skill_props = {}
                if publish_year is not None:
                    skill_props["post_year"] = publish_year

                # 从记录中提取技能等级和优先级（如果存在）
                if record.get("skill_level") is not None:
                    skill_props["skill_level"] = record["skill_level"]
                if record.get("preferred") is not None:
                    skill_props["preferred"] = record["preferred"]

                triples.append(Triple(
                    head_entity=job_entity,
                    relation=RelationType.REQUIRES.value,
                    tail_entity=skill_name,
                    properties=skill_props if skill_props else None
                ))
                self._register_entity(EntityType.SKILL, skill_name)
        
        # 注册Job实体
        job_properties = {
            k: v for k, v in record.items()
            if k not in ["skills"] and v is not None
        }
        job_properties.setdefault("job_name", job_name)
        self._register_entity(EntityType.JOB, job_entity, job_properties)
        
        return triples
    
    @classmethod
    def _merge_properties(cls, current: Optional[Dict[str, Any]],
                          incoming: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        """Commutatively merge properties for a duplicate relationship."""
        if not current and not incoming:
            return None
        merged = dict(current or {})
        for key, new_value in sorted((incoming or {}).items()):
            if new_value is None:
                continue
            old_value = merged.get(key)
            if old_value is None or old_value == new_value:
                merged[key] = new_value
                continue

            if key in {"publish_year", "post_year"}:
                old_number = cls._safe_int(old_value)
                new_number = cls._safe_int(new_value)
                if old_number is not None and new_number is not None:
                    merged[key] = max(old_number, new_number)
                    continue
            if isinstance(old_value, bool) and isinstance(new_value, bool):
                merged[key] = old_value or new_value
                continue

            # Keep a stable value independent of input file iteration order.
            old_key = json.dumps(old_value, ensure_ascii=False, sort_keys=True, default=str)
            new_key = json.dumps(new_value, ensure_ascii=False, sort_keys=True, default=str)
            merged[key] = old_value if old_key <= new_key else new_value
        return merged or None

    def iter_batch(self, records: Iterable[Dict[str, Any]]) -> Iterator[Triple]:
        """
        流式抽取三元组，避免在内存中保留完整结果集。
        
        Args:
            records: 标准化招聘记录列表

        Yields:
            Triple: 有效三元组
        """
        self.stats = ExtractionStats()
        self.triples = []
        self.entities = {}
        self.id_generator.clear()
        triple_index: Optional[Dict[Tuple[str, str, str], Triple]] = (
            {} if self.deduplicate else None
        )

        for i, record in enumerate(records):
            self.stats.total_records += 1
            try:
                record_triples = self.extract_from_record(record)

                for triple in record_triples:
                    if not triple.is_valid():
                        self.stats.skipped_triples += 1
                        continue
                    if triple_index is not None:
                        key = (triple.head_entity, triple.relation, triple.tail_entity)
                        existing = triple_index.get(key)
                        if existing is not None:
                            existing.properties = self._merge_properties(
                                existing.properties, triple.properties
                            )
                            self.stats.duplicate_triples += 1
                            continue
                        triple_index[key] = triple
                    else:
                        self.stats.total_triples += 1
                        self.stats.valid_triples += 1
                        yield triple
                    self.stats.relation_stats[triple.relation] += 1

            except Exception as e:
                logger.error(f"抽取第{i+1}条记录失败: {e}")
                self._record_error({
                    "index": i,
                    "error": str(e),
                    "record_preview": str(record)[:200]
                })
        
        # 更新实体统计
        self.stats.entity_stats = self.id_generator.get_entity_count()
        if triple_index is not None:
            self.stats.total_triples = len(triple_index)
            self.stats.valid_triples = len(triple_index)
            for triple in triple_index.values():
                yield triple
        
        logger.info(f"抽取完成: {self.stats.total_records}条记录 → "
                   f"{self.stats.total_triples}个三元组")

    def extract_batch(self, records: Iterable[Dict[str, Any]]) -> List[Triple]:
        """批量抽取并返回列表；海量数据优先使用 :meth:`iter_batch`."""
        triples = list(self.iter_batch(records))
        self.triples = triples
        return triples
    
    def _register_entity(self, entity_type: EntityType, entity_name: str, 
                         properties: Optional[Dict[str, Any]] = None):
        """
        注册实体节点
        
        Args:
            entity_type: 实体类型
            entity_name: 实体名称
            properties: 实体属性
        """
        if not self.track_entities:
            return

        entity_name = self._clean_text(entity_name)
        if not entity_name:
            return
        entity_id = self.id_generator.generate_id(entity_type, entity_name)
        
        if entity_id not in self.entities:
            node = EntityNode(
                entity_id=entity_id,
                entity_type=entity_type,
                name=entity_name,
                properties=properties or {}
            )
            self.entities[entity_id] = node
            self.id_generator.register_entity(entity_id, node)
        elif properties:
            # Preserve useful values discovered in later occurrences without
            # replacing an already populated value with a blank one.
            node = self.entities[entity_id]
            for key, value in properties.items():
                if value is not None and node.properties.get(key) in (None, ""):
                    node.properties[key] = value
    
    def _safe_get(self, record: Dict[str, Any], keys: List[str], default: Any = "") -> Any:
        """
        安全获取字段值
        
        按顺序尝试多个可能的字段名
        
        Args:
            record: 数据字典
            keys: 可能的字段名列表
            default: 默认值
            
        Returns:
            Any: 字段值
        """
        for key in keys:
            value = record.get(key)
            if value is None:
                continue
            if isinstance(value, float) and math.isnan(value):
                continue
            if isinstance(value, str) and not value.strip():
                continue
            return value
        return default
    
    def _build_location_name(self, city: str, district: str, 
                             work_address: str = "") -> str:
        """
        构建标准地点名称
        
        Args:
            city: 城市
            district: 区域
            work_address: 详细地址
            
        Returns:
            str: 标准地点名称（格式：城市-区域；缺少城市区域时回退到地址）
        """
        parts = []
        if city:
            parts.append(city.strip())
        if district:
            parts.append(district.strip())
        
        if not parts:
            if work_address:
                return work_address.strip()
            return ""
        
        # WorkPlace nodes are keyed by city/district in the node-building
        # stage.  Appending a street address here creates relationship targets
        # that do not exist and silently drops WORK_AT relationships.
        return "-".join(parts)
    
    def get_triples(self) -> List[Triple]:
        """获取所有三元组"""
        return self.triples
    
    def get_triples_as_tuples(self) -> List[Tuple]:
        """获取元组格式的三元组列表"""
        return [t.to_tuple() for t in self.triples]
    
    def get_triples_as_dicts(self) -> List[Dict[str, Any]]:
        """获取字典格式的三元组列表"""
        return [t.to_dict() for t in self.triples]
    
    def get_entities(self) -> List[EntityNode]:
        """获取所有实体节点"""
        return list(self.entities.values())
    
    def get_entities_by_type(self, entity_type: EntityType) -> List[EntityNode]:
        """按类型获取实体节点"""
        return [e for e in self.entities.values() if e.entity_type == entity_type]
    
    def get_neo4j_format(self) -> Dict[str, List[Dict[str, Any]]]:
        """
        获取Neo4j导入格式的数据
        
        Returns:
            Dict: 包含nodes和relations的字典
        """
        nodes = []
        relations = []
        
        for entity in self.entities.values():
            nodes.append(entity.to_neo4j_node())
        
        for triple in self.triples:
            # 查找头尾实体的ID
            head_id = self.id_generator.generate_id(
                self._get_entity_type_from_name(triple.head_entity, triple.relation, is_head=True),
                triple.head_entity
            )
            tail_id = self.id_generator.generate_id(
                self._get_entity_type_from_name(triple.tail_entity, triple.relation, is_head=False),
                triple.tail_entity
            )
            
            relations.append({
                "head_id": head_id,
                "relation_type": triple.relation,
                "tail_id": tail_id,
                "properties": triple.properties or {}
            })
        
        return {
            "nodes": nodes,
            "relations": relations
        }
    
    def _get_entity_type_from_name(self, name: str, relation: str, 
                                    is_head: bool) -> EntityType:
        """根据关系类型和位置推断实体类型"""
        for rel_type, rel_def in RELATION_DEFINITIONS.items():
            if rel_type.value == relation:
                return rel_def["head_type"] if is_head else rel_def["tail_type"]
        return EntityType.JOB  # 默认
    
    def get_stats(self) -> Dict[str, Any]:
        """获取抽取统计"""
        return self.stats.to_dict()
    
    def print_stats(self):
        """打印抽取统计报告"""
        stats = self.get_stats()
        print("\n" + "=" * 60)
        print("📊 关系抽取统计报告")
        print("=" * 60)
        print(f"处理记录数: {stats['total_records']}")
        print(f"生成三元组: {stats['total_triples']}")
        print(f"有效三元组: {stats['valid_triples']}")
        print(f"跳过三元组: {stats['skipped_triples']}")
        print(f"合并重复三元组: {stats['duplicate_triples']}")
        
        print(f"\n关系类型分布:")
        for rel, count in sorted(stats['relation_stats'].items(), 
                                 key=lambda x: x[1], reverse=True):
            pct = count / max(stats['valid_triples'], 1) * 100
            print(f"  {rel}: {count} ({pct:.1f}%)")
        
        print(f"\n实体类型分布:")
        for ent_type, count in stats['entity_stats'].items():
            print(f"  {ent_type}: {count}")
        
        if stats['error_count'] > 0:
            print(f"\n⚠️ 错误记录: {stats['error_count']}")
        print("-" * 60)
    
    def reset(self):
        """重置抽取器状态"""
        self.stats = ExtractionStats()
        self.triples = []
        self.entities = {}
        self.id_generator.clear()


# ==================== Neo4j Cypher生成器 ====================

class CypherGenerator:
    """
    Neo4j Cypher语句生成器
    
    将三元组转换为Cypher MERGE语句，
    支持批量节点创建和关系建立
    """

    @staticmethod
    def _property_key(key: Any) -> str:
        text = str(key)
        if re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]*', text):
            return text
        return "`" + text.replace("`", "``") + "`"

    @staticmethod
    def _literal(value: Any) -> str:
        if value is None:
            return "null"
        if isinstance(value, bool):
            return str(value).lower()
        if isinstance(value, (int, float)):
            if isinstance(value, float) and not math.isfinite(value):
                return "null"
            return str(value)
        if isinstance(value, (list, tuple, set)):
            return "[" + ", ".join(CypherGenerator._literal(v) for v in value) + "]"
        text = str(value).replace("\\", "\\\\").replace("'", "\\'")
        return f"'{text}'"
    
    @staticmethod
    def generate_node_cypher(entity: EntityNode) -> str:
        """
        生成节点创建Cypher语句
        
        Args:
            entity: 实体节点
            
        Returns:
            str: Cypher MERGE语句
        """
        label = entity.entity_type.value
        name_literal = CypherGenerator._literal(entity.name)
        # Identity and mutable metadata must be separated. Merging on every
        # property created a second node whenever (for example) a job's year
        # or a company's location changed between imports.
        set_parts = [
            f"n.{CypherGenerator._property_key(k)} = {CypherGenerator._literal(v)}"
            for k, v in entity.properties.items()
            if k != "name" and v is not None
        ]
        set_clause = "\nSET " + ", ".join(set_parts) if set_parts else ""
        return f"MERGE (n:{label} {{name: {name_literal}}}){set_clause} RETURN n"
    
    @staticmethod
    def generate_relation_cypher(triple: Triple, 
                                  id_generator: EntityIDGenerator) -> str:
        """
        生成关系创建Cypher语句
        
        Args:
            triple: 三元组
            id_generator: ID生成器
            
        Returns:
            str: Cypher MERGE语句
        """
        # 获取关系定义
        try:
            relation_type = RelationType(triple.relation)
        except ValueError as exc:
            raise ValueError(f"未知关系类型: {triple.relation}") from exc
        rel_def = RELATION_DEFINITIONS[relation_type]
        head_label = rel_def["head_type"].value
        tail_label = rel_def["tail_type"].value

        set_parts = [
            f"r.{CypherGenerator._property_key(k)} = {CypherGenerator._literal(v)}"
            for k, v in (triple.properties or {}).items()
            if v is not None
        ]
        set_clause = "\nSET " + ", ".join(set_parts) if set_parts else ""
        
        cypher = (
            f"MATCH (h:{head_label} {{name: {CypherGenerator._literal(triple.head_entity)}}})\n"
            f"MATCH (t:{tail_label} {{name: {CypherGenerator._literal(triple.tail_entity)}}})\n"
            f"MERGE (h)-[r:{triple.relation}]->(t){set_clause}"
        )
        
        return cypher
    
    @staticmethod
    def generate_batch_cypher(triples: List[Triple], 
                               entities: List[EntityNode],
                               id_generator: EntityIDGenerator) -> str:
        """
        生成批量Cypher语句
        
        Args:
            triples: 三元组列表
            entities: 实体节点列表
            id_generator: ID生成器
            
        Returns:
            str: 完整的Cypher脚本
        """
        lines = []
        lines.append("// ===== 节点创建 =====")
        lines.append("")
        
        # 按类型分组创建节点
        entities_by_type = defaultdict(list)
        for entity in entities:
            entities_by_type[entity.entity_type].append(entity)
        
        for entity_type, entity_list in entities_by_type.items():
            lines.append(f"// {entity_type.value} 节点 ({len(entity_list)}个)")
            for entity in entity_list:
                lines.append(CypherGenerator.generate_node_cypher(entity) + ";")
            lines.append("")
        
        lines.append("// ===== 关系创建 =====")
        lines.append("")
        
        # 按类型分组创建关系
        relations_by_type = defaultdict(list)
        for triple in triples:
            relations_by_type[triple.relation].append(triple)
        
        for rel_type, rel_triples in relations_by_type.items():
            lines.append(f"// {rel_type} 关系 ({len(rel_triples)}个)")
            for triple in rel_triples:
                lines.append(CypherGenerator.generate_relation_cypher(triple, id_generator) + ";")
            lines.append("")
        
        return "\n".join(lines)


# ==================== 批量处理管道 ====================

class ExtractionPipeline:
    """
    关系抽取管道
    
    整合抽取、验证、输出全流程
    """
    
    def __init__(self):
        self.extractor = RelationExtractor()
        self.cypher_generator = CypherGenerator()
    
    def run(self, records: List[Dict[str, Any]], 
            output_format: str = "triples") -> Any:
        """
        执行完整抽取管道
        
        Args:
            records: 标准化招聘记录列表
            output_format: 输出格式
                - "triples": Triple对象列表
                - "tuples": 元组列表
                - "dicts": 字典列表
                - "neo4j": Neo4j导入格式
                - "cypher": Cypher语句
                
        Returns:
            Any: 指定格式的输出
        """
        logger.info("=" * 50)
        logger.info("开始关系抽取管道")
        logger.info("=" * 50)
        
        # 抽取三元组
        triples = self.extractor.extract_batch(records)
        
        # 打印统计
        self.extractor.print_stats()
        
        # 按格式输出
        if output_format == "triples":
            return triples
        elif output_format == "tuples":
            return self.extractor.get_triples_as_tuples()
        elif output_format == "dicts":
            return self.extractor.get_triples_as_dicts()
        elif output_format == "neo4j":
            return self.extractor.get_neo4j_format()
        elif output_format == "cypher":
            entities = self.extractor.get_entities()
            return self.cypher_generator.generate_batch_cypher(
                triples, entities, self.extractor.id_generator
            )
        else:
            return triples
    
    def save_to_json(self, output_path: str, format_type: str = "dicts"):
        """保存结果到JSON文件"""
        if format_type in {"triples", "dicts"}:
            data = self.extractor.get_triples_as_dicts()
        elif format_type == "tuples":
            data = self.extractor.get_triples_as_tuples()
        elif format_type == "neo4j":
            data = self.extractor.get_neo4j_format()
        else:
            raise ValueError(f"不支持的JSON输出格式: {format_type}")

        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        
        logger.info(f"结果保存至: {output_path}")
    
    def save_cypher(self, output_path: str):
        """保存Cypher脚本到文件"""
        cypher = self.cypher_generator.generate_batch_cypher(
            self.extractor.triples,
            self.extractor.get_entities(),
            self.extractor.id_generator
        )
        
        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
        with open(output_path, 'w', encoding='utf-8') as f:
            f.write(cypher)
        
        logger.info(f"Cypher脚本保存至: {output_path}")


# ==================== 便捷函数 ====================

def extract_triples_from_record(record: Dict[str, Any]) -> List[Tuple]:
    """
    从单条记录抽取三元组（便捷函数）
    
    Args:
        record: 标准化招聘记录
        
    Returns:
        List[Tuple]: 元组格式的三元组列表
    """
    extractor = RelationExtractor()
    triples = extractor.extract_from_record(record)
    return [t.to_tuple() for t in triples if t.is_valid()]


def batch_extract_triples(records: List[Dict[str, Any]]) -> List[Tuple]:
    """
    批量抽取三元组（便捷函数）
    
    Args:
        records: 标准化招聘记录列表
        
    Returns:
        List[Tuple]: 元组格式的三元组列表
    """
    pipeline = ExtractionPipeline()
    return pipeline.run(records, output_format="tuples")


# ==================== 使用示例与测试 ====================

if __name__ == "__main__":
    # ===== 示例1：单条记录抽取 =====
    print("=" * 60)
    print("示例1：单条招聘记录三元组抽取")
    print("=" * 60)
    
    sample_record = {
        "ai_keyword": "大数据分析",
        "company_name": "牧原肉食品有限公司",
        "job_name": "行情分析师 (MJ011153)",
        "city": "南阳",
        "district": "内乡县",
        "edu_require": "本科",
        "exp_require": "不限",
        "exp_min_year": 0.0,
        "skills": ["SQL", "Python"],
        "publish_year": 2022,
        "data_source": "平台4"
    }
    
    triples = extract_triples_from_record(sample_record)
    print(f"\n抽取到 {len(triples)} 个三元组:")
    for t in triples:
        if len(t) == 4:
            print(f"  ({t[0]}) -[:{t[1]}]-> ({t[2]}) {t[3]}")
        else:
            print(f"  ({t[0]}) -[:{t[1]}]-> ({t[2]})")
    
    # ===== 示例2：批量抽取 =====
    print("\n" + "=" * 60)
    print("示例2：批量招聘记录三元组抽取")
    print("=" * 60)
    
    test_records = [
        {
            "ai_keyword": "智能客服",
            "company_name": "阳光数智科技有限责任公司",
            "job_name": "Java开发工程师（智能客服方向）",
            "city": "北京",
            "district": "通州区",
            "edu_require": "本科",
            "exp_require": "5年及以上",
            "exp_min_year": 5.0,
            "skills": ["Java", "Python", "Spring-AI", "MySQL", "Redis"],
            "publish_year": 2026,
            "data_source": "平台2",
            "min_salary": 20000,
            "max_salary": 30000
        },
        {
            "ai_keyword": "机器学习",
            "company_name": "华为技术有限公司",
            "job_name": "高级算法工程师",
            "city": "深圳",
            "district": "南山区",
            "edu_require": "硕士",
            "exp_require": "3-5年",
            "exp_min_year": 3.0,
            "skills": ["Python", "PyTorch", "TensorFlow", "MindSpore"],
            "publish_year": 2025,
            "data_source": "平台10"
        },
        {
            "ai_keyword": "大数据分析",
            "company_name": "牧原肉食品有限公司",
            "job_name": "行情分析师 (MJ011153)",
            "city": "南阳",
            "district": "内乡县",
            "edu_require": "本科",
            "exp_require": "不限",
            "exp_min_year": 0.0,
            "skills": ["SQL", "Python", "pandas"],
            "publish_year": 2022,
            "data_source": "平台4"
        }
    ]
    
    # 使用管道模式
    pipeline = ExtractionPipeline()
    neo4j_data = pipeline.run(test_records, output_format="neo4j")
    
    print(f"\n节点数: {len(neo4j_data['nodes'])}")
    print(f"关系数: {len(neo4j_data['relations'])}")
    
    print("\n节点列表:")
    for node in neo4j_data["nodes"]:
        print(f"  [{node['label']}] {node['name']} (ID: {node['id']})")
    
    print("\n关系列表:")
    for rel in neo4j_data["relations"]:
        props_str = f" {rel['properties']}" if rel['properties'] else ""
        print(f"  ({rel['head_id']}) -[:{rel['relation_type']}{props_str}]-> ({rel['tail_id']})")
    
    # ===== 示例3：Cypher脚本生成 =====
    print("\n" + "=" * 60)
    print("示例3：Cypher脚本生成（预览）")
    print("=" * 60)
    
    cypher = pipeline.run(test_records, output_format="cypher")
    print(cypher[:800])
    print("...")
    
    # ===== 示例4：完整输出格式对比 =====
    print("\n" + "=" * 60)
    print("示例4：多种输出格式")
    print("=" * 60)
    
    extractor = RelationExtractor()
    extractor.extract_batch(test_records)
    
    # 元组格式
    tuples = extractor.get_triples_as_tuples()
    print(f"\n1. 元组格式 (前3条):")
    for t in tuples[:3]:
        print(f"   {t}")
    
    # 字典格式
    dicts = extractor.get_triples_as_dicts()
    print(f"\n2. 字典格式 (前3条):")
    for d in dicts[:3]:
        print(f"   {json.dumps(d, ensure_ascii=False)}")
    
    # 统计
    extractor.print_stats()
