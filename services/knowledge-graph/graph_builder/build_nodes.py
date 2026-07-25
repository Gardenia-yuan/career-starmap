"""
知识图谱节点构建模块 - build_nodes.py
将标准化实体数据批量创建为Neo4j图数据库节点

功能：
1. 7类实体节点批量创建（Keyword, Company, Job, WorkPlace, Education, Experience, Skill）
2. MERGE语法防重复创建
3. 参数化Cypher防注入
4. 实体属性完整挂载
5. 批量分批处理
6. 节点创建验证与统计
7. 索引自动创建

上游：entity_mapping.py 输出的标准化实体
调用：neo4j_connector.py 数据库执行接口
下游：relation_extraction.py 构建实体关系

Author: 知识图谱团队
Version: 1.0.0
"""

import json
import logging
import math
from collections.abc import Mapping
from typing import Dict, List, Tuple, Any, Optional, Set, Union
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
    """Safely quote a label, property, constraint, or index identifier."""
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise ValueError(f"invalid Cypher {kind}: {value!r}")
    return f"`{value.strip().replace('`', '``')}`"


# ==================== 枚举与常量 ====================

class EntityLabel(str, Enum):
    """实体标签枚举（对应Neo4j节点标签）"""
    KEYWORD = "Keyword"
    COMPANY = "Company"
    JOB = "Job"
    WORKPLACE = "WorkPlace"
    EDUCATION = "Education"
    EXPERIENCE = "Experience"
    SKILL = "Skill"


# 实体标签与字段映射
ENTITY_SCHEMA = {
    EntityLabel.KEYWORD: {
        "description": "AI关键词实体",
        "primary_key": "name",
        "required_fields": ["name"],
        "optional_fields": ["keyword_id", "description"],
        "indexes": ["name", "keyword_id"],
    },
    EntityLabel.COMPANY: {
        "description": "企业实体",
        "primary_key": "name",
        "required_fields": ["name"],
        "optional_fields": ["com_id", "company_location", "industry", "scale"],
        "indexes": ["name", "com_id"],
    },
    EntityLabel.JOB: {
        "description": "招聘岗位实体（核心实体）",
        "primary_key": "name",
        "required_fields": ["name"],
        "optional_fields": [
            "job_id", "title", "job_category", "primary_class",
            "min_salary", "max_salary", "recruit_num",
            "job_desc", "publish_date", "end_date",
            "publish_year", "end_year", "data_source"
        ],
        "indexes": ["name", "job_id", "title", "publish_year"],
    },
    EntityLabel.WORKPLACE: {
        "description": "工作地点实体",
        "primary_key": "name",
        "required_fields": ["name"],
        "optional_fields": ["place_id", "city", "district", "work_address"],
        "indexes": ["name", "place_id", "city"],
    },
    EntityLabel.EDUCATION: {
        "description": "学历条件实体",
        "primary_key": "name",
        "required_fields": ["name"],
        "optional_fields": ["edu_id", "level"],
        "indexes": ["name", "edu_id"],
    },
    EntityLabel.EXPERIENCE: {
        "description": "工作经验实体",
        "primary_key": "name",
        "required_fields": ["name"],
        "optional_fields": ["exp_id", "exp_min_year"],
        "indexes": ["name", "exp_id"],
    },
    EntityLabel.SKILL: {
        "description": "技能实体（重点扩展实体）",
        "primary_key": "name",
        "required_fields": ["name"],
        "optional_fields": ["skill_id", "skill_type", "category", "popularity"],
        "indexes": ["name", "skill_id", "skill_type"],
    },
}


@dataclass
class EntityDefinition:
    """实体定义"""
    label: str
    primary_key: str
    required_fields: List[str]
    optional_fields: List[str]
    properties: Dict[str, Any] = field(default_factory=dict)
    
    def get_all_fields(self) -> List[str]:
        """获取所有字段"""
        return self.required_fields + self.optional_fields


@dataclass
class NodeBuildStats:
    """节点构建统计"""
    total_input_entities: int = 0
    nodes_created: int = 0
    nodes_updated: int = 0
    nodes_skipped: int = 0
    errors: int = 0
    label_stats: Dict[str, Dict[str, int]] = field(
        default_factory=lambda: defaultdict(lambda: defaultdict(int))
    )
    error_details: List[Dict[str, Any]] = field(default_factory=list)
    start_time: Optional[str] = None
    end_time: Optional[str] = None
    duration_seconds: float = 0.0
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_input_entities": self.total_input_entities,
            "nodes_created": self.nodes_created,
            "nodes_updated": self.nodes_updated,
            "nodes_skipped": self.nodes_skipped,
            "errors": self.errors,
            "label_stats": {
                label: dict(stats) 
                for label, stats in self.label_stats.items()
            },
            "error_details": self.error_details[:20],  # 只保留前20条
            "duration_seconds": self.duration_seconds,
        }


# ==================== Cypher语句构建器 ====================

