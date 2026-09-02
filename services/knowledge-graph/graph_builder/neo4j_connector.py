"""
Neo4j图数据库连接器 - neo4j_connector.py
封装Neo4j数据库通信，实现知识图谱持久化存储

功能：
1. 数据库连接管理（连接池、自动重连）
2. Cypher语句执行（参数化查询、注入防护）
3. 批量事务处理（高性能批量导入）
4. 查询结果解析（Record→字典列表）
5. 图谱管理（清空、统计、索引创建）
6. 异常处理（超时、认证、语法错误）
7. 数据验证（节点/关系完整性检查）

上游：relation_extraction.py 生成的Cypher语句
下游：Neo4j图数据库持久化存储

Author: 知识图谱团队
Version: 1.0.0
"""

import json
import logging
import time
import re
import math
import os
from collections.abc import Mapping
from typing import Dict, List, Tuple, Any, Optional, Union, Generator
from dataclasses import dataclass, field, asdict
from datetime import datetime
from enum import Enum
from contextlib import contextmanager
from collections import defaultdict

# Neo4j驱动
try:
    from neo4j import GraphDatabase, Driver, Session, Transaction
    from neo4j.exceptions import (
        Neo4jError,
        ServiceUnavailable,
        AuthError,
        SessionExpired,
        TransientError,
        ConstraintError,
    )
    NEO4J_AVAILABLE = True
except ImportError:
    NEO4J_AVAILABLE = False
    # 创建占位符类以便代码可以加载
    class GraphDatabase:
        @staticmethod
        def driver(*args, **kwargs):
            raise ImportError("neo4j-driver未安装，请执行: pip install neo4j")

    class Driver:
        pass

    class Session:
        pass

    class Transaction:
        pass
    
    class Neo4jError(Exception):
        pass
    
    class ServiceUnavailable(Exception):
        pass
    
    class AuthError(Exception):
        pass
    
    class SessionExpired(Exception):
        pass
    
    class TransientError(Exception):
        pass
    
    class ConstraintError(Exception):
        pass

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)
# Neo4j logs every harmless IF NOT EXISTS notification at INFO by default,
# which made startup output hundreds of lines on repeat runs.
logging.getLogger("neo4j.notifications").setLevel(logging.WARNING)


def _cypher_identifier(value: str, kind: str = "identifier") -> str:
    """Safely quote a non-parameterizable Cypher identifier."""
    if not isinstance(value, str) or not value.strip() or "\x00" in value:
        raise ValueError(f"invalid Cypher {kind}: {value!r}")
    return f"`{value.strip().replace('`', '``')}`"


def _sanitize_property_value(value: Any) -> Any:
    """Convert arbitrary Python values to Neo4j property-safe values."""
    if value is None or isinstance(value, (str, bool, int)):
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


# ==================== 枚举与常量 ====================

class QueryType(str, Enum):
    """查询类型枚举"""
    WRITE = "write"        # 写入操作（CREATE/MERGE/DELETE/SET）
    READ = "read"          # 读取操作（MATCH/RETURN）
    SCHEMA = "schema"      # 模式操作（CREATE INDEX/CONSTRAINT）
    ADMIN = "admin"        # 管理操作（SHOW/DROP）


class ConnectionStatus(str, Enum):
    """连接状态枚举"""
    DISCONNECTED = "disconnected"
    CONNECTING = "connecting"
    CONNECTED = "connected"
    RECONNECTING = "reconnecting"
    ERROR = "error"


@dataclass
class Neo4jConfig:
    """Neo4j连接配置"""
    uri: str = "bolt://localhost:7687"
    username: str = "neo4j"
    password: str = ""
    database: str = "neo4j"
    
    # 连接池配置
    max_connection_lifetime: int = 3600  # 连接最大生命周期（秒）
    max_connection_pool_size: int = 50   # 连接池最大大小
    connection_acquisition_timeout: int = 60  # 获取连接超时（秒）
    connection_timeout: int = 30         # 连接超时（秒）
    
    # 重试配置
    max_retry_attempts: int = 3          # 最大重试次数
    retry_delay: float = 1.0             # 重试延迟（秒）
    retry_backoff: float = 2.0           # 重试退避因子
    
    # 批量操作配置
    batch_size: int = 1000               # 批量提交大小
    batch_timeout: int = 300             # 批量操作超时（秒）
    
    # SSL配置
    encrypted: bool = False
    trust_certificate: bool = False
    
    def to_dict(self) -> Dict[str, Any]:
        """转换为字典（隐藏密码）"""
        d = asdict(self)
        d["password"] = "******"
        return d


@dataclass
class ExecutionResult:
    """执行结果"""
    success: bool
    query_type: QueryType
    summary: Optional[Dict[str, Any]] = None
    records: Optional[List[Dict[str, Any]]] = None
    error: Optional[str] = None
    execution_time: float = 0.0
    affected_count: int = 0
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "success": self.success,
            "query_type": self.query_type.value,
            "summary": self.summary,
            "records": self.records[:10] if self.records else None,  # 只返回前10条预览
            "total_records": len(self.records) if self.records else 0,
            "error": self.error,
            "execution_time": round(self.execution_time, 4),
            "affected_count": self.affected_count,
        }


@dataclass
class GraphStats:
    """图谱统计信息"""
    total_nodes: int = 0
    total_relations: int = 0
    node_labels: Dict[str, int] = field(default_factory=dict)
    relation_types: Dict[str, int] = field(default_factory=dict)
    database_size: str = ""
    last_updated: Optional[str] = None
    
    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# ==================== 连接管理器 ====================

