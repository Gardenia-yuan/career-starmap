"""
知识图谱关系构建模块 - build_relations.py
将三元组数据批量创建为Neo4j图数据库关系

功能：
1. 6种预定义关系的批量创建
2. MERGE语法实现幂等（防重复创建关系）
3. 关系属性完整挂载（publish_year、source、min_exp_year等）
4. 实体标签自动匹配
5. UNWIND批量执行优化
6. 关系验证与统计
7. 支持带属性和不带属性两种三元组格式

上游：relation_extraction.py 输出的三元组
前置：build_nodes.py 完成节点创建
依赖：neo4j_connector.py 数据库执行接口

Author: 知识图谱团队
Version: 1.0.0
"""

import json
import logging
import math
from collections.abc import Mapping
from typing import Dict, List, Tuple, Any, Optional, Set, Union, Iterable
from dataclasses import dataclass, field, asdict
from collections import defaultdict
from datetime import datetime
from enum import Enum
import re

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

MAX_ERROR_DETAILS = 100


def _cypher_identifier(value: str, kind: str = "identifier") -> str:
    """Return a safely quoted Cypher identifier.

    Labels, relationship types, and property keys cannot be query parameters.
    Escaping embedded backticks lets callers extend the schema without turning
    those identifiers into a Cypher-injection surface.
    """
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise ValueError(f"invalid Cypher {kind}: {value!r}")
    return f"`{value.strip().replace('`', '``')}`"


# ==================== 枚举与常量 ====================

class RelationType(str, Enum):
    """关系类型枚举"""
    RELEVANT_KEYWORD = "RELEVANT_KEYWORD"    # 岗位-关键词
    RELEASE_JOB = "RELEASE_JOB"              # 企业-发布-岗位
    WORK_AT = "WORK_AT"                      # 岗位-工作地点
    NEED_EDUCATION = "NEED_EDUCATION"        # 岗位-学历要求
    NEED_EXPERIENCE = "NEED_EXPERIENCE"      # 岗位-经验要求
    REQUIRES = "REQUIRES"                    # 岗位-技能要求


class EntityLabel(str, Enum):
    """实体标签枚举"""
    KEYWORD = "Keyword"
    COMPANY = "Company"
    JOB = "Job"
    WORKPLACE = "WorkPlace"
    EDUCATION = "Education"
    EXPERIENCE = "Experience"
    SKILL = "Skill"


# ==================== 关系Schema定义 ====================

@dataclass
class RelationDefinition:
    """关系定义"""
    relation_type: RelationType
    head_label: EntityLabel
    tail_label: EntityLabel
    description: str
    direction: str
    properties: List[str] = field(default_factory=list)
    required_properties: List[str] = field(default_factory=list)


# 6种预定义关系的完整定义
RELATION_DEFINITIONS: Dict[RelationType, RelationDefinition] = {
    RelationType.RELEVANT_KEYWORD: RelationDefinition(
        relation_type=RelationType.RELEVANT_KEYWORD,
        head_label=EntityLabel.JOB,
        tail_label=EntityLabel.KEYWORD,
        description="岗位隶属于该人工智能关键词赛道",
        direction="(Job)-[:RELEVANT_KEYWORD]->(Keyword)",
        properties=[],
        required_properties=[],
    ),
    RelationType.RELEASE_JOB: RelationDefinition(
        relation_type=RelationType.RELEASE_JOB,
        head_label=EntityLabel.COMPANY,
        tail_label=EntityLabel.JOB,
        description="企业发布该招聘岗位",
        direction="(Company)-[:RELEASE_JOB]->(Job)",
        properties=["publish_year", "source"],
        required_properties=[],
    ),
    RelationType.WORK_AT: RelationDefinition(
        relation_type=RelationType.WORK_AT,
        head_label=EntityLabel.JOB,
        tail_label=EntityLabel.WORKPLACE,
        description="岗位的工作所在地",
        direction="(Job)-[:WORK_AT]->(WorkPlace)",
        properties=[],
        required_properties=[],
    ),
    RelationType.NEED_EDUCATION: RelationDefinition(
        relation_type=RelationType.NEED_EDUCATION,
        head_label=EntityLabel.JOB,
        tail_label=EntityLabel.EDUCATION,
        description="岗位设置对应的学历门槛",
        direction="(Job)-[:NEED_EDUCATION]->(Education)",
        properties=[],
        required_properties=[],
    ),
    RelationType.NEED_EXPERIENCE: RelationDefinition(
        relation_type=RelationType.NEED_EXPERIENCE,
        head_label=EntityLabel.JOB,
        tail_label=EntityLabel.EXPERIENCE,
        description="岗位要求对应工作经验",
        direction="(Job)-[:NEED_EXPERIENCE]->(Experience)",
        properties=["min_exp_year"],
        required_properties=[],
    ),
    RelationType.REQUIRES: RelationDefinition(
        relation_type=RelationType.REQUIRES,
        head_label=EntityLabel.JOB,
        tail_label=EntityLabel.SKILL,
        description="岗位要求求职者掌握对应技能",
        direction="(Job)-[:REQUIRES]->(Skill)",
        properties=["skill_level", "preferred", "post_year"],
        required_properties=[],
    ),
}