class NodeCypherBuilder:
    """
    节点Cypher语句构建器
    
    功能：
    - 生成MERGE语句（防重复创建）
    - 参数化查询（防注入）
    - 支持批量UNWIND语法
    - 支持SET子句（属性更新）
    """
    
    @staticmethod
    def sanitize_property_value(value: Any) -> Any:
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
            # 移除不可见字符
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
        # Neo4j node properties cannot be maps or nested/mixed lists. Keep the
        # information in a deterministic JSON string instead of failing an
        # entire batch at runtime.
        if isinstance(value, Mapping):
            return json.dumps(dict(value), ensure_ascii=False, sort_keys=True, default=str)
        if isinstance(value, (list, tuple, set)):
            return json.dumps(list(value), ensure_ascii=False, default=str)
        return str(value)
    
    @staticmethod
    def build_merge_node(label: str, 
                         match_props: Dict[str, Any],
                         set_props: Optional[Dict[str, Any]] = None) -> Tuple[str, Dict[str, Any]]:
        """
        构建MERGE单节点语句
        
        Args:
            label: 节点标签
            match_props: 匹配属性（用于判断节点是否存在）
            set_props: 设置属性（节点存在时更新）
            
        Returns:
            Tuple[str, Dict]: (Cypher语句, 参数字典)
        """
        if not match_props:
            raise ValueError("match_props must not be empty")
        label_id = _cypher_identifier(label, "label")
        params = {}
        
        # 构建匹配条件
        match_parts = []
        for key, value in match_props.items():
            key_id = _cypher_identifier(key, "property")
            param_name = f"match_{len(match_parts)}"
            sanitized = NodeCypherBuilder.sanitize_property_value(value)
            if sanitized is None or sanitized == "":
                raise ValueError(f"match property {key!r} must not be empty")
            params[param_name] = sanitized
            match_parts.append(f"{key_id}: ${param_name}")
        
        match_str = "{" + ", ".join(match_parts) + "}"
        
        # 构建SET子句
        set_parts = []
        if set_props:
            for key, value in set_props.items():
                if key not in match_props:  # 避免重复设置匹配属性
                    key_id = _cypher_identifier(key, "property")
                    sanitized = NodeCypherBuilder.sanitize_property_value(value)
                    if sanitized is None:
                        continue
                    param_name = f"set_{len(set_parts)}"
                    params[param_name] = sanitized
                    set_parts.append(f"n.{key_id} = ${param_name}")
        
        if set_parts:
            set_str = "SET " + ", ".join(set_parts)
            cypher = f"MERGE (n:{label_id} {match_str}) {set_str} RETURN count(n) AS processed"
        else:
            cypher = f"MERGE (n:{label_id} {match_str}) RETURN count(n) AS processed"
        
        return cypher, params
    
    @staticmethod
    def build_merge_node_simple(label: str, 
                                properties: Dict[str, Any],
                                primary_key: str = "name") -> Tuple[str, Dict[str, Any]]:
        """
        构建MERGE节点语句（简化版）
        
        使用主键进行匹配，其他属性在SET中更新
        
        Args:
            label: 节点标签
            properties: 实体属性
            primary_key: 主键字段名
            
        Returns:
            Tuple[str, Dict]: (Cypher语句, 参数字典)
        """
        if primary_key not in properties:
            raise ValueError(f"属性中缺少主键字段: {primary_key}")
        
        match_props = {primary_key: properties[primary_key]}
        set_props = {k: v for k, v in properties.items() if v is not None}
        
        return NodeCypherBuilder.build_merge_node(label, match_props, set_props)
    
    @staticmethod
    def build_batch_merge_nodes(label: str,
                                 nodes: List[Dict[str, Any]],
                                 primary_key: str = "name") -> Tuple[str, Dict[str, Any]]:
        """
        构建批量MERGE节点语句（使用UNWIND）
        
        Args:
            label: 节点标签
            nodes: 节点属性列表
            primary_key: 主键字段名
            
        Returns:
            Tuple[str, Dict]: (Cypher语句, 参数字典)
        """
        label_id = _cypher_identifier(label, "label")
        primary_key_id = _cypher_identifier(primary_key, "property")

        # 清理和验证节点数据
        cleaned_nodes = []
        for node in nodes:
            cleaned = {}
            for k, v in node.items():
                if v is not None:
                    _cypher_identifier(k, "property")
                    sanitized = NodeCypherBuilder.sanitize_property_value(v)
                    if sanitized is not None:
                        cleaned[k] = sanitized
            if primary_key in cleaned and cleaned[primary_key] != "":
                cleaned_nodes.append(cleaned)
        
        params = {"batch": cleaned_nodes}
        
        # 获取所有属性字段（除主键外）
        all_fields = set()
        for node in cleaned_nodes:
            all_fields.update(node.keys())
        all_fields.discard(primary_key)
        
        # 构建SET子句
        set_parts = []
        for field in sorted(all_fields):
            field_id = _cypher_identifier(field, "property")
            set_parts.append(f"n.{field_id} = COALESCE(row.{field_id}, n.{field_id})")
        
        if set_parts:
            set_str = "SET " + ", ".join(set_parts)
            cypher = (
                f"UNWIND $batch AS row\n"
                f"MERGE (n:{label_id} {{{primary_key_id}: row.{primary_key_id}}})\n"
                f"{set_str}\n"
                f"RETURN count(n) AS processed"
            )
        else:
            cypher = (
                f"UNWIND $batch AS row\n"
                f"MERGE (n:{label_id} {{{primary_key_id}: row.{primary_key_id}}})\n"
                f"RETURN count(n) AS processed"
            )
        
        return cypher, params
    
    @staticmethod
    def build_create_index(label: str, property_name: str) -> str:
        """构建创建索引语句"""
        index_name = f"idx_{label}_{property_name}"
        return (
            f"CREATE INDEX {_cypher_identifier(index_name, 'index')} IF NOT EXISTS "
            f"FOR (n:{_cypher_identifier(label, 'label')}) "
            f"ON (n.{_cypher_identifier(property_name, 'property')})"
        )
    
    @staticmethod
    def build_create_constraint(label: str, property_name: str) -> str:
        """构建创建唯一约束语句"""
        constraint_name = f"constraint_{label}_{property_name}_unique"
        return (
            f"CREATE CONSTRAINT {_cypher_identifier(constraint_name, 'constraint')} IF NOT EXISTS "
            f"FOR (n:{_cypher_identifier(label, 'label')}) "
            f"REQUIRE n.{_cypher_identifier(property_name, 'property')} IS UNIQUE"
        )