class ConnectionManager:
    """
    Neo4j连接管理器
    
    功能：
    - 驱动实例生命周期管理
    - 连接池配置
    - 自动重连
    - 健康检查
    """
    
    def __init__(self, config: Neo4jConfig):
        """
        初始化连接管理器
        
        Args:
            config: Neo4j连接配置
        """
        self.config = config
        self._driver: Optional[Driver] = None
        self._status = ConnectionStatus.DISCONNECTED
        self._created_at: Optional[datetime] = None
        self._last_health_check: Optional[datetime] = None
    
    @property
    def status(self) -> ConnectionStatus:
        """获取连接状态"""
        return self._status
    
    @property
    def is_connected(self) -> bool:
        """是否已连接"""
        return self._status == ConnectionStatus.CONNECTED and self._driver is not None
    
    def connect(self) -> bool:
        """
        建立数据库连接
        
        Returns:
            bool: 连接是否成功
        """
        if not NEO4J_AVAILABLE:
            logger.error("neo4j-driver未安装")
            self._status = ConnectionStatus.ERROR
            return False
        
        try:
            self._status = ConnectionStatus.CONNECTING
            logger.info(f"正在连接Neo4j: {self.config.uri}")

            if self._driver is not None:
                self._driver.close()
                self._driver = None

            driver_options = dict(
                max_connection_lifetime=self.config.max_connection_lifetime,
                max_connection_pool_size=self.config.max_connection_pool_size,
                connection_acquisition_timeout=self.config.connection_acquisition_timeout,
                connection_timeout=self.config.connection_timeout,
            )
            # Encryption is encoded by neo4j+s:// and neo4j+ssc://. Passing the
            # separate option with those schemes is rejected by the driver.
            if self.config.encrypted and not re.match(
                r"^(?:neo4j|bolt)\+(?:s|ssc)://", self.config.uri, re.IGNORECASE
            ):
                driver_options["encrypted"] = True

            self._driver = GraphDatabase.driver(
                self.config.uri,
                auth=(self.config.username, self.config.password),
                **driver_options,
            )
            
            # 验证连接
            self._verify_connection()
            
            self._status = ConnectionStatus.CONNECTED
            self._created_at = datetime.now()
            logger.info(f"Neo4j连接成功 (数据库: {self.config.database})")
            return True
            
        except AuthError as e:
            logger.error(f"认证失败: {e}")
            self._status = ConnectionStatus.ERROR
            self._close_failed_driver()
            return False
        except ServiceUnavailable as e:
            logger.error(f"服务不可用: {e}")
            self._status = ConnectionStatus.ERROR
            self._close_failed_driver()
            return False
        except Exception as e:
            logger.error(f"连接失败: {e}")
            self._status = ConnectionStatus.ERROR
            self._close_failed_driver()
            return False

    def _close_failed_driver(self) -> None:
        if self._driver is not None:
            try:
                self._driver.close()
            except Exception:
                pass
            self._driver = None
    
    def _verify_connection(self):
        """验证连接是否有效"""
        if self._driver:
            with self._driver.session(database=self.config.database) as session:
                session.run("RETURN 1 AS test").single()
    
    def reconnect(self) -> bool:
        """
        重新连接
        
        Returns:
            bool: 重连是否成功
        """
        logger.info("尝试重新连接Neo4j...")
        self._status = ConnectionStatus.RECONNECTING
        self.disconnect()
        time.sleep(1)
        return self.connect()
    
    def disconnect(self):
        """断开连接"""
        if self._driver:
            try:
                self._driver.close()
                logger.info("Neo4j连接已关闭")
            except Exception as e:
                logger.error(f"关闭连接时出错: {e}")
            finally:
                self._driver = None
                self._status = ConnectionStatus.DISCONNECTED
    
    def health_check(self) -> bool:
        """
        健康检查
        
        Returns:
            bool: 连接是否健康
        """
        if not self.is_connected:
            return False
        
        try:
            self._verify_connection()
            self._last_health_check = datetime.now()
            return True
        except Exception:
            logger.warning("健康检查失败")
            return False
    
    @contextmanager
    def get_session(self, database: Optional[str] = None) -> Generator[Session, None, None]:
        """
        获取数据库会话（上下文管理器）
        
        Args:
            database: 数据库名称（可选）
            
        Yields:
            Session: Neo4j会话
        """
        if not self.is_connected:
            raise ConnectionError("未连接到Neo4j数据库")
        
        db = database or self.config.database
        session = self._driver.session(database=db)
        
        try:
            yield session
        finally:
            session.close()
    
    def __enter__(self):
        if not self.is_connected:
            self.connect()
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        self.disconnect()
    
    def __del__(self):
        self.disconnect()


# ==================== 查询构建器 ====================