@dataclass
class RelationBuildStats:
    """关系构建统计"""
    total_input_triples: int = 0
    relations_created: int = 0
    relations_merged: int = 0
    relations_skipped: int = 0
    errors: int = 0
    relation_type_stats: Dict[str, Dict[str, int]] = field(
        default_factory=lambda: defaultdict(lambda: defaultdict(int))
    )
    error_details: List[Dict[str, Any]] = field(default_factory=list)
    start_time: Optional[str] = None
    end_time: Optional[str] = None
    duration_seconds: float = 0.0
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_input_triples": self.total_input_triples,
            "relations_created": self.relations_created,
            "relations_merged": self.relations_merged,
            "relations_skipped": self.relations_skipped,
            "errors": self.errors,
            "relation_type_stats": {
                rel_type: dict(stats)
                for rel_type, stats in self.relation_type_stats.items()
            },
            "error_details": self.error_details[:20],
            "duration_seconds": self.duration_seconds,
        }


# ==================== 三元组数据模型 ====================

@dataclass
class Triple:
    """
    三元组数据结构
    
    支持两种格式：
    1. 三元组: (head_name, relation_type, tail_name)
    2. 四元组: (head_name, relation_type, tail_name, properties)
    """
    head_name: str
    relation_type: str
    tail_name: str
    properties: Optional[Dict[str, Any]] = None
    
    def __post_init__(self):
        """初始化后处理"""
        # 清理实体名称
        self.head_name = "" if self.head_name is None else str(self.head_name).strip()
        self.tail_name = "" if self.tail_name is None else str(self.tail_name).strip()
        self.relation_type = (
            "" if self.relation_type is None else str(self.relation_type).strip().upper()
        )
        
        # 确保properties是字典
        if not isinstance(self.properties, Mapping):
            self.properties = {}
        else:
            self.properties = dict(self.properties)
    
    @classmethod
    def from_tuple(cls, data: Tuple) -> 'Triple':
        """
        从元组创建Triple对象
        
        Args:
            data: 三元组或四元组
            
        Returns:
            Triple: Triple对象
        """
        if len(data) == 3:
            return cls(
                head_name=data[0],
                relation_type=data[1],
                tail_name=data[2],
            )
        elif len(data) == 4:
            return cls(
                head_name=data[0],
                relation_type=data[1],
                tail_name=data[2],
                properties=data[3] if isinstance(data[3], Mapping) else {},
            )
        else:
            raise ValueError(f"无效的三元组格式: {data}")
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'Triple':
        """
        从字典创建Triple对象
        
        Args:
            data: 包含head_name, relation_type, tail_name, properties的字典
            
        Returns:
            Triple: Triple对象
        """
        return cls(
            head_name=data.get("head_name", data.get("head_entity", "")),
            relation_type=data.get("relation_type", data.get("relation", "")),
            tail_name=data.get("tail_name", data.get("tail_entity", "")),
            properties=data.get("properties"),
        )
    
    def to_tuple(self) -> Tuple:
        """转换为元组格式"""
        if self.properties:
            return (self.head_name, self.relation_type, self.tail_name, self.properties)
        return (self.head_name, self.relation_type, self.tail_name)
    
    def to_dict(self) -> Dict[str, Any]:
        """转换为字典格式"""
        result = {
            "head_name": self.head_name,
            "relation_type": self.relation_type,
            "tail_name": self.tail_name,
        }
        if self.properties:
            result["properties"] = self.properties
        return result
    
    def is_valid(self) -> bool:
        """
        验证三元组是否有效
        
        Returns:
            bool: 是否有效
        """
        if not self.head_name or not self.tail_name:
            return False
        if not self.relation_type:
            return False
        # 检查关系类型是否在预定义列表中
        valid_relations = [r.value for r in RelationType]
        if self.relation_type not in valid_relations:
            return False
        return True


# ==================== Cypher语句构建器 ====================