# ==================== 实体数据验证器 ====================

class EntityValidator:
    """
    实体数据验证器
    
    功能：
    - 验证必填字段
    - 验证数据类型
    - 验证字段值范围
    - 清理无效数据
    """
    
    @staticmethod
    def validate_entity(entity: Dict[str, Any], 
                        entity_def: EntityDefinition) -> Tuple[bool, List[str]]:
        """
        验证单个实体数据
        
        Args:
            entity: 实体属性字典
            entity_def: 实体定义
            
        Returns:
            Tuple[bool, List[str]]: (是否有效, 错误信息列表)
        """
        errors = []
        
        # 检查实体是否为字典
        if not isinstance(entity, dict):
            return False, ["实体数据必须为字典类型"]
        
        # 检查必填字段
        for field in entity_def.required_fields:
            if field not in entity or entity[field] is None or entity[field] == "":
                errors.append(f"缺少必填字段: {field}")
        
        # 检查主键值
        pk = entity_def.primary_key
        if pk in entity and entity[pk] is not None:
            pk_value = str(entity[pk]).strip()
            if not pk_value:
                errors.append(f"主键字段 '{pk}' 不能为空")
            elif len(pk_value) > 500:
                errors.append(f"主键字段 '{pk}' 值过长 (最大500字符)")
            else:
                entity[pk] = pk_value
        
        # 检查字段值类型
        type_checks = {
            "min_salary": (int, float),
            "max_salary": (int, float),
            "recruit_num": int,
            "publish_year": int,
            "end_year": int,
            "exp_min_year": (int, float),
        }
        
        for field, expected_types in type_checks.items():
            if field in entity and entity[field] is not None:
                if not isinstance(entity[field], expected_types):
                    try:
                        # 尝试类型转换
                        if expected_types == int:
                            entity[field] = int(entity[field])
                        elif expected_types == (int, float):
                            entity[field] = float(entity[field])
                    except (ValueError, TypeError):
                        # Optional malformed properties should not prevent the
                        # core entity node from existing. Drop only that value.
                        entity[field] = None
        
        # 检查薪资合理性
        if "min_salary" in entity and "max_salary" in entity:
            min_s = entity.get("min_salary")
            max_s = entity.get("max_salary")
            if min_s is not None and max_s is not None and min_s > max_s:
                entity["min_salary"], entity["max_salary"] = max_s, min_s
        
        # 检查年份范围
        for year_field in ["publish_year", "end_year"]:
            if year_field in entity and entity[year_field] is not None:
                year = entity[year_field]
                if year < 2010 or year > 2035:
                    entity[year_field] = None
        
        return len(errors) == 0, errors
    
    @staticmethod
    def validate_entity_list(entities: List[Dict[str, Any]], 
                             entity_def: EntityDefinition) -> Tuple[List[Dict[str, Any]], List[Dict[str, Any]]]:
        """
        验证实体列表，分离有效和无效实体
        
        Args:
            entities: 实体列表
            entity_def: 实体定义
            
        Returns:
            Tuple[List, List]: (有效实体列表, 无效实体及其错误信息)
        """
        valid_entities = []
        invalid_entities = []
        
        for entity in entities:
            is_valid, errors = EntityValidator.validate_entity(entity, entity_def)
            if is_valid:
                valid_entities.append(entity)
            else:
                invalid_entities.append({
                    "entity": str(entity)[:200],
                    "errors": errors
                })
        
        return valid_entities, invalid_entities


# ==================== 节点构建器 ====================