class QueryBuilder:
    """
    Cypher查询构建器
    
    功能：
    - 安全的参数化查询构建
    - 常见查询模板
    - 批量操作语句生成
    """
    
    @staticmethod
    def sanitize_identifier(name: str) -> str:
        """
        清理标识符（防止注入）
        
        Args:
            name: 原始名称
            
        Returns:
            str: 安全的标识符
        """
        # 移除危险字符
        safe = re.sub(r'[^\w\u4e00-\u9fff\-\s()（）\[\]【】]', '', name)
        return safe.strip()
    
    @staticmethod
    def build_create_node(label: str, properties: Dict[str, Any]) -> Tuple[str, Dict[str, Any]]:
        """
        构建创建节点语句
        
        Args:
            label: 节点标签
            properties: 节点属性
            
        Returns:
            Tuple[str, Dict]: (Cypher语句, 参数字典)
        """
        if not properties:
            raise ValueError("properties must not be empty")
        label_id = _cypher_identifier(label, "label")
        params = {}
        sanitized_properties = {}
        for key, value in properties.items():
            key_id = _cypher_identifier(key, "property")
            sanitized_properties[key] = _sanitize_property_value(value)

        # ``name`` is the project-wide node identity. Mutable metadata belongs
        # in SET; including it in MERGE creates duplicates when it changes.
        match_keys = ["name"] if sanitized_properties.get("name") not in (None, "") else list(sanitized_properties)
        match_parts = []
        for key in match_keys:
            param_name = f"match_{len(match_parts)}"
            params[param_name] = sanitized_properties[key]
            match_parts.append(
                f"{_cypher_identifier(key, 'property')}: ${param_name}"
            )

        set_parts = []
        for key, value in sanitized_properties.items():
            if key in match_keys or value is None:
                continue
            param_name = f"set_{len(set_parts)}"
            params[param_name] = value
            set_parts.append(
                f"n.{_cypher_identifier(key, 'property')} = ${param_name}"
            )

        prop_str = "{" + ", ".join(match_parts) + "}"
        cypher = f"MERGE (n:{label_id} {prop_str})"
        if set_parts:
            cypher += "\nSET " + ", ".join(set_parts)
        cypher += "\nRETURN count(n) AS processed"
        
        return cypher, params
    
    @staticmethod
    def build_create_relation(
        head_label: str,
        head_match: Dict[str, Any],
        tail_label: str,
        tail_match: Dict[str, Any],
        relation_type: str,
        relation_properties: Optional[Dict[str, Any]] = None
    ) -> Tuple[str, Dict[str, Any]]:
        """
        构建创建关系语句
        
        Args:
            head_label: 头实体标签
            head_match: 头实体匹配属性
            tail_label: 尾实体标签
            tail_match: 尾实体匹配属性
            relation_type: 关系类型
            relation_properties: 关系属性
            
        Returns:
            Tuple[str, Dict]: (Cypher语句, 参数字典)
        """
        if not head_match or not tail_match:
            raise ValueError("head and tail match properties must not be empty")
        head_label_id = _cypher_identifier(head_label, "label")
        tail_label_id = _cypher_identifier(tail_label, "label")
        relation_type_id = _cypher_identifier(relation_type, "relationship type")
        params = {}
        
        # 头实体匹配条件
        head_conditions = []
        for key, value in head_match.items():
            key_id = _cypher_identifier(key, "property")
            param_name = f"head_{len(head_conditions)}"
            params[param_name] = _sanitize_property_value(value)
            head_conditions.append(f"h.{key_id} = ${param_name}")
        
        # 尾实体匹配条件
        tail_conditions = []
        for key, value in tail_match.items():
            key_id = _cypher_identifier(key, "property")
            param_name = f"tail_{len(tail_conditions)}"
            params[param_name] = _sanitize_property_value(value)
            tail_conditions.append(f"t.{key_id} = ${param_name}")
        
        # 关系属性
        set_parts = []
        if relation_properties:
            for key, value in relation_properties.items():
                sanitized = _sanitize_property_value(value)
                if sanitized is None:
                    continue
                key_id = _cypher_identifier(key, "relationship property")
                param_name = f"rel_{len(set_parts)}"
                params[param_name] = sanitized
                set_parts.append(f"r.{key_id} = ${param_name}")
        
        cypher = (
            f"MATCH (h:{head_label_id}) WHERE {' AND '.join(head_conditions)}\n"
            f"MATCH (t:{tail_label_id}) WHERE {' AND '.join(tail_conditions)}\n"
            f"MERGE (h)-[r:{relation_type_id}]->(t)\n"
        )
        if set_parts:
            cypher += "SET " + ", ".join(set_parts) + "\n"
        cypher += "RETURN count(r) AS processed"
        
        return cypher, params
    
    @staticmethod
    def build_batch_create_nodes(
        label: str,
        nodes: List[Dict[str, Any]],
        unique_key: str = "name"
    ) -> Tuple[str, Dict[str, Any]]:
        """
        构建批量创建节点语句
        
        Args:
            label: 节点标签
            nodes: 节点属性列表
            unique_key: 唯一键
            
        Returns:
            Tuple[str, Dict]: (Cypher语句, 参数字典)
        """
        label_id = _cypher_identifier(label, "label")
        unique_key_id = _cypher_identifier(unique_key, "property")
        cleaned_nodes = []
        for node in nodes:
            if not isinstance(node, Mapping):
                continue
            cleaned = {
                str(key): _sanitize_property_value(value)
                for key, value in node.items()
                if value is not None
            }
            for key in cleaned:
                _cypher_identifier(key, "property")
            if cleaned.get(unique_key) not in (None, ""):
                cleaned_nodes.append(cleaned)
        params = {"batch": cleaned_nodes}
        cypher = (
            f"UNWIND $batch AS row\n"
            f"MERGE (n:{label_id} {{{unique_key_id}: row.{unique_key_id}}})\n"
            f"SET n += row\n"
            f"RETURN count(n) AS processed"
        )
        return cypher, params
    
    @staticmethod
    def build_batch_create_relations(
        head_label: str,
        tail_label: str,
        relation_type: str,
        relations: List[Dict[str, Any]],
        head_key: str = "head_name",
        tail_key: str = "tail_name"
    ) -> Tuple[str, Dict[str, Any]]:
        """
        构建批量创建关系语句
        
        Args:
            head_label: 头实体标签
            tail_label: 尾实体标签
            relation_type: 关系类型
            relations: 关系数据列表
            head_key: 头实体匹配键
            tail_key: 尾实体匹配键
            
        Returns:
            Tuple[str, Dict]: (Cypher语句, 参数字典)
        """
        head_label_id = _cypher_identifier(head_label, "label")
        tail_label_id = _cypher_identifier(tail_label, "label")
        relation_type_id = _cypher_identifier(relation_type, "relationship type")
        _cypher_identifier(head_key, "batch key")
        _cypher_identifier(tail_key, "batch key")
        cleaned_relations = []
        for relation in relations:
            if not isinstance(relation, Mapping):
                continue
            head_name = _sanitize_property_value(relation.get(head_key))
            tail_name = _sanitize_property_value(relation.get(tail_key))
            if head_name in (None, "") or tail_name in (None, ""):
                continue
            properties = relation.get("properties")
            if not isinstance(properties, Mapping):
                properties = {}
            cleaned_properties = {}
            for key, value in properties.items():
                key = str(key)
                _cypher_identifier(key, "relationship property")
                sanitized = _sanitize_property_value(value)
                if sanitized is not None:
                    cleaned_properties[key] = sanitized
            cleaned_relations.append({
                "head_name": head_name,
                "tail_name": tail_name,
                "properties": cleaned_properties,
            })
        params = {"batch": cleaned_relations}
        
        cypher = (
            f"UNWIND $batch AS row\n"
            f"MATCH (h:{head_label_id} {{`name`: row.head_name}})\n"
            f"MATCH (t:{tail_label_id} {{`name`: row.tail_name}})\n"
            f"MERGE (h)-[r:{relation_type_id}]->(t)\n"
            f"SET r += row.properties\n"
            f"RETURN count(r) AS processed"
        )
        
        return cypher, params
    
    @staticmethod
    def build_clear_database() -> str:
        """构建小型数据库的一次性清空语句（兼容旧调用方）。"""
        return "MATCH (n) DETACH DELETE n"

    @staticmethod
    def build_clear_relationship_batch() -> str:
        """构建有界关系删除语句，避免大型图单事务内存溢出。"""
        return (
            "MATCH ()-[r]->() "
            "WITH r LIMIT $batch_size "
            "DELETE r "
            "RETURN count(r) AS deleted"
        )

    @staticmethod
    def build_clear_node_batch() -> str:
        """在关系清空后分批删除节点。"""
        return (
            "MATCH (n) "
            "WITH n LIMIT $batch_size "
            "DELETE n "
            "RETURN count(n) AS deleted"
        )
    
    @staticmethod
    def build_count_nodes(label: Optional[str] = None) -> str:
        """构建节点计数语句"""
        if label:
            return f"MATCH (n:{_cypher_identifier(label, 'label')}) RETURN count(n) AS count"
        return "MATCH (n) RETURN count(n) AS count"
    
    @staticmethod
    def build_count_relations(rel_type: Optional[str] = None) -> str:
        """构建关系计数语句"""
        if rel_type:
            return (
                f"MATCH ()-[r:{_cypher_identifier(rel_type, 'relationship type')}]->() "
                f"RETURN count(r) AS count"
            )
        return "MATCH ()-[r]->() RETURN count(r) AS count"
    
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
        constraint_name = f"constraint_{label}_{property_name}"
        return (
            f"CREATE CONSTRAINT {_cypher_identifier(constraint_name, 'constraint')} IF NOT EXISTS "
            f"FOR (n:{_cypher_identifier(label, 'label')}) "
            f"REQUIRE n.{_cypher_identifier(property_name, 'property')} IS UNIQUE"
        )


# ==================== 结果解析器 ====================

class ResultParser:
    """
    Neo4j结果解析器
    
    将Neo4j原生Record对象解析为Python数据结构
    """
    
    @staticmethod
    def parse_record(record: Any) -> Dict[str, Any]:
        """
        解析单条Record
        
        Args:
            record: Neo4j Record对象
            
        Returns:
            Dict: 解析后的字典
        """
        if record is None:
            return {}
        
        result = {}
        for key in record.keys():
            value = record[key]
            result[key] = ResultParser._parse_value(value)
        
        return result
    
    @staticmethod
    def parse_records(records: List[Any]) -> List[Dict[str, Any]]:
        """
        解析Record列表
        
        Args:
            records: Record列表
            
        Returns:
            List[Dict]: 字典列表
        """
        return [ResultParser.parse_record(r) for r in records]
    
    @staticmethod
    def _parse_value(value: Any) -> Any:
        """
        递归解析单个值
        
        Args:
            value: 原始值
            
        Returns:
            Any: 解析后的值
        """
        if value is None:
            return None
        
        # Neo4j Node
        if hasattr(value, 'labels') and hasattr(value, 'items'):
            return {
                "labels": list(value.labels),
                "properties": dict(value.items()),
                "element_id": str(value.element_id) if hasattr(value, 'element_id') else None,
            }
        
        # Neo4j Relationship
        if hasattr(value, 'type') and hasattr(value, 'nodes'):
            return {
                "type": str(value.type),
                "properties": dict(value.items()),
                "start_node": ResultParser._parse_value(value.start_node) if hasattr(value, 'start_node') else None,
                "end_node": ResultParser._parse_value(value.end_node) if hasattr(value, 'end_node') else None,
            }
        
        # Neo4j Path
        if hasattr(value, 'nodes') and hasattr(value, 'relationships'):
            return {
                "nodes": [ResultParser._parse_value(n) for n in value.nodes],
                "relationships": [ResultParser._parse_value(r) for r in value.relationships],
            }
        
        # 日期时间类型
        if hasattr(value, 'iso_format'):
            return value.iso_format()
        
        if isinstance(value, (list, tuple)):
            return [ResultParser._parse_value(item) for item in value]

        if isinstance(value, dict):
            return {key: ResultParser._parse_value(item) for key, item in value.items()}

        # 基本类型直接返回
        if isinstance(value, (int, float, str, bool)):
            return value
        
        return str(value)
    
    @staticmethod
    def extract_summary(result: Any) -> Dict[str, Any]:
        """
        提取执行摘要
        
        Args:
            result: Neo4j Result对象
            
        Returns:
            Dict: 摘要信息
        """
        if result is None:
            return {}
        
        try:
            summary = result.consume()
            return {
                "query_type": str(summary.query_type),
                "counters": {
                    "nodes_created": summary.counters.nodes_created,
                    "nodes_deleted": summary.counters.nodes_deleted,
                    "relationships_created": summary.counters.relationships_created,
                    "relationships_deleted": summary.counters.relationships_deleted,
                    "properties_set": summary.counters.properties_set,
                    "labels_added": summary.counters.labels_added,
                    "indexes_added": summary.counters.indexes_added,
                    "constraints_added": summary.counters.constraints_added,
                },
                "query": str(summary.query),
                "parameter_keys": sorted((summary.parameters or {}).keys()),
                "execution_time_ms": summary.result_available_after,
                "total_time_ms": summary.result_consumed_after,
            }
        except Exception as e:
            logger.warning(f"提取摘要失败: {e}")
            return {}