class RelationCypherBuilder:
    """
    关系Cypher语句构建器
    
    功能：
    - 生成MERGE关系语句（幂等）
    - 参数化查询（防注入）
    - 支持关系属性SET
    - 支持UNWIND批量操作
    """
    
    @staticmethod
    def sanitize_value(value: Any) -> Any:
        """
        清理属性值
        
        Args:
            value: 原始值
            
        Returns:
            Any: 安全的值
        """
        if value is None:
            return None
        if isinstance(value, str):
            cleaned = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f-\x9f]', '', value)
            return cleaned.strip()
        if isinstance(value, bool):
            return value
        if isinstance(value, int):
            return value
        if isinstance(value, float):
            return value if math.isfinite(value) else None
        if hasattr(value, "isoformat"):
            try:
                return value.isoformat()
            except (TypeError, ValueError):
                pass
        if isinstance(value, Mapping):
            return json.dumps(dict(value), ensure_ascii=False, sort_keys=True, default=str)
        if isinstance(value, (list, tuple, set)):
            return json.dumps(list(value), ensure_ascii=False, default=str)
        return str(value)
    
    @staticmethod
    def build_merge_relation(head_label: str,
                              head_match_props: Dict[str, Any],
                              tail_label: str,
                              tail_match_props: Dict[str, Any],
                              relation_type: str,
                              relation_properties: Optional[Dict[str, Any]] = None
                              ) -> Tuple[str, Dict[str, Any]]:
        """
        构建单条MERGE关系语句
        
        Args:
            head_label: 头实体标签
            head_match_props: 头实体匹配属性
            tail_label: 尾实体标签
            tail_match_props: 尾实体匹配属性
            relation_type: 关系类型
            relation_properties: 关系属性
            
        Returns:
            Tuple[str, Dict]: (Cypher语句, 参数字典)
        """
        if not head_match_props or not tail_match_props:
            raise ValueError("head and tail match properties must not be empty")

        head_label_id = _cypher_identifier(head_label, "label")
        tail_label_id = _cypher_identifier(tail_label, "label")
        relation_type_id = _cypher_identifier(relation_type, "relationship type")
        params = {}
        
        # 构建头实体匹配条件
        head_parts = []
        for key, value in head_match_props.items():
            key_id = _cypher_identifier(key, "property")
            param_name = f"head_{len(head_parts)}"
            params[param_name] = RelationCypherBuilder.sanitize_value(value)
            head_parts.append(f"h.{key_id} = ${param_name}")
        
        # 构建尾实体匹配条件
        tail_parts = []
        for key, value in tail_match_props.items():
            key_id = _cypher_identifier(key, "property")
            param_name = f"tail_{len(tail_parts)}"
            params[param_name] = RelationCypherBuilder.sanitize_value(value)
            tail_parts.append(f"t.{key_id} = ${param_name}")
        
        # 构建关系属性SET
        if relation_properties:
            rel_parts = []
            for key, value in relation_properties.items():
                if value is not None:
                    key_id = _cypher_identifier(key, "relationship property")
                    param_name = f"rel_{len(rel_parts)}"
                    sanitized = RelationCypherBuilder.sanitize_value(value)
                    if sanitized is None:
                        continue
                    params[param_name] = sanitized
                    rel_parts.append(f"r.{key_id} = ${param_name}")
            
            if rel_parts:
                set_clause = "SET " + ", ".join(rel_parts)
                cypher = (
                    f"MATCH (h:{head_label_id}) WHERE {' AND '.join(head_parts)}\n"
                    f"MATCH (t:{tail_label_id}) WHERE {' AND '.join(tail_parts)}\n"
                    f"MERGE (h)-[r:{relation_type_id}]->(t)\n"
                    f"{set_clause}\n"
                    f"RETURN count(r) AS processed"
                )
            else:
                cypher = (
                    f"MATCH (h:{head_label_id}) WHERE {' AND '.join(head_parts)}\n"
                    f"MATCH (t:{tail_label_id}) WHERE {' AND '.join(tail_parts)}\n"
                    f"MERGE (h)-[r:{relation_type_id}]->(t)\n"
                    f"RETURN count(r) AS processed"
                )
        else:
            cypher = (
                f"MATCH (h:{head_label_id}) WHERE {' AND '.join(head_parts)}\n"
                f"MATCH (t:{tail_label_id}) WHERE {' AND '.join(tail_parts)}\n"
                f"MERGE (h)-[r:{relation_type_id}]->(t)\n"
                f"RETURN count(r) AS processed"
            )
        
        return cypher, params
    
    @staticmethod
    def build_merge_relation_simple(head_label: str,
                                     head_name: str,
                                     tail_label: str,
                                     tail_name: str,
                                     relation_type: str,
                                     relation_properties: Optional[Dict[str, Any]] = None,
                                     match_key: str = "name"
                                     ) -> Tuple[str, Dict[str, Any]]:
        """
        构建简化版MERGE关系语句（使用name匹配）
        
        Args:
            head_label: 头实体标签
            head_name: 头实体名称
            tail_label: 尾实体标签
            tail_name: 尾实体名称
            relation_type: 关系类型
            relation_properties: 关系属性
            match_key: 匹配键（默认name）
            
        Returns:
            Tuple[str, Dict]: (Cypher语句, 参数字典)
        """
        return RelationCypherBuilder.build_merge_relation(
            head_label=head_label,
            head_match_props={match_key: head_name},
            tail_label=tail_label,
            tail_match_props={match_key: tail_name},
            relation_type=relation_type,
            relation_properties=relation_properties,
        )
    
    @staticmethod
    def build_batch_merge_relations(head_label: str,
                                     tail_label: str,
                                     relation_type: str,
                                     triples: List[Dict[str, Any]],
                                     head_match_key: str = "name",
                                     tail_match_key: str = "name"
                                     ) -> Tuple[str, Dict[str, Any]]:
        """
        构建批量MERGE关系语句（UNWIND模式）
        
        Args:
            head_label: 头实体标签
            tail_label: 尾实体标签
            relation_type: 关系类型
            triples: 三元组列表，每个元素包含head_name, tail_name, properties
            head_match_key: 头实体匹配键
            tail_match_key: 尾实体匹配键
            
        Returns:
            Tuple[str, Dict]: (Cypher语句, 参数字典)
        """
        head_label_id = _cypher_identifier(head_label, "label")
        tail_label_id = _cypher_identifier(tail_label, "label")
        relation_type_id = _cypher_identifier(relation_type, "relationship type")
        head_key_id = _cypher_identifier(head_match_key, "property")
        tail_key_id = _cypher_identifier(tail_match_key, "property")

        # 清理三元组数据
        cleaned_triples = []
        for triple in triples:
            head_name = RelationCypherBuilder.sanitize_value(triple.get("head_name", ""))
            tail_name = RelationCypherBuilder.sanitize_value(triple.get("tail_name", ""))
            if not head_name or not tail_name:
                continue
            cleaned = {"head_name": head_name, "tail_name": tail_name}
            # 添加属性
            props = triple.get("properties", {})
            if props:
                for k, v in props.items():
                    if v is not None:
                        _cypher_identifier(k, "relationship property")
                        sanitized = RelationCypherBuilder.sanitize_value(v)
                        if sanitized is not None:
                            cleaned[k] = sanitized
            cleaned_triples.append(cleaned)
        
        params = {"batch": cleaned_triples}
        
        # 获取所有可能的属性字段
        all_prop_fields = set()
        for triple in cleaned_triples:
            for key in triple.keys():
                if key not in ["head_name", "tail_name"]:
                    all_prop_fields.add(key)
        
        # 构建SET子句
        if all_prop_fields:
            set_parts = []
            for field in sorted(all_prop_fields):
                field_id = _cypher_identifier(field, "relationship property")
                set_parts.append(
                    f"r.{field_id} = COALESCE(row.{field_id}, r.{field_id})"
                )
            set_clause = "SET " + ", ".join(set_parts)
            
            cypher = (
                f"UNWIND $batch AS row\n"
                f"MATCH (h:{head_label_id} {{{head_key_id}: row.head_name}})\n"
                f"MATCH (t:{tail_label_id} {{{tail_key_id}: row.tail_name}})\n"
                f"MERGE (h)-[r:{relation_type_id}]->(t)\n"
                f"{set_clause}\n"
                f"RETURN count(r) AS processed"
            )
        else:
            cypher = (
                f"UNWIND $batch AS row\n"
                f"MATCH (h:{head_label_id} {{{head_key_id}: row.head_name}})\n"
                f"MATCH (t:{tail_label_id} {{{tail_key_id}: row.tail_name}})\n"
                f"MERGE (h)-[r:{relation_type_id}]->(t)\n"
                f"RETURN count(r) AS processed"
            )
        
        return cypher, params
    
    @staticmethod
    def build_batch_merge_relations_with_labels(
        triples_by_label: Dict[str, List[Dict[str, Any]]]
    ) -> Dict[str, List[Tuple[str, Dict[str, Any]]]]:
        """
        按关系类型分组构建批量MERGE语句
        
        Args:
            triples_by_label: 按关系类型分组的三元组字典
                {relation_type: [{head_name, tail_name, properties}]}
                
        Returns:
            Dict: 按关系类型分组的(Cypher, 参数)列表
        """
        results = defaultdict(list)
        
        for rel_type_str, triples in triples_by_label.items():
            try:
                rel_type = RelationType(rel_type_str)
            except ValueError:
                logger.warning(f"未知关系类型: {rel_type_str}")
                continue
            
            rel_def = RELATION_DEFINITIONS[rel_type]
            
            if len(triples) > 1:
                cypher, params = RelationCypherBuilder.build_batch_merge_relations(
                    head_label=rel_def.head_label.value,
                    tail_label=rel_def.tail_label.value,
                    relation_type=rel_type.value,
                    triples=triples,
                )
                results[rel_type.value].append((cypher, params))
            else:
                for triple in triples:
                    cypher, params = RelationCypherBuilder.build_merge_relation_simple(
                        head_label=rel_def.head_label.value,
                        head_name=triple["head_name"],
                        tail_label=rel_def.tail_label.value,
                        tail_name=triple["tail_name"],
                        relation_type=rel_type.value,
                        relation_properties=triple.get("properties"),
                    )
                    results[rel_type.value].append((cypher, params))
        
        return dict(results)