class NodeBuilder:
    """
    知识图谱节点构建器
    
    核心功能：
    - 按实体类型分组构建节点
    - 批量生成Cypher语句
    - 调用Neo4j连接器执行
    - 完整的统计与验证
    """
    
    def __init__(self, neo4j_connector=None):
        """
        初始化节点构建器
        
        Args:
            neo4j_connector: Neo4j连接器实例（可选，延迟注入）
        """
        self.neo4j_connector = neo4j_connector
        self.cypher_builder = NodeCypherBuilder()
        self.validator = EntityValidator()
        self.stats = NodeBuildStats()
        self._schema_ready = False
        
        # 实体定义缓存
        self.entity_definitions: Dict[EntityLabel, EntityDefinition] = {}
        for label in EntityLabel:
            schema = ENTITY_SCHEMA[label]
            self.entity_definitions[label] = EntityDefinition(
                label=label.value,
                primary_key=schema["primary_key"],
                required_fields=schema["required_fields"],
                optional_fields=schema["optional_fields"],
            )
    
    def set_connector(self, neo4j_connector):
        """设置Neo4j连接器（延迟注入）"""
        self.neo4j_connector = neo4j_connector
    
    def build_nodes_from_entity_dict(self, 
                                      entity_dict: Dict[str, List[Union[str, Dict[str, Any]]]]
                                      ) -> Dict[str, List[str]]:
        """
        从实体字典构建节点（不执行，仅生成Cypher）
        
        支持两种输入格式：
        1. {"Skill": ["Python", "SQL"], "Job": ["数据分析师"]}
        2. {"Job": [{"name": "分析师", "publish_year": 2022}]}
        
        Args:
            entity_dict: 实体字典
            
        Returns:
            Dict[str, List[str]]: 按标签分组的Cypher语句
        """
        cypher_statements: Dict[str, List[str]] = defaultdict(list)
        
        for label_str, entities in entity_dict.items():
            try:
                label = EntityLabel(label_str)
            except ValueError:
                logger.warning(f"未知实体类型: {label_str}，跳过")
                continue
            
            entity_def = self.entity_definitions[label]
            pk = entity_def.primary_key
            
            # 标准化实体格式
            normalized_entities = self._normalize_entities(entities, pk)
            
            # 验证实体
            valid_entities, invalid_entities = self.validator.validate_entity_list(
                normalized_entities, entity_def
            )
            
            # 记录无效实体
            for invalid in invalid_entities:
                self.stats.error_details.append({
                    "label": label.value,
                    "entity_preview": invalid["entity"],
                    "errors": invalid["errors"]
                })
                self.stats.errors += 1
                self.stats.label_stats[label.value]["errors"] += 1
            
            # 生成Cypher语句
            if valid_entities:
                # 批量模式
                if len(valid_entities) > 1:
                    cypher, params = self.cypher_builder.build_batch_merge_nodes(
                        label.value, valid_entities, pk
                    )
                    cypher_statements[label.value].append(
                        json.dumps({"cypher": cypher, "params": params}, ensure_ascii=False)
                    )
                else:
                    # 单条模式
                    for entity in valid_entities:
                        cypher, params = self.cypher_builder.build_merge_node_simple(
                            label.value, entity, pk
                        )
                        cypher_statements[label.value].append(
                            json.dumps({"cypher": cypher, "params": params}, ensure_ascii=False)
                        )
                
                self.stats.total_input_entities += len(valid_entities)
                self.stats.label_stats[label.value]["input"] = len(valid_entities)
                self.stats.label_stats[label.value]["skipped"] = len(invalid_entities)
        
        return dict(cypher_statements)
    
    def build_and_execute(self, 
                          entity_dict: Dict[str, List[Union[str, Dict[str, Any]]]],
                          batch_size: int = 500) -> NodeBuildStats:
        """
        构建节点并执行写入Neo4j
        
        Args:
            entity_dict: 实体字典
            batch_size: 批量处理大小
            
        Returns:
            NodeBuildStats: 构建统计
        """
        if self.neo4j_connector is None:
            raise RuntimeError("Neo4j连接器未设置，请先调用set_connector()")
        if not isinstance(batch_size, int) or batch_size <= 0:
            raise ValueError("batch_size must be a positive integer")
        
        self.stats = NodeBuildStats()
        self.stats.start_time = datetime.now().isoformat()
        start = datetime.now()
        
        logger.info("=" * 50)
        logger.info("开始节点构建与导入")
        logger.info("=" * 50)
        
        # 1. 先创建索引和约束
        if not self._schema_ready:
            self._create_indexes_and_constraints()
            self._schema_ready = True
        
        # 2. 逐类型处理实体
        for label_str, entities in entity_dict.items():
            try:
                label = EntityLabel(label_str)
            except ValueError:
                logger.warning(f"未知实体类型: {label_str}，跳过")
                continue
            
            entities = entities or []
            logger.info(f"处理 {label.value} 实体: {len(entities)} 个")
            
            entity_def = self.entity_definitions[label]
            pk = entity_def.primary_key
            
            self.stats.total_input_entities += len(entities)
            self.stats.label_stats[label.value]["input"] = len(entities)

            # Normalize and validate only one write batch at a time. With a
            # stable key there can be ~660k Job nodes; copying that full list
            # three times was enough to exhaust typical workstation memory.
            for i in range(0, len(entities), batch_size):
                normalized = self._normalize_entities(entities[i:i + batch_size], pk)
                valid, invalid = self.validator.validate_entity_list(
                    normalized, entity_def
                )
                batch, duplicate_count = self._deduplicate_entities(valid, pk)
                skipped_count = len(invalid) + duplicate_count
                self.stats.nodes_skipped += skipped_count
                self.stats.label_stats[label.value]["skipped"] += skipped_count
                self.stats.label_stats[label.value]["duplicates"] += duplicate_count

                for invalid_entity in invalid:
                    if len(self.stats.error_details) < MAX_ERROR_DETAILS:
                        self.stats.error_details.append({
                            "label": label.value,
                            "entity_preview": invalid_entity["entity"],
                            "errors": invalid_entity["errors"],
                        })
                    self.stats.errors += 1

                if not batch:
                    continue

                cypher, params = self.cypher_builder.build_batch_merge_nodes(
                    label.value, batch, pk
                )
                    
                # 执行
                result = self.neo4j_connector.execute_write(cypher, params)
                    
                if result.success:
                    processed = 0
                    if result.records:
                        processed = int(result.records[0].get("processed", 0) or 0)
                    elif result.affected_count:
                        processed = min(len(batch), int(result.affected_count))
                    counters = (result.summary or {}).get("counters", {})
                    created = min(
                        processed, int(counters.get("nodes_created", 0) or 0)
                    )
                    updated = max(0, processed - created)
                    self.stats.nodes_created += created
                    self.stats.nodes_updated += updated
                    self.stats.label_stats[label.value]["created"] += created
                    self.stats.label_stats[label.value]["updated"] += updated
                else:
                    logger.error(f"执行失败: {result.error}")
                    self.stats.errors += len(batch)
                    self.stats.label_stats[label.value]["errors"] += len(batch)
                    if len(self.stats.error_details) < MAX_ERROR_DETAILS:
                        self.stats.error_details.append({
                            "label": label.value,
                            "entity_preview": str(batch[0])[:200],
                            "errors": [result.error or "Neo4j write failed"],
                        })
        
        self.stats.end_time = datetime.now().isoformat()
        self.stats.duration_seconds = (datetime.now() - start).total_seconds()
        
        logger.info(f"节点构建完成: "
                   f"输入={self.stats.total_input_entities}, "
                   f"新建={self.stats.nodes_created}, "
                   f"更新={self.stats.nodes_updated}, "
                   f"跳过={self.stats.nodes_skipped}, "
                   f"错误={self.stats.errors}")
        
        return self.stats

    @staticmethod
    def _deduplicate_entities(entities: List[Dict[str, Any]],
                              primary_key: str) -> Tuple[List[Dict[str, Any]], int]:
        """Deduplicate a batch by primary key while retaining richer values."""
        unique: Dict[Any, Dict[str, Any]] = {}
        duplicates = 0
        for entity in entities:
            key = entity.get(primary_key)
            if key not in unique:
                unique[key] = entity.copy()
                continue
            duplicates += 1
            existing = unique[key]
            for prop, value in entity.items():
                if value not in (None, "") and existing.get(prop) in (None, ""):
                    existing[prop] = value
        return list(unique.values()), duplicates
    
    def build_nodes_only(self, 
                         entity_dict: Dict[str, List[Union[str, Dict[str, Any]]]]
                         ) -> Dict[str, List[Tuple[str, Dict[str, Any]]]]:
        """
        仅构建Cypher语句，不执行（用于预览或保存）
        
        Args:
            entity_dict: 实体字典
            
        Returns:
            Dict[str, List[Tuple[str, Dict]]]: 按标签分组的(Cypher, 参数)列表
        """
        cypher_list: Dict[str, List[Tuple[str, Dict[str, Any]]]] = defaultdict(list)
        
        for label_str, entities in entity_dict.items():
            try:
                label = EntityLabel(label_str)
            except ValueError:
                continue
            
            entity_def = self.entity_definitions[label]
            pk = entity_def.primary_key
            normalized_entities = self._normalize_entities(entities, pk)
            valid_entities, _ = self.validator.validate_entity_list(normalized_entities, entity_def)
            
            if valid_entities:
                if len(valid_entities) > 1:
                    cypher, params = self.cypher_builder.build_batch_merge_nodes(
                        label.value, valid_entities, pk
                    )
                    cypher_list[label.value].append((cypher, params))
                else:
                    for entity in valid_entities:
                        cypher, params = self.cypher_builder.build_merge_node_simple(
                            label.value, entity, pk
                        )
                        cypher_list[label.value].append((cypher, params))
        
        return dict(cypher_list)
    
    def _normalize_entities(self, 
                            entities: List[Union[str, Dict[str, Any]]],
                            primary_key: str) -> List[Dict[str, Any]]:
        """
        标准化实体格式
        
        支持字符串和字典两种输入格式
        
        Args:
            entities: 原始实体列表
            primary_key: 主键字段名
            
        Returns:
            List[Dict]: 标准化后的实体列表
        """
        normalized = []
        
        for entity in entities or []:
            if isinstance(entity, str):
                # 字符串格式 → 字典格式
                normalized.append({primary_key: entity.strip()})
            elif isinstance(entity, dict):
                # 字典格式 → 确保主键存在
                if primary_key in entity:
                    normalized.append(entity.copy())
                else:
                    # 尝试从name字段获取
                    if "name" in entity:
                        normalized.append({primary_key: entity["name"], **entity})
                    else:
                        logger.warning(f"实体缺少主键'{primary_key}': {entity}")
            else:
                logger.warning(f"不支持的实体格式: {type(entity)}")
        
        return normalized
    
    def _create_indexes_and_constraints(self):
        """创建索引和约束"""
        if self.neo4j_connector is None:
            return
        
        logger.info("创建索引和约束...")
        
        for label in EntityLabel:
            schema = ENTITY_SCHEMA[label]

            # 创建唯一约束
            pk = schema.get("primary_key", "name")
            if hasattr(self.neo4j_connector, "ensure_unique_constraint"):
                result = self.neo4j_connector.ensure_unique_constraint(label.value, pk)
            else:
                cypher = self.cypher_builder.build_create_constraint(label.value, pk)
                result = self.neo4j_connector.execute(cypher)
            if not result.success:
                raise RuntimeError(
                    f"failed to create uniqueness constraint for {label.value}.{pk}: "
                    f"{result.error}"
                )

            # A uniqueness constraint already provides an index for the
            # primary key, so only create the remaining lookup indexes.
            for prop in schema.get("indexes", []):
                if prop == pk:
                    continue
                cypher = self.cypher_builder.build_create_index(label.value, prop)
                result = self.neo4j_connector.execute(cypher)
                if not result.success:
                    raise RuntimeError(
                        f"failed to create index for {label.value}.{prop}: {result.error}"
                    )
    
    def get_stats(self) -> Dict[str, Any]:
        """获取构建统计"""
        return self.stats.to_dict()
    
    def print_stats(self):
        """打印构建统计报告"""
        stats = self.get_stats()
        
        print("\n" + "=" * 60)
        print("📊 节点构建统计报告")
        print("=" * 60)
        print(f"总输入实体: {stats['total_input_entities']}")
        print(f"新建节点: {stats['nodes_created']}")
        print(f"已存在/更新节点: {stats['nodes_updated']}")
        print(f"跳过: {stats['nodes_skipped']}")
        print(f"错误: {stats['errors']}")
        print(f"耗时: {stats['duration_seconds']:.2f}秒")
        
        print(f"\n各标签统计:")
        for label, label_stats in sorted(stats['label_stats'].items()):
            if any(v > 0 for v in label_stats.values()):
                print(f"  [{label}]")
                for stat_name, count in sorted(label_stats.items()):
                    print(f"    {stat_name}: {count}")
        
        if stats['error_details']:
            print(f"\n⚠️ 错误详情 (前5条):")
            for detail in stats['error_details'][:5]:
                print(f"  [{detail['label']}] {detail['entity_preview'][:80]}")
                for err in detail.get('errors', []):
                    print(f"    - {err}")
        
        print("-" * 60)