# ==================== Neo4j核心连接器 ====================

class Neo4jConnector:
    """
    Neo4j图数据库连接器
    
    核心功能：
    - 数据库连接管理
    - Cypher语句执行
    - 批量数据导入
    - 图谱查询接口
    - 统计与监控
    """
    
    # 实体标签与索引配置
    ENTITY_INDEXES = {
        "Keyword": ["name", "keyword_id"],
        "Company": ["name", "com_id"],
        "Job": ["name", "job_id", "title", "publish_year", "integration_key"],
        "WorkPlace": ["name", "place_id"],
        "Education": ["name", "edu_id"],
        "Experience": ["name", "exp_id"],
        "Skill": ["name", "skill_id", "skill_type", "integration_key"],
        "Domain": ["name", "integration_key"],
        "Tool": ["name", "integration_key"],
        "Framework": ["name", "integration_key"],
        "Responsibility": ["name", "integration_key"],
        "Scenario": ["name", "integration_key"],
        "DataSource": ["name", "integration_key"],
        "Evidence": ["integration_key"],
        "JobPosting": ["integration_key"],
    }
    INTEGRATION_LABELS = {
        "Job", "Skill", "Domain", "Tool", "Framework", "Responsibility",
        "Scenario", "DataSource", "Evidence", "JobPosting",
    }
    LEGACY_NAME_LABELS = {
        "Keyword", "Company", "Job", "WorkPlace", "Education", "Experience", "Skill",
    }
    
    def __init__(self, config: Optional[Neo4jConfig] = None, **kwargs):
        """
        初始化Neo4j连接器
        
        Args:
            config: Neo4j配置对象
            **kwargs: 配置参数（uri, username, password, database等）
        """
        if config is None:
            config = Neo4jConfig(**kwargs)
        elif kwargs:
            # 合并配置
            for key, value in kwargs.items():
                if hasattr(config, key):
                    setattr(config, key, value)
        
        self.config = config
        self.connection_manager = ConnectionManager(config)
        self.query_builder = QueryBuilder()
        self.result_parser = ResultParser()
        
        # 执行统计
        self._execution_count: int = 0
        self._total_execution_time: float = 0.0
        self._error_count: int = 0
    
    # ==================== 连接管理 ====================
    
    def connect(self) -> bool:
        """建立数据库连接"""
        return self.connection_manager.connect()
    
    def disconnect(self):
        """断开数据库连接"""
        self.connection_manager.disconnect()
    
    def is_connected(self) -> bool:
        """检查连接状态"""
        return self.connection_manager.is_connected
    
    def health_check(self) -> bool:
        """健康检查"""
        return self.connection_manager.health_check()
    
    # ==================== 核心执行接口 ====================
    
    def execute(self, cypher: str, params: Optional[Dict[str, Any]] = None,
                query_type: Optional[QueryType] = None) -> ExecutionResult:
        """
        执行Cypher语句
        
        Args:
            cypher: Cypher查询语句
            params: 参数字典（参数化查询，防止注入）
            query_type: 查询类型（自动推断或手动指定）
            
        Returns:
            ExecutionResult: 执行结果
        """
        start_time = time.time()
        params = params or {}
        
        # 自动推断查询类型
        if query_type is None:
            query_type = self._infer_query_type(cypher)
        
        # 重试逻辑
        retry_attempts = max(1, int(self.config.max_retry_attempts))
        for attempt in range(retry_attempts):
            try:
                with self.connection_manager.get_session() as session:
                    result = session.run(cypher, params)
                    
                    # 解析结果
                    records = self.result_parser.parse_records(list(result))
                    summary = self.result_parser.extract_summary(result)
                    
                    execution_time = time.time() - start_time
                    self._execution_count += 1
                    self._total_execution_time += execution_time
                    
                    # Batch builders return an explicit processed count. This
                    # is more useful (and less misleading) than adding
                    # properties_set to nodes_created.
                    affected_count = 0
                    if query_type == QueryType.WRITE and records:
                        for key in ("processed", "created", "updated", "deleted"):
                            value = records[0].get(key)
                            if isinstance(value, (int, float)):
                                affected_count = int(value)
                                break
                    if affected_count == 0 and summary and "counters" in summary:
                        counters = summary["counters"]
                        affected_count = (
                            counters.get("nodes_created", 0) +
                            counters.get("nodes_deleted", 0) +
                            counters.get("relationships_created", 0) +
                            counters.get("relationships_deleted", 0) +
                            counters.get("properties_set", 0)
                        )
                    
                    return ExecutionResult(
                        success=True,
                        query_type=query_type,
                        summary=summary,
                        records=records,
                        execution_time=execution_time,
                        affected_count=affected_count,
                    )
                    
            except (ServiceUnavailable, SessionExpired, TransientError) as e:
                logger.warning(f"暂时性错误 (尝试 {attempt + 1}/{retry_attempts}): {e}")
                if attempt < retry_attempts - 1:
                    delay = self.config.retry_delay * (self.config.retry_backoff ** attempt)
                    time.sleep(delay)
                    self.connection_manager.reconnect()
                else:
                    self._error_count += 1
                    return ExecutionResult(
                        success=False,
                        query_type=query_type,
                        error=str(e),
                        execution_time=time.time() - start_time,
                    )
                    
            except AuthError as e:
                self._error_count += 1
                logger.error(f"认证错误: {e}")
                return ExecutionResult(
                    success=False,
                    query_type=query_type,
                    error=f"认证失败: {e}",
                    execution_time=time.time() - start_time,
                )
                
            except ConstraintError as e:
                self._error_count += 1
                logger.error(f"约束违反: {e}")
                return ExecutionResult(
                    success=False,
                    query_type=query_type,
                    error=f"约束违反: {e}",
                    execution_time=time.time() - start_time,
                )
                
            except Neo4jError as e:
                self._error_count += 1
                logger.error(f"Neo4j错误: {e}")
                return ExecutionResult(
                    success=False,
                    query_type=query_type,
                    error=f"Neo4j错误: {e}",
                    execution_time=time.time() - start_time,
                )
                
            except Exception as e:
                self._error_count += 1
                logger.error(f"执行异常: {e}")
                return ExecutionResult(
                    success=False,
                    query_type=query_type,
                    error=str(e),
                    execution_time=time.time() - start_time,
                )
        
        return ExecutionResult(
            success=False,
            query_type=query_type,
            error="达到最大重试次数",
            execution_time=time.time() - start_time,
        )
    
    def execute_write(self, cypher: str, params: Optional[Dict[str, Any]] = None) -> ExecutionResult:
        """执行写入操作"""
        return self.execute(cypher, params, QueryType.WRITE)
    
    def execute_read(self, cypher: str, params: Optional[Dict[str, Any]] = None) -> ExecutionResult:
        """执行读取操作"""
        return self.execute(cypher, params, QueryType.READ)
    
    def execute_many(self, statements: List[Tuple[str, Optional[Dict[str, Any]]]]) -> List[ExecutionResult]:
        """
        批量执行多条Cypher语句
        
        Args:
            statements: (Cypher语句, 参数)元组列表
            
        Returns:
            List[ExecutionResult]: 执行结果列表
        """
        results = []
        for cypher, params in statements:
            result = self.execute(cypher, params)
            results.append(result)
            
            if not result.success:
                logger.error(f"批量执行失败于: {cypher[:100]}...")
                break
        
        return results
    
    # ==================== 批量导入接口 ====================
    
    def batch_import_nodes(self, label: str, nodes: List[Dict[str, Any]],
                          unique_key: str = "name") -> ExecutionResult:
        """
        批量导入节点
        
        Args:
            label: 节点标签
            nodes: 节点属性列表
            unique_key: 唯一标识属性
            
        Returns:
            ExecutionResult: 执行结果
        """
        if self.config.batch_size <= 0:
            raise ValueError("batch_size must be a positive integer")
        total_imported = 0
        total_time = 0
        errors = []
        
        # 分批处理
        for i in range(0, len(nodes), self.config.batch_size):
            batch = nodes[i:i + self.config.batch_size]
            
            cypher, params = self.query_builder.build_batch_create_nodes(
                label, batch, unique_key
            )
            
            result = self.execute_write(cypher, params)
            
            if result.success:
                total_imported += result.affected_count
                total_time += result.execution_time
            else:
                errors.append(f"批次 {i // self.config.batch_size + 1}: {result.error}")
        
        return ExecutionResult(
            success=len(errors) == 0,
            query_type=QueryType.WRITE,
            summary={"batches": (len(nodes) + self.config.batch_size - 1) // self.config.batch_size},
            affected_count=total_imported,
            execution_time=total_time,
            error="; ".join(errors) if errors else None,
        )
    
    def batch_import_relations(self, head_label: str, tail_label: str,
                               relation_type: str, relations: List[Dict[str, Any]],
                               head_key: str = "head_name",
                               tail_key: str = "tail_name") -> ExecutionResult:
        """
        批量导入关系
        
        Args:
            head_label: 头实体标签
            tail_label: 尾实体标签
            relation_type: 关系类型
            relations: 关系数据列表
            head_key: 头实体匹配键
            tail_key: 尾实体匹配键
            
        Returns:
            ExecutionResult: 执行结果
        """
        if self.config.batch_size <= 0:
            raise ValueError("batch_size must be a positive integer")
        total_imported = 0
        total_time = 0
        errors = []
        
        for i in range(0, len(relations), self.config.batch_size):
            batch = relations[i:i + self.config.batch_size]
            
            cypher, params = self.query_builder.build_batch_create_relations(
                head_label, tail_label, relation_type, batch, head_key, tail_key
            )
            
            result = self.execute_write(cypher, params)
            
            if result.success:
                total_imported += result.affected_count
                total_time += result.execution_time
            else:
                errors.append(f"批次 {i // self.config.batch_size + 1}: {result.error}")
        
        return ExecutionResult(
            success=len(errors) == 0,
            query_type=QueryType.WRITE,
            affected_count=total_imported,
            execution_time=total_time,
            error="; ".join(errors) if errors else None,
        )
    
    def batch_execute_cypher(self, cypher_statements: List[str],
                            batch_size: Optional[int] = None) -> ExecutionResult:
        """
        批量执行Cypher语句（事务模式）
        
        Args:
            cypher_statements: Cypher语句列表
            batch_size: 批次大小
            
        Returns:
            ExecutionResult: 执行结果
        """
        batch_size = batch_size or self.config.batch_size
        if batch_size <= 0:
            raise ValueError("batch_size must be a positive integer")
        total_executed = 0
        total_time = 0.0
        errors = []
        
        for i in range(0, len(cypher_statements), batch_size):
            batch = cypher_statements[i:i + batch_size]
            
            try:
                batch_started = time.time()
                with self.connection_manager.get_session() as session:
                    with session.begin_transaction() as tx:
                        for stmt in batch:
                            tx.run(stmt.rstrip().rstrip(";")).consume()
                        tx.commit()
                    
                    total_executed += len(batch)
                    total_time += time.time() - batch_started
                    
            except Exception as e:
                errors.append(f"批次 {i // batch_size + 1}: {e}")
        
        return ExecutionResult(
            success=len(errors) == 0,
            query_type=QueryType.WRITE,
            affected_count=total_executed,
            execution_time=total_time,
            error="; ".join(errors) if errors else None,
        )
    
    # ==================== 图谱管理接口 ====================
    
    def create_indexes(self) -> ExecutionResult:
        """创建所有实体索引"""
        statements = []
        for label, properties in self.ENTITY_INDEXES.items():
            for prop in properties:
                # `name` is covered by the uniqueness constraint. Creating a
                # standalone range index first prevents Neo4j 5.26 from
                # creating that constraint.
                if prop == "name":
                    continue
                statements.append(
                    self.query_builder.build_create_index(label, prop)
                )
        
        results = []
        for stmt in statements:
            result = self.execute(stmt, query_type=QueryType.SCHEMA)
            results.append(result)
        
        return ExecutionResult(
            success=all(r.success for r in results),
            query_type=QueryType.SCHEMA,
            affected_count=sum(r.affected_count for r in results),
            error="; ".join(r.error for r in results if r.error) or None,
        )
    
    def create_constraints(self) -> ExecutionResult:
        """创建唯一约束"""
        results = [
            self.ensure_unique_constraint(label, "name")
            for label, properties in self.ENTITY_INDEXES.items()
            if "name" in properties and label in self.LEGACY_NAME_LABELS
        ]
        results.extend(
            self.ensure_unique_constraint(label, "integration_key")
            for label in self.INTEGRATION_LABELS
        )
        
        return ExecutionResult(
            success=all(r.success for r in results),
            query_type=QueryType.SCHEMA,
            affected_count=sum(r.affected_count for r in results),
            error="; ".join(r.error for r in results if r.error) or None,
        )

    def ensure_unique_constraint(self, label: str,
                                 property_name: str = "name") -> ExecutionResult:
        """Create a uniqueness constraint, migrating a legacy range index.

        Neo4j 5.26 will not create a uniqueness constraint when an unmanaged
        range index already covers the same label/property. Older versions of
        this project created exactly those indexes, so migrate them in place.
        """
        statement = self.query_builder.build_create_constraint(label, property_name)
        lookup = self.execute_read(
            "SHOW INDEXES YIELD name, type, labelsOrTypes, properties, owningConstraint\n"
            "WHERE type = 'RANGE' "
            "AND $label IN labelsOrTypes AND properties = [$property]\n"
            "RETURN name, owningConstraint",
            {"label": label, "property": property_name},
        )
        if not lookup.success:
            # Retain compatibility with servers that do not expose the modern
            # SHOW INDEXES columns; the idempotent constraint statement still
            # provides an accurate result.
            return self.execute(statement, query_type=QueryType.SCHEMA)

        dropped = []
        for record in lookup.records or []:
            if record.get("owningConstraint"):
                continue
            index_name = record.get("name")
            if not index_name:
                continue
            drop_result = self.execute(
                f"DROP INDEX {_cypher_identifier(index_name, 'index')} IF EXISTS",
                query_type=QueryType.SCHEMA,
            )
            if not drop_result.success:
                return drop_result
            dropped.append(index_name)

        if not dropped and any(
            record.get("owningConstraint") for record in (lookup.records or [])
        ):
            return ExecutionResult(success=True, query_type=QueryType.SCHEMA)

        if dropped:
            logger.info(
                "Migrating legacy index(es) %s to uniqueness constraint for %s.%s",
                ", ".join(dropped), label, property_name,
            )
        retry = self.execute(statement, query_type=QueryType.SCHEMA)
        if not retry.success:
            # Preserve indexed lookup performance if existing duplicate data
            # prevents the stronger constraint from being installed.
            self.execute(
                self.query_builder.build_create_index(label, property_name),
                query_type=QueryType.SCHEMA,
            )
        return retry
    
    def clear_database(self, confirm: bool = False, batch_size: int = 5000) -> ExecutionResult:
        """
        清空数据库
        
        Args:
            confirm: 必须确认为True才执行
            
        Returns:
            ExecutionResult: 执行结果
        """
        if not confirm:
            return ExecutionResult(
                success=False,
                query_type=QueryType.ADMIN,
                error="请设置confirm=True确认清空数据库",
            )
        
        logger.warning("正在清空数据库...")
        batch_size = max(100, int(batch_size))
        deleted_relationships = 0
        deleted_nodes = 0

        def delete_in_batches(cypher: str, item_name: str) -> Tuple[bool, Optional[str], int]:
            deleted_total = 0
            while True:
                result = self.execute_write(cypher, {"batch_size": batch_size})
                if not result.success:
                    return False, result.error, deleted_total
                deleted = 0
                if result.records:
                    value = result.records[0].get("deleted", 0)
                    if isinstance(value, (int, float)):
                        deleted = int(value)
                if deleted <= 0:
                    return True, None, deleted_total
                deleted_total += deleted
                if deleted_total % (batch_size * 20) == 0:
                    logger.info("已删除 %s 个%s...", deleted_total, item_name)

        ok, error, deleted_relationships = delete_in_batches(
            self.query_builder.build_clear_relationship_batch(), "关系"
        )
        if not ok:
            return ExecutionResult(
                success=False,
                query_type=QueryType.ADMIN,
                error=f"分批删除关系失败: {error}",
                affected_count=deleted_relationships,
            )

        ok, error, deleted_nodes = delete_in_batches(
            self.query_builder.build_clear_node_batch(), "节点"
        )
        if not ok:
            return ExecutionResult(
                success=False,
                query_type=QueryType.ADMIN,
                error=f"分批删除节点失败: {error}",
                affected_count=deleted_relationships + deleted_nodes,
            )

        logger.info(
            "数据库已分批清空: 节点=%s, 关系=%s",
            deleted_nodes,
            deleted_relationships,
        )
        return ExecutionResult(
            success=True,
            query_type=QueryType.ADMIN,
            records=[{
                "deleted_nodes": deleted_nodes,
                "deleted_relationships": deleted_relationships,
            }],
            affected_count=deleted_nodes + deleted_relationships,
        )
    
    def get_graph_stats(self) -> GraphStats:
        """
        获取图谱统计信息
        
        Returns:
            GraphStats: 统计信息
        """
        stats = GraphStats()
        
        # 总节点数
        result = self.execute_read(self.query_builder.build_count_nodes())
        if result.success and result.records:
            stats.total_nodes = result.records[0].get("count", 0)
        
        # 总关系数
        result = self.execute_read(self.query_builder.build_count_relations())
        if result.success and result.records:
            stats.total_relations = result.records[0].get("count", 0)
        
        # 各标签节点数
        for label in self.ENTITY_INDEXES:
            result = self.execute_read(self.query_builder.build_count_nodes(label))
            if result.success and result.records:
                stats.node_labels[label] = result.records[0].get("count", 0)
        
        # 各关系类型数
        relation_types = [
            "RELEVANT_KEYWORD", "RELEASE_JOB", "WORK_AT",
            "NEED_EDUCATION", "NEED_EXPERIENCE", "REQUIRES"
        ]
        for rel_type in relation_types:
            result = self.execute_read(self.query_builder.build_count_relations(rel_type))
            if result.success and result.records:
                stats.relation_types[rel_type] = result.records[0].get("count", 0)
        
        stats.last_updated = datetime.now().isoformat()
        
        return stats
    
    # ==================== 查询接口 ====================
    
    def query_jobs_by_keyword(self, keyword: str, limit: int = 100) -> List[Dict[str, Any]]:
        """查询某AI关键词相关的岗位"""
        cypher = (
            "MATCH (j:Job)-[:RELEVANT_KEYWORD]->(k:Keyword {name: $keyword})\n"
            "RETURN coalesce(j.title, j.name) AS job_name, j.job_id AS job_id, "
            "j.publish_year AS year\n"
            "ORDER BY year DESC\n"
            "LIMIT $limit"
        )
        result = self.execute_read(cypher, {
            "keyword": keyword,
            "limit": max(1, min(int(limit), 1000)),
        })
        return result.records if result.success else []
    
    def query_skills_by_job(self, job_name: str) -> List[Dict[str, Any]]:
        """查询某岗位要求的技能"""
        cypher = (
            "MATCH (j:Job)-[:REQUIRES]->(s:Skill)\n"
            "WHERE j.name = $job_name OR j.title = $job_name\n"
            "RETURN s.name AS skill_name, s.skill_type AS skill_type, "
            "count(DISTINCT j) AS posting_count\n"
            "ORDER BY posting_count DESC, skill_name"
        )
        result = self.execute_read(cypher, {"job_name": job_name})
        return result.records if result.success else []
    
    def query_jobs_by_skill(self, skill_name: str, year: Optional[int] = None) -> List[Dict[str, Any]]:
        """查询要求某技能的岗位"""
        if year:
            cypher = (
                "MATCH (j:Job)-[:REQUIRES]->(s:Skill {name: $skill_name})\n"
                "WHERE j.publish_year = $year\n"
                "RETURN coalesce(j.title, j.name) AS job_name, j.job_id AS job_id, "
                "j.publish_year AS year, j.min_salary AS min_salary\n"
                "ORDER BY min_salary DESC"
            )
            params = {"skill_name": skill_name, "year": year}
        else:
            cypher = (
                "MATCH (j:Job)-[:REQUIRES]->(s:Skill {name: $skill_name})\n"
                "RETURN coalesce(j.title, j.name) AS job_name, j.job_id AS job_id, "
                "j.publish_year AS year\n"
                "ORDER BY year DESC"
            )
            params = {"skill_name": skill_name}
        
        result = self.execute_read(cypher, params)
        return result.records if result.success else []
    
    def query_skill_trend(self, skill_name: str) -> List[Dict[str, Any]]:
        """
        查询技能需求趋势（按年份统计）
        
        Args:
            skill_name: 技能名称
            
        Returns:
            List[Dict]: 各年份需求数量
        """
        cypher = (
            "MATCH (j:Job)-[:REQUIRES]->(s:Skill {name: $skill_name})\n"
            "RETURN j.publish_year AS year, count(j) AS demand_count\n"
            "ORDER BY year"
        )
        result = self.execute_read(cypher, {"skill_name": skill_name})
        return result.records if result.success else []
    
    def query_skill_cooccurrence(self, skill_name: str, limit: int = 20) -> List[Dict[str, Any]]:
        """
        查询技能共现关系
        
        Args:
            skill_name: 目标技能
            limit: 返回数量
            
        Returns:
            List[Dict]: 共现技能及频次
        """
        cypher = (
            "MATCH (s1:Skill {name: $skill_name})<-[:REQUIRES]-(j:Job)-[:REQUIRES]->(s2:Skill)\n"
            "WHERE s1 <> s2\n"
            "RETURN s2.name AS co_skill, count(j) AS co_count\n"
            "ORDER BY co_count DESC\n"
            "LIMIT $limit"
        )
        result = self.execute_read(cypher, {"skill_name": skill_name, "limit": limit})
        return result.records if result.success else []
    
    def query_salary_by_skills(self, skills: List[str]) -> List[Dict[str, Any]]:
        """
        查询指定技能组合的薪资范围
        
        Args:
            skills: 技能列表
            
        Returns:
            List[Dict]: 薪资统计
        """
        cypher = (
            "MATCH (j:Job)-[:REQUIRES]->(s:Skill)\n"
            "WHERE s.name IN $skills\n"
            "WITH j, collect(DISTINCT s.name) AS matched_skills\n"
            "WHERE size(matched_skills) = $skill_count\n"
            "RETURN "
            "  avg(j.min_salary) AS avg_min_salary,\n"
            "  avg(j.max_salary) AS avg_max_salary,\n"
            "  min(j.min_salary) AS min_salary,\n"
            "  max(j.max_salary) AS max_salary,\n"
            "  count(j) AS job_count"
        )
        params = {"skills": skills, "skill_count": len(skills)}
        result = self.execute_read(cypher, params)
        return result.records if result.success else []
    
    def query_company_skill_profile(self, company_name: str) -> List[Dict[str, Any]]:
        """
        查询企业的技能需求画像
        
        Args:
            company_name: 企业名称
            
        Returns:
            List[Dict]: 技能需求列表
        """
        cypher = (
            "MATCH (c:Company {name: $company_name})-[:RELEASE_JOB]->(j:Job)-[:REQUIRES]->(s:Skill)\n"
            "RETURN s.name AS skill_name, s.skill_type AS skill_type, count(j) AS demand_count\n"
            "ORDER BY demand_count DESC"
        )
        result = self.execute_read(cypher, {"company_name": company_name})
        return result.records if result.success else []
    
    def query_skill_geographic_distribution(self, skill_name: str) -> List[Dict[str, Any]]:
        """
        查询技能的地域分布
        
        Args:
            skill_name: 技能名称
            
        Returns:
            List[Dict]: 地域分布
        """
        cypher = (
            "MATCH (j:Job)-[:REQUIRES]->(s:Skill {name: $skill_name})\n"
            "MATCH (j)-[:WORK_AT]->(w:WorkPlace)\n"
            "RETURN w.name AS location, count(j) AS job_count\n"
            "ORDER BY job_count DESC\n"
            "LIMIT 20"
        )
        result = self.execute_read(cypher, {"skill_name": skill_name})
        return result.records if result.success else []
    
    # ==================== 辅助方法 ====================
    
    def _infer_query_type(self, cypher: str) -> QueryType:
        """推断查询类型"""
        cypher_upper = re.sub(r"^\s*(?://[^\n]*\n\s*)*", "", cypher).upper()

        if re.search(r"\b(?:INDEX|CONSTRAINT)\b", cypher_upper):
            return QueryType.SCHEMA
        if re.match(r"^(?:SHOW|DROP|ALTER|CREATE\s+DATABASE|STOP\s+DATABASE|START\s+DATABASE)\b", cypher_upper):
            return QueryType.ADMIN
        if re.search(r"\b(?:CREATE|MERGE|DELETE|DETACH\s+DELETE|SET|REMOVE)\b", cypher_upper):
            return QueryType.WRITE
        if re.search(r"\b(?:MATCH|RETURN|CALL|UNWIND|WITH)\b", cypher_upper):
            return QueryType.READ
        
        return QueryType.READ
    
    def get_connection_status(self) -> Dict[str, Any]:
        """获取连接状态"""
        return {
            "status": self.connection_manager.status.value,
            "is_connected": self.connection_manager.is_connected,
            "config": self.config.to_dict(),
            "execution_count": self._execution_count,
            "total_execution_time": round(self._total_execution_time, 2),
            "error_count": self._error_count,
        }
    
    def print_stats(self):
        """打印连接器统计信息"""
        print("\n" + "=" * 50)
        print("📊 Neo4j连接器统计")
        print("=" * 50)
        print(f"连接状态: {self.connection_manager.status.value}")
        print(f"执行次数: {self._execution_count}")
        print(f"总执行时间: {round(self._total_execution_time, 2)}秒")
        print(f"错误次数: {self._error_count}")
        print(f"URI: {self.config.uri}")
        print(f"数据库: {self.config.database}")
        print("-" * 50)
    
    def __enter__(self):
        self.connect()
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        self.disconnect()


# ==================== 知识图谱导入管道 ====================

class GraphImporter:
    """
    知识图谱导入管道
    
    整合节点创建、关系建立、索引创建的全流程
    """
    
    def __init__(self, connector: Neo4jConnector):
        """
        初始化导入器
        
        Args:
            connector: Neo4j连接器实例
        """
        self.connector = connector
    
    def import_from_extraction_result(self, 
                                       neo4j_data: Dict[str, List[Dict[str, Any]]]) -> Dict[str, Any]:
        """
        从抽取结果导入数据
        
        Args:
            neo4j_data: relation_extraction.py输出的Neo4j格式数据
                {
                    "nodes": [...],
                    "relations": [...]
                }
                
        Returns:
            Dict: 导入统计
        """
        stats = {
            "nodes_imported": 0,
            "relations_imported": 0,
            "errors": [],
            "total_time": 0,
        }
        
        start_time = time.time()
        id_lookup: Dict[str, Tuple[str, str]] = {}
        
        # 1. 创建索引
        logger.info("创建约束和索引...")
        constraint_result = self.connector.create_constraints()
        if not constraint_result.success:
            stats["errors"].append(
                f"constraint creation failed: {constraint_result.error}"
            )
            stats["total_time"] = round(time.time() - start_time, 2)
            return stats
        index_result = self.connector.create_indexes()
        if not index_result.success:
            stats["errors"].append(
                f"index creation failed: {index_result.error}"
            )
        
        # 2. 导入节点（按类型分组）
        if "nodes" in neo4j_data:
            nodes_by_type = defaultdict(list)
            for node in neo4j_data["nodes"]:
                if not isinstance(node, Mapping):
                    stats["errors"].append(f"invalid node: {str(node)[:100]}")
                    continue
                label = str(node.get("label", node.get("entity_type", "Entity")))
                name = node.get("name")
                if not name:
                    stats["errors"].append(f"node missing name: {str(node)[:100]}")
                    continue
                node_id = node.get("id", node.get("entity_id"))
                if node_id is not None:
                    id_lookup[str(node_id)] = (label, str(name))
                properties = node.get("properties")
                normalized = dict(properties) if isinstance(properties, Mapping) else {}
                normalized.update({
                    key: value for key, value in node.items()
                    if key not in {"label", "entity_type", "id", "entity_id", "properties"}
                })
                if label == "Job":
                    normalized.setdefault(
                        "title", normalized.get("job_name", str(name))
                    )
                if node_id is not None:
                    normalized["entity_id"] = str(node_id)
                nodes_by_type[label].append(normalized)
            
            for label, nodes in nodes_by_type.items():
                logger.info(f"导入 {label} 节点: {len(nodes)} 个")
                result = self.connector.batch_import_nodes(label, nodes)
                
                if result.success:
                    stats["nodes_imported"] += result.affected_count
                else:
                    stats["errors"].append(f"{label}节点导入失败: {result.error}")
        
        # 3. 导入关系（按类型分组）
        if "relations" in neo4j_data:
            relations_by_type = defaultdict(list)
            for rel in neo4j_data["relations"]:
                if not isinstance(rel, Mapping):
                    stats["errors"].append(f"invalid relationship: {str(rel)[:100]}")
                    continue
                rel_type = str(rel.get("relation_type", rel.get("type", "RELATED")))
                head_info = id_lookup.get(str(rel.get("head_id")))
                tail_info = id_lookup.get(str(rel.get("tail_id")))

                head = rel.get("head")
                tail = rel.get("tail")
                head_name = rel.get("head_name")
                tail_name = rel.get("tail_name")
                head_label = rel.get("head_label")
                tail_label = rel.get("tail_label")
                if isinstance(head, Mapping):
                    head_name = head.get("name", head_name)
                    head_label = head.get("label", head_label)
                if isinstance(tail, Mapping):
                    tail_name = tail.get("name", tail_name)
                    tail_label = tail.get("label", tail_label)
                if head_info:
                    head_label, head_name = head_info
                if tail_info:
                    tail_label, tail_name = tail_info
                if not head_name or not tail_name:
                    stats["errors"].append(
                        f"relationship endpoints not found: {str(rel)[:140]}"
                    )
                    continue
                if not head_label or not tail_label:
                    inferred = self._labels_for_relation(rel_type)
                    head_label = head_label or inferred[0]
                    tail_label = tail_label or inferred[1]
                key = (rel_type, str(head_label), str(tail_label))
                relations_by_type[key].append({
                    "head_name": str(head_name),
                    "tail_name": str(tail_name),
                    "properties": rel.get("properties") or {},
                })
            
            for (rel_type, head_label, tail_label), relations in relations_by_type.items():
                
                logger.info(f"导入 {rel_type} 关系: {len(relations)} 条")
                
                # 使用ID匹配或名称匹配
                result = self.connector.batch_import_relations(
                    head_label=head_label,
                    tail_label=tail_label,
                    relation_type=rel_type,
                    relations=relations,
                    head_key="head_name",
                    tail_key="tail_name",
                )
                
                if result.success:
                    stats["relations_imported"] += result.affected_count
                else:
                    stats["errors"].append(f"{rel_type}关系导入失败: {result.error}")
        
        stats["total_time"] = round(time.time() - start_time, 2)
        
        logger.info(f"导入完成: {stats['nodes_imported']}节点, "
                   f"{stats['relations_imported']}关系")
        
        return stats
    
    def import_from_cypher_file(self, cypher_file_path: str) -> Dict[str, Any]:
        """
        从Cypher文件导入数据
        
        Args:
            cypher_file_path: Cypher脚本文件路径
            
        Returns:
            Dict: 导入统计
        """
        with open(cypher_file_path, 'r', encoding='utf-8') as f:
            cypher_content = f.read()
        
        # 分割语句
        statements = []
        current_stmt = []
        
        for line in cypher_content.split('\n'):
            line = line.strip()
            if not line or line.startswith('//'):
                continue
            
            current_stmt.append(line)
            
            if line.endswith(';'):
                statements.append(' '.join(current_stmt))
                current_stmt = []
        
        if current_stmt:
            statements.append(' '.join(current_stmt))
        
        logger.info(f"从文件加载 {len(statements)} 条Cypher语句")
        
        result = self.connector.batch_execute_cypher(statements)
        
        return {
            "statements_executed": result.affected_count,
            "success": result.success,
            "error": result.error,
        }
    
    @staticmethod
    def _labels_for_relation(relation_type: str) -> Tuple[str, str]:
        """Infer endpoint labels for the project's supported relationships."""
        labels = {
            "RELEVANT_KEYWORD": ("Job", "Keyword"),
            "RELEASE_JOB": ("Company", "Job"),
            "WORK_AT": ("Job", "WorkPlace"),
            "NEED_EDUCATION": ("Job", "Education"),
            "NEED_EXPERIENCE": ("Job", "Experience"),
            "REQUIRES": ("Job", "Skill"),
        }
        return labels.get(relation_type, ("Entity", "Entity"))
    
    def verify_import(self) -> Dict[str, Any]:
        """验证导入完整性"""
        stats = self.connector.get_graph_stats()
        
        return {
            "total_nodes": stats.total_nodes,
            "total_relations": stats.total_relations,
            "node_labels": stats.node_labels,
            "relation_types": stats.relation_types,
            "is_consistent": stats.total_nodes > 0 and stats.total_relations > 0,
        }


# ==================== 使用示例 ====================

if __name__ == "__main__":
    # ===== 示例1：基本连接与查询 =====
    print("=" * 60)
    print("示例1：Neo4j连接与基本操作")
    print("=" * 60)
    
    # 配置连接
    config = Neo4jConfig(
        uri="bolt://localhost:7687",
        username="neo4j",
        password=os.getenv("NEO4J_PASSWORD", ""),
        database="neo4j",
        encrypted=False,
    )
    
    # 使用上下文管理器
    with Neo4jConnector(config) as connector:
        if connector.is_connected():
            print("✅ 连接成功")
            
            # 创建索引
            connector.create_indexes()
            
            # 获取统计
            stats = connector.get_graph_stats()
            print(f"\n图谱统计:")
            print(f"  总节点: {stats.total_nodes}")
            print(f"  总关系: {stats.total_relations}")
        else:
            print("❌ 连接失败")
    
    # ===== 示例2：批量导入 =====
    print("\n" + "=" * 60)
    print("示例2：批量数据导入")
    print("=" * 60)
    
    sample_nodes = [
        {"name": "Python", "skill_type": "编程语言"},
        {"name": "Java", "skill_type": "编程语言"},
        {"name": "PyTorch", "skill_type": "AI框架"},
        {"name": "MySQL", "skill_type": "数据库"},
    ]
    
    sample_relations = [
        {"head_name": "Python开发工程师", "tail_name": "Python"},
        {"head_name": "Python开发工程师", "tail_name": "PyTorch"},
        {"head_name": "Java开发工程师", "tail_name": "Java"},
        {"head_name": "Java开发工程师", "tail_name": "MySQL"},
    ]
    
    with Neo4jConnector(config) as connector:
        if connector.is_connected():
            # 导入节点
            result = connector.batch_import_nodes("Skill", sample_nodes)
            print(f"节点导入: {result.affected_count} 个")
            
            # 导入关系
            result = connector.batch_import_relations(
                "Job", "Skill", "REQUIRES", sample_relations
            )
            print(f"关系导入: {result.affected_count} 条")
    
    # ===== 示例3：查询分析 =====
    print("\n" + "=" * 60)
    print("示例3：知识图谱查询")
    print("=" * 60)
    
    with Neo4jConnector(config) as connector:
        if connector.is_connected():
            # 查询技能趋势
            trends = connector.query_skill_trend("Python")
            print(f"\nPython技能需求趋势:")
            for item in trends:
                print(f"  {item.get('year')}: {item.get('demand_count')} 个岗位")
            
            # 查询技能共现
            co_skills = connector.query_skill_cooccurrence("Python", limit=5)
            print(f"\nPython共现技能Top5:")
            for item in co_skills:
                print(f"  {item.get('co_skill')}: 共现{item.get('co_count')}次")
            
            # 查询岗位技能
            job_skills = connector.query_skills_by_job("Java开发工程师")
            print(f"\nJava开发工程师技能要求:")
            for item in job_skills:
                print(f"  {item.get('skill_name')} ({item.get('skill_type')})")