# ==================== 三元组验证器 ====================

class TripleValidator:
    """
    三元组验证器
    
    功能：
    - 验证三元组格式
    - 验证关系类型合法性
    - 验证实体标签匹配
    - 验证关系属性
    """
    
    @staticmethod
    def validate_triple(triple: Triple) -> Tuple[bool, List[str]]:
        """
        验证单个三元组
        
        Args:
            triple: Triple对象
            
        Returns:
            Tuple[bool, List[str]]: (是否有效, 错误信息列表)
        """
        errors = []
        
        # 检查基本有效性
        if not triple.is_valid():
            errors.append("三元组基本验证失败")
            return False, errors
        
        # 检查关系类型
        try:
            rel_type = RelationType(triple.relation_type)
        except ValueError:
            errors.append(f"无效的关系类型: {triple.relation_type}")
            return False, errors
        
        # 获取关系定义
        rel_def = RELATION_DEFINITIONS[rel_type]
        
        # 检查头实体名称
        if not triple.head_name or len(triple.head_name.strip()) == 0:
            errors.append("头实体名称为空")
        
        # 检查尾实体名称
        if not triple.tail_name or len(triple.tail_name.strip()) == 0:
            errors.append("尾实体名称为空")
        
        # 检查关系属性
        if triple.properties:
            for key, value in triple.properties.items():
                if key not in rel_def.properties:
                    errors.append(f"关系 '{triple.relation_type}' 不支持属性: {key}")
        
        # 检查必填属性
        for req_prop in rel_def.required_properties:
            if not triple.properties or req_prop not in triple.properties:
                errors.append(f"关系 '{triple.relation_type}' 缺少必填属性: {req_prop}")
        
        return len(errors) == 0, errors
    
    @staticmethod
    def validate_triple_list(triples: List[Triple]) -> Tuple[List[Triple], List[Dict[str, Any]]]:
        """
        验证三元组列表
        
        Args:
            triples: Triple对象列表
            
        Returns:
            Tuple[List, List]: (有效三元组列表, 无效三元组及其错误)
        """
        valid_triples = []
        invalid_triples = []
        
        for triple in triples:
            is_valid, errors = TripleValidator.validate_triple(triple)
            if is_valid:
                valid_triples.append(triple)
            else:
                invalid_triples.append({
                    "triple": triple.to_dict(),
                    "errors": errors,
                })
        
        return valid_triples, invalid_triples