# ==================== 数据格式转换器 ====================

class EntityDataConverter:
    """
    实体数据格式转换器
    
    功能：
    - 从映射结果提取实体数据
    - 从DataFrame转换
    - 从JSON文件加载
    """

    @staticmethod
    def _clean_name(value: Any) -> str:
        """Normalize an entity key consistently with relation extraction."""
        if value is None:
            return ""
        if isinstance(value, float) and not math.isfinite(value):
            return ""
        return re.sub(r'\s+', ' ', str(value)).strip()

    @staticmethod
    def _fill_missing(target: Dict[str, Any], incoming: Dict[str, Any]) -> None:
        """Retain later non-empty metadata for an already-seen entity."""
        for key, value in incoming.items():
            if value not in (None, "") and target.get(key) in (None, ""):
                target[key] = value
    
    @staticmethod
    def from_mapping_results(mapping_results: List[Dict[str, Any]]) -> Dict[str, List[Dict[str, Any]]]:
        """
        从entity_mapping.py的输出转换实体数据
        
        Args:
            mapping_results: 映射结果列表
            
        Returns:
            Dict: 按类型分组的实体数据
        """
        entity_dict = defaultdict(list)
        
        label_map = {
            "keyword": "Keyword",
            "company": "Company",
            "job": "Job",
            "location": "WorkPlace",
            "workplace": "WorkPlace",
            "education": "Education",
            "experience": "Experience",
            "skill": "Skill",
        }

        for result in mapping_results:
            raw_type = result.get("entity_type", "")
            if hasattr(raw_type, "value"):
                raw_type = raw_type.value
            entity_type = label_map.get(str(raw_type).strip().casefold())
            standard_name = EntityDataConverter._clean_name(
                result.get("standard", result.get("original", ""))
            )

            if entity_type and standard_name:
                entity_dict[entity_type].append({
                    "name": standard_name,
                    "original_name": result.get("original", ""),
                    "confidence": result.get("confidence", 1.0),
                })
            elif raw_type:
                logger.warning("映射结果包含不支持的实体类型: %s", raw_type)
        
        return dict(entity_dict)
    
    @staticmethod
    def from_cleaned_records(
        records: List[Dict[str, Any]],
        include_job_descriptions: bool = False,
    ) -> Dict[str, List[Dict[str, Any]]]:
        """
        从data_cleaning.py的清洗结果提取实体数据
        
        Args:
            records: 清洗后的招聘记录列表
            
        Returns:
            Dict: 按类型分组的实体数据
        """
        entity_dict = defaultdict(list)
        
        # 去重集合
        seen_keywords: Set[str] = set()
        seen_companies: Set[str] = set()
        seen_jobs: Set[str] = set()
        seen_workplaces: Set[str] = set()
        seen_educations: Set[str] = set()
        seen_experiences: Set[str] = set()
        seen_skills: Set[str] = set()

        company_nodes: Dict[str, Dict[str, Any]] = {}
        job_nodes: Dict[str, Dict[str, Any]] = {}
        workplace_nodes: Dict[str, Dict[str, Any]] = {}
        experience_nodes: Dict[str, Dict[str, Any]] = {}
        skill_nodes: Dict[str, Dict[str, Any]] = {}
        
        for record in records:
            # AI关键词
            keywords = record.get("ai_keywords") or [record.get("ai_keyword")]
            if isinstance(keywords, str):
                keywords = re.split(r'[,，;；、|/]+', keywords)
            elif not isinstance(keywords, (list, tuple, set)):
                keywords = [keywords]
            for keyword in keywords:
                keyword = EntityDataConverter._clean_name(keyword)
                if keyword and keyword not in seen_keywords:
                    seen_keywords.add(keyword)
                    entity_dict["Keyword"].append({"name": keyword})
            
            # 企业
            company = EntityDataConverter._clean_name(record.get("company_name"))
            company_location = EntityDataConverter._clean_name(
                record.get("company_location")
            )
            if company and company not in seen_companies:
                seen_companies.add(company)
                company_node = {
                    "name": company,
                    "company_location": company_location,
                }
                company_nodes[company] = company_node
                entity_dict["Company"].append(company_node)
            elif company:
                EntityDataConverter._fill_missing(
                    company_nodes[company], {"company_location": company_location}
                )
            
            # 岗位
            job_title = EntityDataConverter._clean_name(record.get("job_name"))
            job_key = EntityDataConverter._clean_name(
                record.get("job_key") or record.get("job_id") or job_title
            )
            if job_key and job_key not in seen_jobs:
                seen_jobs.add(job_key)
                job_entity = {
                    # Relationships use the stable internal key. The public
                    # title remains available for display and fuzzy search.
                    "name": job_key,
                    "job_id": record.get("job_id") or job_key,
                    "title": job_title or job_key,
                    "job_category": record.get("job_category", ""),
                    "primary_class": record.get("primary_class", ""),
                    "min_salary": record.get("min_salary"),
                    "max_salary": record.get("max_salary"),
                    "recruit_num": record.get("recruit_num"),
                    "publish_date": record.get("publish_date"),
                    "end_date": record.get("end_date"),
                    "publish_year": record.get("publish_year"),
                    "end_year": record.get("end_year"),
                    "data_source": record.get("data_source", ""),
                }
                if include_job_descriptions:
                    job_entity["job_desc"] = record.get("job_desc", "")
                job_nodes[job_key] = job_entity
                entity_dict["Job"].append(job_entity)
            elif job_key:
                incoming = {
                    "job_id": record.get("job_id") or job_key,
                    "title": job_title or job_key,
                    "job_category": record.get("job_category", ""),
                    "primary_class": record.get("primary_class", ""),
                    "min_salary": record.get("min_salary"),
                    "max_salary": record.get("max_salary"),
                    "recruit_num": record.get("recruit_num"),
                    "publish_date": record.get("publish_date"),
                    "end_date": record.get("end_date"),
                    "publish_year": record.get("publish_year"),
                    "end_year": record.get("end_year"),
                    "data_source": record.get("data_source", ""),
                }
                if include_job_descriptions:
                    incoming["job_desc"] = record.get("job_desc", "")
                EntityDataConverter._fill_missing(job_nodes[job_key], incoming)
            
            # 工作地点
            city = EntityDataConverter._clean_name(record.get("city"))
            district = EntityDataConverter._clean_name(record.get("district"))
            work_address = EntityDataConverter._clean_name(record.get("work_address"))
            
            if city or district or work_address:
                location_parts = []
                if city:
                    location_parts.append(str(city).strip())
                if district:
                    location_parts.append(str(district).strip())
                location = "-".join(location_parts)
                address = str(work_address).strip() if work_address else ""
                if not location:
                    location = address
                
                if location and location not in seen_workplaces:
                    seen_workplaces.add(location)
                    workplace = {
                        "name": location,
                        "city": city,
                        "district": district,
                    }
                    if not location_parts and address:
                        workplace["work_address"] = address
                    workplace_nodes[location] = workplace
                    entity_dict["WorkPlace"].append(workplace)
                elif location:
                    incoming = {"city": city, "district": district}
                    if not location_parts and address:
                        incoming["work_address"] = address
                    EntityDataConverter._fill_missing(
                        workplace_nodes[location], incoming
                    )
            
            # 学历
            edu = EntityDataConverter._clean_name(record.get("edu_require"))
            if edu and edu != "不限" and edu not in seen_educations:
                seen_educations.add(edu)
                entity_dict["Education"].append({"name": edu})
            
            # 经验
            exp_str = EntityDataConverter._clean_name(record.get("exp_require"))
            if exp_str and exp_str not in seen_experiences:
                seen_experiences.add(exp_str)
                experience_node = {
                    "name": exp_str,
                    "exp_min_year": record.get("exp_min_year"),
                }
                experience_nodes[exp_str] = experience_node
                entity_dict["Experience"].append(experience_node)
            elif exp_str:
                EntityDataConverter._fill_missing(experience_nodes[exp_str], {
                    "exp_min_year": record.get("exp_min_year"),
                })
            
            # 技能
            skills = record.get("skills", [])
            if isinstance(skills, str):
                # Keep slash-containing names such as CI/CD intact; relation
                # extraction follows the same separator contract.
                skills = re.split(r'[,，;；、|]+', skills)
            elif not isinstance(skills, (list, tuple, set)):
                skills = [skills]
            
            for skill in skills:
                skill_name = EntityDataConverter._clean_name(skill)
                if skill_name and skill_name not in seen_skills:
                    seen_skills.add(skill_name)
                    skill_node = {
                        "name": skill_name,
                        "skill_type": record.get("skill_type", ""),
                    }
                    skill_nodes[skill_name] = skill_node
                    entity_dict["Skill"].append(skill_node)
                elif skill_name:
                    EntityDataConverter._fill_missing(skill_nodes[skill_name], {
                        "skill_type": record.get("skill_type", ""),
                    })
        
        return dict(entity_dict)
    
    @staticmethod
    def from_json_file(filepath: str) -> Dict[str, List[Dict[str, Any]]]:
        """从JSON文件加载实体数据"""
        with open(filepath, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return data


# ==================== 便捷函数 ====================

def build_nodes_from_records(records: List[Dict[str, Any]], 
                              neo4j_connector) -> NodeBuildStats:
    """
    从清洗后的记录直接构建节点（便捷函数）
    
    Args:
        records: 清洗后的招聘记录
        neo4j_connector: Neo4j连接器
        
    Returns:
        NodeBuildStats: 构建统计
    """
    # 转换数据
    entity_dict = EntityDataConverter.from_cleaned_records(records)
    
    # 构建节点
    builder = NodeBuilder(neo4j_connector)
    stats = builder.build_and_execute(entity_dict)
    
    return stats


def build_nodes_from_dict(entity_dict: Dict[str, List[Union[str, Dict]]],
                           neo4j_connector) -> NodeBuildStats:
    """
    从实体字典构建节点（便捷函数）
    
    Args:
        entity_dict: 实体字典
        neo4j_connector: Neo4j连接器
        
    Returns:
        NodeBuildStats: 构建统计
    """
    builder = NodeBuilder(neo4j_connector)
    return builder.build_and_execute(entity_dict)


def generate_cypher_preview(entity_dict: Dict[str, List[Union[str, Dict]]]) -> str:
    """
    生成Cypher预览（不执行）
    
    Args:
        entity_dict: 实体字典
        
    Returns:
        str: Cypher语句预览
    """
    builder = NodeBuilder()
    cypher_list = builder.build_nodes_only(entity_dict)
    
    lines = []
    for label, stmts in cypher_list.items():
        lines.append(f"// ===== {label} 节点 =====")
        for cypher, params in stmts:
            lines.append(f"// 参数: {json.dumps(params, ensure_ascii=False)[:200]}")
            lines.append(cypher)
            lines.append("")
    
    return "\n".join(lines)


# ==================== 使用示例与测试 ====================

if __name__ == "__main__":
    # ===== 示例1：简单字符串输入 =====
    print("=" * 60)
    print("示例1：简单字符串实体输入")
    print("=" * 60)
    
    simple_entities = {
        "Skill": ["SQL", "Python", "Java", "PyTorch", "MySQL"],
        "Job": ["数据分析师", "算法工程师"],
        "Company": ["华为技术有限公司", "阿里巴巴"],
    }
    
    builder = NodeBuilder()
    cypher_preview = generate_cypher_preview(simple_entities)
    print(cypher_preview[:500])
    
    # ===== 示例2：完整属性输入 =====
    print("\n" + "=" * 60)
    print("示例2：完整属性实体输入")
    print("=" * 60)
    
    full_entities = {
        "Job": [
            {
                "name": "行情分析师 (MJ011153)",
                "publish_year": 2022,
                "min_salary": 8000,
                "max_salary": 15000,
                "data_source": "平台4",
                "job_category": "全职",
            }
        ],
        "Skill": [
            {"name": "Python", "skill_type": "编程语言"},
            {"name": "SQL", "skill_type": "数据库"},
            {"name": "PyTorch", "skill_type": "AI框架"},
        ],
        "Company": [
            {
                "name": "牧原肉食品有限公司",
                "company_location": "南阳·内乡县",
            }
        ],
        "WorkPlace": [
            {
                "name": "南阳-内乡县",
                "city": "南阳",
                "district": "内乡县",
            }
        ],
        "Education": [
            {"name": "本科"},
        ],
        "Experience": [
            {"name": "不限", "exp_min_year": 0.0},
        ],
        "Keyword": [
            {"name": "大数据分析"},
        ],
    }
    
    # 生成Cypher预览
    cypher_preview = generate_cypher_preview(full_entities)
    print(cypher_preview[:800])
    
    # ===== 示例3：从清洗记录转换 =====
    print("\n" + "=" * 60)
    print("示例3：从清洗记录提取实体")
    print("=" * 60)
    
    sample_records = [
        {
            "ai_keyword": "智能客服",
            "company_name": "阳光数智科技有限责任公司",
            "job_name": "Java开发工程师（智能客服方向）",
            "city": "北京",
            "district": "通州区",
            "edu_require": "本科",
            "exp_require": "5年及以上",
            "exp_min_year": 5.0,
            "skills": ["Java", "Python", "Spring-AI", "MySQL"],
            "publish_year": 2026,
            "data_source": "平台2",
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
            "skills": ["Python", "PyTorch", "TensorFlow"],
            "publish_year": 2025,
            "data_source": "平台10",
        },
    ]
    
    entity_dict = EntityDataConverter.from_cleaned_records(sample_records)
    
    print(f"提取实体统计:")
    for label, entities in entity_dict.items():
        print(f"  {label}: {len(entities)} 个")
    
    print(f"\nSkill实体详情:")
    for entity in entity_dict.get("Skill", []):
        print(f"  - {entity['name']}")
    
    # ===== 示例4：数据验证测试 =====
    print("\n" + "=" * 60)
    print("示例4：数据验证")
    print("=" * 60)
    
    validator = EntityValidator()
    
    # 有效数据
    valid_job = {"name": "Python工程师", "publish_year": 2024, "min_salary": 15000}
    is_valid, errors = validator.validate_entity(
        valid_job, 
        EntityDefinition("Job", "name", ["name"], ["publish_year", "min_salary"])
    )
    print(f"有效数据: {is_valid}")
    
    # 无效数据（缺少name）
    invalid_job = {"publish_year": 2024}
    is_valid, errors = validator.validate_entity(
        invalid_job,
        EntityDefinition("Job", "name", ["name"], ["publish_year"])
    )
    print(f"无效数据: {is_valid}, 错误: {errors}")
    
    # 无效数据（薪资异常）
    invalid_salary = {"name": "工程师", "min_salary": 50000, "max_salary": 30000}
    is_valid, errors = validator.validate_entity(
        invalid_salary,
        EntityDefinition("Job", "name", ["name"], ["min_salary", "max_salary"])
    )
    print(f"薪资异常: {is_valid}, 错误: {errors}")