# ==================== 关系构建器 ====================

class RelationBuilder:
    """
    知识图谱关系构建器
    
    核心功能：
    - 按关系类型分组构建关系
    - 批量生成Cypher语句
    - 调用Neo4j连接器执行
    - 完整的统计与验证
    """
    
    def __init__(self, neo4j_connector=None):
        """
        初始化关系构建器
        
        Args:
            neo4j_connector: Neo4j连接器实例（可选，延迟注入）
        """
        self.neo4j_connector = neo4j_connector
        self.cypher_builder = RelationCypherBuilder()
        self.validator = TripleValidator()
        self.stats = RelationBuildStats()
    
    def set_connector(self, neo4j_connector):
        """设置Neo4j连接器（延迟注入）"""
        self.neo4j_connector = neo4j_connector
    
    def build_relations(self, triples: Iterable[Union[Tuple, Dict, Triple]],
                        batch_size: int = 500) -> RelationBuildStats:
        """
        构建关系并执行写入Neo4j
        
        支持多种输入格式：
        1. 元组: (head_name, relation_type, tail_name)
        2. 元组带属性: (head_name, relation_type, tail_name, {"key": value})
        3. 字典: {"head_name": ..., "relation_type": ..., "tail_name": ...}
        4. Triple对象
        
        Args:
            triples: 三元组列表
            batch_size: 批量处理大小
            
        Returns:
            RelationBuildStats: 构建统计
        """
        if self.neo4j_connector is None:
            raise RuntimeError("Neo4j连接器未设置，请先调用set_connector()")
        if not isinstance(batch_size, int) or batch_size <= 0:
            raise ValueError("batch_size must be a positive integer")
        
        self.stats = RelationBuildStats()
        self.stats.start_time = datetime.now().isoformat()
        start = datetime.now()
        
        logger.info("=" * 50)
        logger.info("开始关系构建与导入")
        logger.info("=" * 50)
        
        # Normalize, validate, deduplicate and flush in one pass.  The old
        # implementation retained two complete copies of a multi-million-row
        # triple list before doing any work.
        buffers: Dict[RelationType, List[Dict[str, Any]]] = defaultdict(list)
        batch_indexes: Dict[RelationType, int] = defaultdict(int)
        valid_count = 0

        for item in triples:
            self.stats.total_input_triples += 1
            try:
                triple = self._normalize_triple(item)
            except Exception as exc:
                self._record_invalid(item, [str(exc)])
                continue

            is_valid, errors = self.validator.validate_triple(triple)
            if not is_valid:
                self._record_invalid(triple, errors)
                continue

            rel_type = RelationType(triple.relation_type)
            valid_count += 1
            self.stats.relation_type_stats[rel_type.value]["input"] += 1
            buffers[rel_type].append({
                "head_name": triple.head_name,
                "tail_name": triple.tail_name,
                "properties": triple.properties,
            })
            if len(buffers[rel_type]) >= batch_size:
                self._execute_batch(rel_type, buffers[rel_type], batch_indexes[rel_type])
                buffers[rel_type].clear()
                batch_indexes[rel_type] += 1

        for rel_type, batch in buffers.items():
            if batch:
                self._execute_batch(rel_type, batch, batch_indexes[rel_type])

        logger.info(
            f"输入三元组总数: {self.stats.total_input_triples}, "
            f"有效: {valid_count}, 跳过: {self.stats.relations_skipped}"
        )
        
        self.stats.end_time = datetime.now().isoformat()
        self.stats.duration_seconds = (datetime.now() - start).total_seconds()
        
        logger.info(f"关系构建完成: "
                   f"输入={self.stats.total_input_triples}, "
                   f"新建={self.stats.relations_created}, "
                   f"已存在/更新={self.stats.relations_merged}, "
                   f"跳过={self.stats.relations_skipped}, "
                   f"错误={self.stats.errors}")
        
        return self.stats

    def _execute_batch(self, rel_type: RelationType,
                       batch: List[Dict[str, Any]], batch_index: int) -> None:
        """Execute one homogeneous relationship batch and update exact stats."""
        rel_def = RELATION_DEFINITIONS[rel_type]
        cypher, params = self.cypher_builder.build_batch_merge_relations(
            head_label=rel_def.head_label.value,
            tail_label=rel_def.tail_label.value,
            relation_type=rel_type.value,
            triples=batch,
        )
        result = self.neo4j_connector.execute_write(cypher, params)
        type_stats = self.stats.relation_type_stats[rel_type.value]
        if not result.success:
            logger.error(f"执行失败 [{rel_type.value}]: {result.error}")
            self.stats.errors += len(batch)
            type_stats["errors"] += len(batch)
            self._append_error({
                "relation_type": rel_type.value,
                "batch_index": batch_index,
                "batch_size": len(batch),
                "error": result.error,
            })
            return

        processed = 0
        if result.records:
            processed = int(result.records[0].get("processed", 0) or 0)
        elif result.affected_count:
            processed = min(len(batch), int(result.affected_count))

        counters = (result.summary or {}).get("counters", {})
        created = int(counters.get("relationships_created", 0) or 0)
        created = min(created, processed)
        merged = max(0, processed - created)
        missing = max(0, len(batch) - processed)

        self.stats.relations_created += created
        self.stats.relations_merged += merged
        type_stats["created"] += created
        type_stats["merged"] += merged
        if missing:
            self.stats.relations_skipped += missing
            self.stats.errors += missing
            type_stats["missing_nodes"] += missing
            type_stats["errors"] += missing
            self._append_error({
                "relation_type": rel_type.value,
                "batch_index": batch_index,
                "error": f"{missing} relationship(s) skipped because an endpoint node was missing",
            })

    def _record_invalid(self, item: Any, errors: List[str]) -> None:
        self.stats.relations_skipped += 1
        self.stats.errors += 1
        preview = item.to_dict() if isinstance(item, Triple) else str(item)[:300]
        self._append_error({"triple": preview, "errors": errors})

    def _append_error(self, detail: Dict[str, Any]) -> None:
        if len(self.stats.error_details) < MAX_ERROR_DETAILS:
            self.stats.error_details.append(detail)
    
    def build_single_relation(self, triple: Union[Tuple, Dict, Triple]) -> bool:
        """
        构建单条关系
        
        Args:
            triple: 三元组数据
            
        Returns:
            bool: 是否成功
        """
        if self.neo4j_connector is None:
            raise RuntimeError("Neo4j连接器未设置")
        
        try:
            t = self._normalize_triple(triple)
        except (TypeError, ValueError) as exc:
            logger.error(f"三元组标准化失败: {exc}")
            return False
        
        # 验证
        is_valid, errors = self.validator.validate_triple(t)
        if not is_valid:
            logger.error(f"三元组验证失败: {errors}")
            return False
        
        # 获取关系定义
        rel_type = RelationType(t.relation_type)
        rel_def = RELATION_DEFINITIONS[rel_type]
        
        # 构建并执行
        cypher, params = self.cypher_builder.build_merge_relation_simple(
            head_label=rel_def.head_label.value,
            head_name=t.head_name,
            tail_label=rel_def.tail_label.value,
            tail_name=t.tail_name,
            relation_type=rel_type.value,
            relation_properties=t.properties,
        )
        
        result = self.neo4j_connector.execute_write(cypher, params)
        return result.success
    
    def build_relations_only(self, triples: List[Union[Tuple, Dict, Triple]]
                             ) -> Dict[str, List[Tuple[str, Dict[str, Any]]]]:
        """
        仅构建Cypher语句，不执行（用于预览或保存）
        
        Args:
            triples: 三元组列表
            
        Returns:
            Dict: 按关系类型分组的(Cypher, 参数)列表
        """
        normalized_triples = self._normalize_triples(triples)
        valid_triples, _ = self.validator.validate_triple_list(normalized_triples)
        
        triples_by_type = defaultdict(list)
        for triple in valid_triples:
            triples_by_type[triple.relation_type].append({
                "head_name": triple.head_name,
                "tail_name": triple.tail_name,
                "properties": triple.properties,
            })
        
        return self.cypher_builder.build_batch_merge_relations_with_labels(
            dict(triples_by_type)
        )
    
    def _normalize_triples(self, triples: List[Union[Tuple, Dict, Triple]]) -> List[Triple]:
        """
        标准化三元组格式
        
        Args:
            triples: 原始三元组列表
            
        Returns:
            List[Triple]: Triple对象列表
        """
        normalized = []
        
        for item in triples:
            try:
                normalized.append(self._normalize_triple(item))
            except Exception as e:
                logger.warning(f"三元组标准化失败: {e}, 数据: {str(item)[:100]}")
        
        return normalized

    def _normalize_triple(self, item: Any) -> Triple:
        """Normalize local and upstream relation-extraction triple objects."""
        if isinstance(item, Triple):
            return item
        if isinstance(item, tuple):
            return Triple.from_tuple(item)
        if isinstance(item, dict):
            return Triple.from_dict(item)
        if isinstance(item, list):
            return Triple.from_tuple(tuple(item))
        if hasattr(item, "to_dict") and callable(item.to_dict):
            data = item.to_dict()
            if isinstance(data, dict):
                return Triple.from_dict(data)
        if all(hasattr(item, attr) for attr in ("head_entity", "relation", "tail_entity")):
            return Triple(
                head_name=getattr(item, "head_entity"),
                relation_type=getattr(item, "relation"),
                tail_name=getattr(item, "tail_entity"),
                properties=getattr(item, "properties", None),
            )
        raise TypeError(f"不支持的三元组格式: {type(item).__name__}")
    
    def get_stats(self) -> Dict[str, Any]:
        """获取构建统计"""
        return self.stats.to_dict()
    
    def print_stats(self):
        """打印构建统计报告"""
        stats = self.get_stats()
        
        print("\n" + "=" * 60)
        print("📊 关系构建统计报告")
        print("=" * 60)
        print(f"总输入三元组: {stats['total_input_triples']}")
        print(f"新建关系: {stats['relations_created']}")
        print(f"已存在/更新关系: {stats['relations_merged']}")
        print(f"跳过: {stats['relations_skipped']}")
        print(f"错误: {stats['errors']}")
        print(f"耗时: {stats['duration_seconds']:.2f}秒")
        
        print(f"\n各关系类型统计:")
        for rel_type, rel_stats in sorted(stats['relation_type_stats'].items()):
            if any(v > 0 for v in rel_stats.values()):
                print(f"  [{rel_type}]")
                print(f"    {RELATION_DEFINITIONS[RelationType(rel_type)].direction}")
                for stat_name, count in sorted(rel_stats.items()):
                    print(f"    {stat_name}: {count}")
        
        if stats['error_details']:
            print(f"\n⚠️ 错误详情 (前5条):")
            for detail in stats['error_details'][:5]:
                triple_info = detail.get('triple', detail)
                errors = detail.get('errors', [])
                print(f"  {str(triple_info)[:120]}")
                for err in errors[:3]:
                    print(f"    - {err}")
        
        print("-" * 60)


# ==================== 便捷函数 ====================

def build_relations_from_triples(triples: List[Union[Tuple, Dict, Triple]],
                                  neo4j_connector) -> RelationBuildStats:
    """
    从三元组列表构建关系（便捷函数）
    
    Args:
        triples: 三元组列表
        neo4j_connector: Neo4j连接器
        
    Returns:
        RelationBuildStats: 构建统计
    """
    builder = RelationBuilder(neo4j_connector)
    return builder.build_relations(triples)


def build_single_relation_quick(head_name: str, relation_type: str, 
                                 tail_name: str, properties: Optional[Dict] = None,
                                 neo4j_connector=None) -> bool:
    """
    快速构建单条关系（便捷函数）
    
    Args:
        head_name: 头实体名称
        relation_type: 关系类型
        tail_name: 尾实体名称
        properties: 关系属性
        neo4j_connector: Neo4j连接器
        
    Returns:
        bool: 是否成功
    """
    builder = RelationBuilder(neo4j_connector)
    triple = Triple(head_name, relation_type, tail_name, properties)
    return builder.build_single_relation(triple)


def generate_relation_cypher_preview(triples: List[Union[Tuple, Dict, Triple]]) -> str:
    """
    生成关系Cypher预览（不执行）
    
    Args:
        triples: 三元组列表
        
    Returns:
        str: Cypher语句预览
    """
    builder = RelationBuilder()
    cypher_dict = builder.build_relations_only(triples)
    
    lines = []
    for rel_type, stmts in cypher_dict.items():
        lines.append(f"// ===== {rel_type} 关系 =====")
        for cypher, params in stmts:
            params_preview = json.dumps(params, ensure_ascii=False)[:200]
            lines.append(f"// 参数: {params_preview}")
            lines.append(cypher)
            lines.append("")
    
    return "\n".join(lines)


# ==================== 使用示例与测试 ====================

if __name__ == "__main__":
    # ===== 示例1：简单三元组 =====
    print("=" * 60)
    print("示例1：简单三元组构建")
    print("=" * 60)
    
    simple_triples = [
        ("数据分析师", "REQUIRES", "SQL"),
        ("数据分析师", "REQUIRES", "Python"),
        ("数据分析师", "NEED_EDUCATION", "本科"),
        ("数据分析师", "WORK_AT", "北京-通州区"),
    ]
    
    cypher_preview = generate_relation_cypher_preview(simple_triples)
    print(cypher_preview[:600])
    
    # ===== 示例2：带属性三元组 =====
    print("\n" + "=" * 60)
    print("示例2：带属性三元组构建")
    print("=" * 60)
    
    full_triples = [
        ("牧原肉食品有限公司", "RELEASE_JOB", "行情分析师 (MJ011153)", 
         {"publish_year": 2022, "source": "平台4"}),
        ("行情分析师 (MJ011153)", "RELEVANT_KEYWORD", "大数据分析"),
        ("行情分析师 (MJ011153)", "WORK_AT", "南阳-内乡县"),
        ("行情分析师 (MJ011153)", "NEED_EDUCATION", "本科"),
        ("行情分析师 (MJ011153)", "NEED_EXPERIENCE", "不限", 
         {"min_exp_year": 0.0}),
        ("行情分析师 (MJ011153)", "REQUIRES", "SQL"),
        ("行情分析师 (MJ011153)", "REQUIRES", "Python"),
    ]
    
    cypher_preview = generate_relation_cypher_preview(full_triples)
    print(cypher_preview[:800])
    
    # ===== 示例3：字典格式输入 =====
    print("\n" + "=" * 60)
    print("示例3：字典格式三元组")
    print("=" * 60)
    
    dict_triples = [
        {
            "head_name": "Java开发工程师（智能客服方向）",
            "relation_type": "REQUIRES",
            "tail_name": "Java",
            "properties": {"skill_level": "基础", "preferred": False, "post_year": 2026}
        },
        {
            "head_name": "Java开发工程师（智能客服方向）",
            "relation_type": "REQUIRES",
            "tail_name": "Spring-AI",
            "properties": {"skill_level": "高级", "preferred": True, "post_year": 2026}
        },
        {
            "head_name": "阳光数智科技有限责任公司",
            "relation_type": "RELEASE_JOB",
            "tail_name": "Java开发工程师（智能客服方向）",
            "properties": {"publish_year": 2026, "source": "平台2"}
        },
    ]
    
    cypher_preview = generate_relation_cypher_preview(dict_triples)
    print(cypher_preview[:600])
    
    # ===== 示例4：批量混合格式 =====
    print("\n" + "=" * 60)
    print("示例4：批量混合格式处理")
    print("=" * 60)
    
    mixed_triples = [
        # 元组格式（无属性）
        ("算法工程师", "REQUIRES", "Python"),
        ("算法工程师", "REQUIRES", "PyTorch"),
        ("算法工程师", "NEED_EDUCATION", "硕士"),
        
        # 元组格式（带属性）
        ("华为技术有限公司", "RELEASE_JOB", "算法工程师", 
         {"publish_year": 2025, "source": "平台10"}),
        
        # 字典格式
        {
            "head_name": "算法工程师",
            "relation_type": "NEED_EXPERIENCE",
            "tail_name": "3-5年",
            "properties": {"min_exp_year": 3.0}
        },
        {
            "head_name": "算法工程师",
            "relation_type": "WORK_AT",
            "tail_name": "深圳-南山区",
        },
    ]
    
    # 标准化并验证
    builder = RelationBuilder()
    normalized = builder._normalize_triples(mixed_triples)
    valid, invalid = builder.validator.validate_triple_list(normalized)
    
    print(f"总输入: {len(mixed_triples)}")
    print(f"有效: {len(valid)}")
    print(f"无效: {len(invalid)}")
    
    print(f"\n有效三元组:")
    for t in valid:
        props_str = f" {t.properties}" if t.properties else ""
        print(f"  ({t.head_name}) -[:{t.relation_type}{props_str}]-> ({t.tail_name})")
    
    # ===== 示例5：各关系类型说明 =====
    print("\n" + "=" * 60)
    print("示例5：预定义关系类型总览")
    print("=" * 60)
    
    for rel_type, rel_def in RELATION_DEFINITIONS.items():
        print(f"\n[{rel_type.value}]")
        print(f"  描述: {rel_def.description}")
        print(f"  方向: {rel_def.direction}")
        print(f"  头实体: {rel_def.head_label.value}")
        print(f"  尾实体: {rel_def.tail_label.value}")
        if rel_def.properties:
            print(f"  支持属性: {rel_def.properties}")
        if rel_def.required_properties:
            print(f"  必填属性: {rel_def.required_properties}")
