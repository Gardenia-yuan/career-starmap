"""
知识图谱查询服务模块 - query_service.py
封装完整查询流程，提供高层业务接口

功能：
1. 封装Cypher模板调用和数据库执行
2. 解析Neo4j原始结果为业务格式
3. 提供20+高层业务查询接口
4. 统一异常处理和日志记录
5. 结果缓存优化
6. 数据格式转换

上层调用：analysis.py
下层依赖：cypher_templates.py, neo4j_connector.py

Author: 知识图谱团队
Version: 1.0.0
"""

import logging
import json
from typing import Dict, List, Tuple, Any, Optional, Union, Callable
from dataclasses import dataclass, field, asdict
from datetime import datetime, timedelta
from collections import defaultdict
from functools import wraps
from threading import RLock
import time

# 导入下层模块
try:
    from .cypher_templates import (
        query_skills_by_job,
        query_skills_by_job_with_level,
        query_jobs_by_skill,
        query_skill_count_by_job,
        query_skill_trend,
        query_top_skills_by_year,
        query_skill_growth_rate,
        query_emerging_skills,
        query_declining_skills,
        query_skill_type_distribution,
        query_salary_by_job,
        query_salary_by_skill,
        query_salary_by_skill_combination,
        query_salary_trend_by_skill,
        query_salary_distribution,
        query_high_salary_skills,
        query_jobs_by_city,
        query_city_job_count,
        query_skill_by_city,
        query_city_skill_profile,
        query_city_salary_comparison,
        query_jobs_by_company,
        query_company_skill_profile,
        query_company_recruitment_trend,
        query_top_companies_by_ai_jobs,
        query_company_unique_skills,
        query_jobs_by_education,
        query_salary_by_education,
        query_education_distribution,
        query_jobs_by_experience,
        query_experience_vs_skills,
        query_skill_cooccurrence,
        query_skill_community,
        query_skill_centrality,
        query_skill_transition,
        query_temporal_skill_evolution,
        query_job_requirement_changes,
        query_new_skills_by_year,
        query_disappeared_skills,
        query_jobs_by_keyword,
        query_keyword_trend,
        query_keyword_skills,
        query_graph_statistics,
        query_yearly_summary,
        query_full_text_search,
    )
    TEMPLATES_AVAILABLE = True
except ImportError:
    TEMPLATES_AVAILABLE = False
    logging.warning("cypher_templates.py 未找到，查询模板不可用")

try:
    from graph_builder.neo4j_connector import Neo4jConnector, Neo4jConfig
    CONNECTOR_AVAILABLE = True
except ImportError:
    CONNECTOR_AVAILABLE = False
    logging.warning("neo4j_connector.py 未找到，数据库连接不可用")

# 配置日志
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)


# ==================== 数据类定义 ====================

class QueryExecutionError(RuntimeError):
    """查询执行失败。

    默认的服务调用仍保持向后兼容（返回空结果）；API 可开启
    ``raise_on_error`` 将数据库错误转换为明确的 HTTP 失败，避免误报 200。
    """

    def __init__(self, query_name: str, message: str):
        self.query_name = query_name
        super().__init__(message)

@dataclass
class QueryResult:
    """查询结果封装"""
    success: bool
    data: Any = None
    count: int = 0
    query_name: str = ""
    parameters: Dict[str, Any] = field(default_factory=dict)
    execution_time_ms: float = 0.0
    error: Optional[str] = None
    cached: bool = False
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "success": self.success,
            "data": self.data,
            "count": self.count,
            "query_name": self.query_name,
            "parameters": self.parameters,
            "execution_time_ms": round(self.execution_time_ms, 2),
            "error": self.error,
            "cached": self.cached,
        }


@dataclass
class ServiceStats:
    """服务统计"""
    total_queries: int = 0
    successful_queries: int = 0
    failed_queries: int = 0
    cache_hits: int = 0
    total_execution_time_ms: float = 0.0
    query_counts: Dict[str, int] = field(default_factory=lambda: defaultdict(int))
    error_log: List[Dict[str, Any]] = field(default_factory=list)
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            "total_queries": self.total_queries,
            "successful_queries": self.successful_queries,
            "failed_queries": self.failed_queries,
            "cache_hits": self.cache_hits,
            "total_execution_time_ms": round(self.total_execution_time_ms, 2),
            "avg_execution_time_ms": round(
                self.total_execution_time_ms / max(self.total_queries, 1), 2
            ),
            "top_queries": sorted(
                self.query_counts.items(), key=lambda x: x[1], reverse=True
            )[:10],
        }


# ==================== 结果缓存 ====================

class ResultCache:
    """
    查询结果缓存
    
    功能：
    - 基于查询名+参数的LRU缓存
    - 可配置过期时间
    - 缓存统计
    """
    
    def __init__(self, max_size: int = 100, ttl_seconds: int = 300):
        """
        初始化缓存
        
        Args:
            max_size: 最大缓存条目数
            ttl_seconds: 缓存过期时间（秒）
        """
        if max_size < 1:
            raise ValueError("max_size 必须大于 0")
        if ttl_seconds < 0:
            raise ValueError("ttl_seconds 不能为负数")

        self.max_size = max_size
        self.ttl_seconds = ttl_seconds
        self._cache: Dict[str, Tuple[Any, float]] = {}
        self._access_order: List[str] = []
        self._lock = RLock()
        self.hits = 0
        self.misses = 0
    
    def _make_key(self, query_name: str, params: Dict[str, Any]) -> str:
        """生成缓存键"""
        param_str = json.dumps(params, sort_keys=True, ensure_ascii=False, default=str)
        return f"{query_name}:{param_str}"
    
    def get(self, query_name: str, params: Dict[str, Any]) -> Optional[Any]:
        """
        获取缓存结果
        
        Args:
            query_name: 查询名称
            params: 查询参数
            
        Returns:
            Optional[Any]: 缓存结果或None
        """
        key = self._make_key(query_name, params)
        with self._lock:
            if key not in self._cache:
                self.misses += 1
                return None

            data, timestamp = self._cache[key]
            
            # 检查是否过期
            if time.time() - timestamp < self.ttl_seconds:
                self.hits += 1
                # 更新访问顺序
                self._access_order.remove(key)
                self._access_order.append(key)
                return data

            # 过期，删除
            del self._cache[key]
            self._access_order.remove(key)
            self.misses += 1
            return None
    
    def set(self, query_name: str, params: Dict[str, Any], data: Any):
        """
        设置缓存
        
        Args:
            query_name: 查询名称
            params: 查询参数
            data: 结果数据
        """
        key = self._make_key(query_name, params)
        
        with self._lock:
            # Updating an existing entry must not evict an unrelated entry.
            if key in self._cache:
                self._access_order.remove(key)
            elif len(self._cache) >= self.max_size:
                oldest_key = self._access_order.pop(0)
                del self._cache[oldest_key]

            self._cache[key] = (data, time.time())
            self._access_order.append(key)
    
    def clear(self):
        """清除缓存"""
        with self._lock:
            self._cache.clear()
            self._access_order.clear()
    
    def get_stats(self) -> Dict[str, Any]:
        """获取缓存统计"""
        with self._lock:
            return {
                "size": len(self._cache),
                "max_size": self.max_size,
                "hits": self.hits,
                "misses": self.misses,
                "hit_rate": round(
                    self.hits / max(self.hits + self.misses, 1) * 100, 1
                ),
            }


# ==================== 结果解析器 ====================

class ResultParser:
    """
    查询结果解析器
    
    将Neo4j原始结果解析为业务格式
    """
    
    @staticmethod
    def extract_values(records: List[Dict[str, Any]], 
                       fields: Optional[List[str]] = None) -> List[Dict[str, Any]]:
        """
        提取指定字段的值
        
        Args:
            records: 原始记录列表
            fields: 要提取的字段列表
            
        Returns:
            List[Dict]: 提取后的记录列表
        """
        if not records:
            return []
        
        if fields is None:
            return records
        
        return [
            {field: record.get(field) for field in fields if field in record}
            for record in records
        ]
    
    @staticmethod
    def extract_single_column(records: List[Dict[str, Any]], 
                               column: str) -> List[Any]:
        """
        提取单列值列表
        
        Args:
            records: 原始记录列表
            column: 列名
            
        Returns:
            List: 值列表
        """
        if not records:
            return []
        
        return [record.get(column) for record in records if column in record]
    
    @staticmethod
    def extract_unique_values(records: List[Dict[str, Any]], 
                               column: str) -> List[Any]:
        """
        提取单列去重值列表
        
        Args:
            records: 原始记录列表
            column: 列名
            
        Returns:
            List: 去重后的值列表
        """
        values = ResultParser.extract_single_column(records, column)
        seen = set()
        unique = []
        for v in values:
            if v is not None and v not in seen:
                seen.add(v)
                unique.append(v)
        return unique
    
    @staticmethod
    def to_key_value(records: List[Dict[str, Any]], 
                     key_field: str, 
                     value_field: str) -> Dict[str, Any]:
        """
        转换为键值对字典
        
        Args:
            records: 原始记录列表
            key_field: 键字段
            value_field: 值字段
            
        Returns:
            Dict: 键值对字典
        """
        result = {}
        for record in records:
            key = record.get(key_field)
            value = record.get(value_field)
            if key is not None:
                result[str(key)] = value
        return result
    
    @staticmethod
    def filter_not_none(records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """过滤值为None的记录"""
        return [
            {k: v for k, v in record.items() if v is not None}
            for record in records
        ]
    
    @staticmethod
    def flatten_nested(records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """展平嵌套结构"""
        flattened = []
        for record in records:
            flat = {}
            for key, value in record.items():
                if isinstance(value, dict):
                    for sub_key, sub_value in value.items():
                        flat[f"{key}_{sub_key}"] = sub_value
                elif isinstance(value, list):
                    flat[key] = value  # 保持列表
                else:
                    flat[key] = value
            flattened.append(flat)
        return flattened


# ==================== 查询服务核心类 ====================

class QueryService:
    """
    知识图谱查询服务
    
    封装完整查询流程：
    1. 调用cypher_templates获取Cypher语句
    2. 通过neo4j_connector执行查询
    3. 解析结果为业务格式
    4. 统一异常处理
    
    使用方式：
        service = QueryService(neo4j_connector)
        skills = service.get_skills_by_job("Python工程师")
    """
    
    def __init__(self, 
                 neo4j_connector: Optional[Any] = None,
                 config: Optional[Dict[str, Any]] = None,
                 enable_cache: bool = True,
                 cache_ttl: int = 300,
                 raise_on_error: bool = False):
        """
        初始化查询服务
        
        Args:
            neo4j_connector: Neo4j连接器实例
            config: 配置参数
            enable_cache: 是否启用缓存
            cache_ttl: 缓存过期时间（秒）
            raise_on_error: 查询失败时是否抛出 QueryExecutionError
        """
        self.connector = neo4j_connector
        self.config = config or {}
        self.parser = ResultParser()
        self.stats = ServiceStats()
        self.raise_on_error = raise_on_error
        self._stats_lock = RLock()
        
        # 初始化缓存
        self.enable_cache = enable_cache
        self.cache = ResultCache(ttl_seconds=cache_ttl) if enable_cache else None
        
        logger.info("QueryService 初始化完成")
    
    def set_connector(self, neo4j_connector):
        """设置数据库连接器"""
        self.connector = neo4j_connector
        # 连接器可能指向另一个数据库，不应沿用旧缓存。
        self.clear_cache()

    def _record_failure(self, query_name: str, params: Dict[str, Any], error: str,
                        elapsed: float = 0.0):
        """线程安全地记录失败，并限制长时间运行时的内存占用。"""
        with self._stats_lock:
            self.stats.failed_queries += 1
            self.stats.total_execution_time_ms += elapsed
            self.stats.error_log.append({
                "query_name": query_name,
                "params": str(params),
                "error": error,
                "timestamp": datetime.now().isoformat(),
            })
            if len(self.stats.error_log) > 100:
                del self.stats.error_log[:-100]

    def _failure_result(self, query_name: str, params: Dict[str, Any],
                        error: str, elapsed: float = 0.0) -> QueryResult:
        """根据服务模式返回失败结果或抛出异常。"""
        self._record_failure(query_name, params, error, elapsed)
        if self.raise_on_error:
            raise QueryExecutionError(query_name, error)
        return QueryResult(
            success=False,
            query_name=query_name,
            parameters=params,
            execution_time_ms=elapsed,
            error=error,
        )
    
    def _execute_query(self, 
                       query_name: str,
                       cypher_func: Callable,
                       params: Dict[str, Any],
                       result_parser: Optional[Callable] = None,
                       use_cache: bool = True) -> QueryResult:
        """
        执行查询的核心方法
        
        Args:
            query_name: 查询名称
            cypher_func: Cypher模板函数
            params: 查询参数
            result_parser: 结果解析函数
            use_cache: 是否使用缓存
            
        Returns:
            QueryResult: 查询结果
        """
        start_time = time.time()
        with self._stats_lock:
            self.stats.total_queries += 1
            self.stats.query_counts[query_name] += 1
        
        # 参数验证
        if params is None:
            params = {}
        
        # 检查缓存
        if self.enable_cache and use_cache and self.cache:
            cached_data = self.cache.get(query_name, params)
            if cached_data is not None:
                elapsed = (time.time() - start_time) * 1000
                with self._stats_lock:
                    self.stats.successful_queries += 1
                    self.stats.cache_hits += 1
                    self.stats.total_execution_time_ms += elapsed
                
                return QueryResult(
                    success=True,
                    data=cached_data,
                    count=len(cached_data) if isinstance(cached_data, list) else 1,
                    query_name=query_name,
                    parameters=params,
                    execution_time_ms=elapsed,
                    cached=True,
                )
        
        # 检查连接器
        if self.connector is None:
            error_msg = "Neo4j连接器未设置"
            logger.error(error_msg)
            return self._failure_result(query_name, params, error_msg)
        
        # 检查模板是否可用
        if not TEMPLATES_AVAILABLE and cypher_func is None:
            error_msg = "Cypher模板模块不可用"
            logger.error(error_msg)
            return self._failure_result(query_name, params, error_msg)
        
        try:
            # 获取Cypher语句
            if cypher_func:
                # 调用模板函数获取Cypher（带默认参数）
                cypher = cypher_func()
            else:
                error_msg = f"未找到查询模板: {query_name}"
                raise ValueError(error_msg)
            
            # 执行查询
            result = self.connector.execute_read(cypher, params)
            
            if not result.success:
                raise Exception(result.error or "查询执行失败")
            
            # 解析结果
            records = result.records or []
            
            if result_parser:
                data = result_parser(records)
            else:
                data = records
            
            # 计算执行时间
            elapsed = (time.time() - start_time) * 1000
            with self._stats_lock:
                self.stats.successful_queries += 1
                self.stats.total_execution_time_ms += elapsed
            
            # 缓存结果
            if self.enable_cache and use_cache and self.cache:
                self.cache.set(query_name, params, data)
            
            return QueryResult(
                success=True,
                data=data,
                count=len(data) if isinstance(data, list) else 1,
                query_name=query_name,
                parameters=params,
                execution_time_ms=elapsed,
            )
            
        except Exception as e:
            elapsed = (time.time() - start_time) * 1000
            logger.error(f"查询失败 [{query_name}]: {e}")
            return self._failure_result(
                query_name, params, str(e), elapsed=elapsed
            )
    
    # ==================== 第一部分：岗位-技能关联 ====================
    
    def get_skills_by_job(self, job_name: str) -> List[str]:
        """
        查询某个岗位要求的技能列表
        
        Args:
            job_name: 岗位名称
            
        Returns:
            List[str]: 技能名称列表
        """
        result = self._execute_query(
            query_name="get_skills_by_job",
            cypher_func=query_skills_by_job if TEMPLATES_AVAILABLE else None,
            params={"job_name": job_name},
            result_parser=lambda r: self.parser.extract_unique_values(r, "skill_name"),
        )
        return result.data if result.success else []
    
    def get_skills_by_job_with_detail(self, job_name: str) -> List[Dict[str, Any]]:
        """
        查询某个岗位要求的技能详情（含等级、优先级）
        
        Args:
            job_name: 岗位名称
            
        Returns:
            List[Dict]: 技能详情列表
        """
        result = self._execute_query(
            query_name="get_skills_by_job_with_detail",
            cypher_func=query_skills_by_job_with_level if TEMPLATES_AVAILABLE else None,
            params={"job_name": job_name},
            result_parser=lambda r: self.parser.filter_not_none(r),
        )
        return result.data if result.success else []
    
    def get_jobs_by_skill(self, skill_name: str, 
                          year: Optional[int] = None,
                          limit: int = 100) -> List[Dict[str, Any]]:
        """
        查询需要某个技能的岗位列表
        
        Args:
            skill_name: 技能名称
            year: 可选，筛选年份
            limit: 返回数量
            
        Returns:
            List[Dict]: 岗位信息列表
        """
        params = {"skill_name": skill_name, "year": year, "limit": limit}
        
        result = self._execute_query(
            query_name="get_jobs_by_skill",
            cypher_func=query_jobs_by_skill if TEMPLATES_AVAILABLE else None,
            params=params,
        )
        return result.data if result.success else []
    
    def get_skill_count_by_job(self, job_name: str) -> Dict[str, Any]:
        """
        统计某个岗位要求的技能数量
        
        Args:
            job_name: 岗位名称
            
        Returns:
            Dict: 技能统计信息
        """
        result = self._execute_query(
            query_name="get_skill_count_by_job",
            cypher_func=query_skill_count_by_job if TEMPLATES_AVAILABLE else None,
            params={"job_name": job_name},
        )
        return result.data[0] if result.success and result.data else {}
    
    # ==================== 第二部分：技能趋势分析 ====================
    
    def get_skill_trend(self, skill_name: str) -> List[Dict[str, Any]]:
        """
        查询技能历年需求趋势
        
        Args:
            skill_name: 技能名称
            
        Returns:
            List[Dict]: 年度需求数据
        """
        result = self._execute_query(
            query_name="get_skill_trend",
            cypher_func=query_skill_trend if TEMPLATES_AVAILABLE else None,
            params={"skill_name": skill_name},
        )
        return result.data if result.success else []
    
    def get_top_skills_by_year(self, year: int, limit: int = 20) -> List[Dict[str, Any]]:
        """
        查询某年最热门技能
        
        Args:
            year: 年份
            limit: 返回数量
            
        Returns:
            List[Dict]: 热门技能列表
        """
        result = self._execute_query(
            query_name="get_top_skills_by_year",
            cypher_func=query_top_skills_by_year if TEMPLATES_AVAILABLE else None,
            params={"year": year, "limit": limit},
        )
        return result.data if result.success else []
    
    def get_skill_growth_rate(self, skill_name: str) -> List[Dict[str, Any]]:
        """
        查询技能年增长率
        
        Args:
            skill_name: 技能名称
            
        Returns:
            List[Dict]: 增长率数据
        """
        result = self._execute_query(
            query_name="get_skill_growth_rate",
            cypher_func=query_skill_growth_rate if TEMPLATES_AVAILABLE else None,
            params={"skill_name": skill_name},
        )
        return result.data if result.success else []
    
    def get_emerging_skills(self, start_year: int, end_year: int,
                            threshold: int = 3, limit: int = 20) -> List[Dict[str, Any]]:
        """
        查询新兴技能
        
        Args:
            start_year: 起始年份
            end_year: 结束年份
            threshold: 增长阈值
            limit: 返回数量
            
        Returns:
            List[Dict]: 新兴技能列表
        """
        result = self._execute_query(
            query_name="get_emerging_skills",
            cypher_func=query_emerging_skills if TEMPLATES_AVAILABLE else None,
            params={
                "start_year": start_year,
                "end_year": end_year,
                "threshold": threshold,
                "limit": limit,
            },
        )
        return result.data if result.success else []
    
    def get_declining_skills(self, start_year: int, end_year: int,
                              limit: int = 20) -> List[Dict[str, Any]]:
        """
        查询衰退技能
        
        Args:
            start_year: 起始年份
            end_year: 结束年份
            limit: 返回数量
            
        Returns:
            List[Dict]: 衰退技能列表
        """
        result = self._execute_query(
            query_name="get_declining_skills",
            cypher_func=query_declining_skills if TEMPLATES_AVAILABLE else None,
            params={
                "start_year": start_year,
                "end_year": end_year,
                "limit": limit,
            },
        )
        return result.data if result.success else []
    
    def get_skill_type_distribution(self, year: int) -> List[Dict[str, Any]]:
        """
        查询技能类型分布
        
        Args:
            year: 年份
            
        Returns:
            List[Dict]: 类型分布数据
        """
        result = self._execute_query(
            query_name="get_skill_type_distribution",
            cypher_func=query_skill_type_distribution if TEMPLATES_AVAILABLE else None,
            params={"year": year},
        )
        return result.data if result.success else []
    
    # ==================== 第三部分：薪资分析 ====================
    
    def get_salary_by_job(self, job_name: str) -> Dict[str, Any]:
        """
        查询岗位薪资范围
        
        Args:
            job_name: 岗位名称
            
        Returns:
            Dict: 薪资信息
        """
        result = self._execute_query(
            query_name="get_salary_by_job",
            cypher_func=query_salary_by_job if TEMPLATES_AVAILABLE else None,
            params={"job_name": job_name},
        )
        return result.data[0] if result.success and result.data else {}
    
    def get_salary_by_skill(self, skill_name: str) -> Dict[str, Any]:
        """
        查询需要某技能的岗位薪资统计
        
        Args:
            skill_name: 技能名称
            
        Returns:
            Dict: 薪资统计
        """
        result = self._execute_query(
            query_name="get_salary_by_skill",
            cypher_func=query_salary_by_skill if TEMPLATES_AVAILABLE else None,
            params={"skill_name": skill_name},
        )
        return result.data[0] if result.success and result.data else {}
    
    def get_salary_by_skill_combination(self, skills: List[str],
                                         match_all: bool = True) -> Dict[str, Any]:
        """
        查询技能组合的薪资
        
        Args:
            skills: 技能列表
            match_all: 是否必须全部匹配
            
        Returns:
            Dict: 薪资统计
        """
        # 去除重复和空白技能，否则 match_all 会因为列表长度被放大而永远无法匹配。
        skills = list(dict.fromkeys(
            skill.strip() for skill in skills
            if isinstance(skill, str) and skill.strip()
        ))
        if not skills:
            return {}

        params = {"skills": skills}
        if match_all:
            cypher_func = query_salary_by_skill_combination
        else:
            cypher_func = lambda: query_salary_by_skill_combination(match_all=False)
        
        result = self._execute_query(
            query_name="get_salary_by_skill_combination",
            cypher_func=cypher_func if TEMPLATES_AVAILABLE else None,
            params=params,
        )
        return result.data[0] if result.success and result.data else {}
    
    def get_salary_trend_by_skill(self, skill_name: str) -> List[Dict[str, Any]]:
        """
        查询技能薪资年度趋势
        
        Args:
            skill_name: 技能名称
            
        Returns:
            List[Dict]: 薪资趋势数据
        """
        result = self._execute_query(
            query_name="get_salary_trend_by_skill",
            cypher_func=query_salary_trend_by_skill if TEMPLATES_AVAILABLE else None,
            params={"skill_name": skill_name},
        )
        return result.data if result.success else []
    
    def get_high_salary_skills(self, min_salary: int = 30000,
                                year: Optional[int] = None,
                                limit: int = 20) -> List[Dict[str, Any]]:
        """
        查询高薪岗位最常要求的技能
        
        Args:
            min_salary: 最低薪资阈值
            year: 可选年份
            limit: 返回数量
            
        Returns:
            List[Dict]: 高薪技能列表
        """
        params = {"min_salary": min_salary, "year": year, "limit": limit}
        
        result = self._execute_query(
            query_name="get_high_salary_skills",
            cypher_func=query_high_salary_skills if TEMPLATES_AVAILABLE else None,
            params=params,
        )
        return result.data if result.success else []
    
    # ==================== 第四部分：地域分析 ====================
    
    def get_jobs_by_city(self, city: str, year: Optional[int] = None,
                          limit: int = 100) -> List[Dict[str, Any]]:
        """
        查询某城市AI岗位
        
        Args:
            city: 城市名称
            year: 可选年份
            limit: 返回数量
            
        Returns:
            List[Dict]: 岗位列表
        """
        params = {"city": city, "year": year, "limit": limit}
        
        result = self._execute_query(
            query_name="get_jobs_by_city",
            cypher_func=query_jobs_by_city if TEMPLATES_AVAILABLE else None,
            params=params,
        )
        return result.data if result.success else []
    
    def get_city_job_count(self, year: int, limit: int = 20) -> List[Dict[str, Any]]:
        """
        查询城市AI岗位数量排名
        
        Args:
            year: 年份
            limit: 返回城市数量
            
        Returns:
            List[Dict]: 城市排名
        """
        result = self._execute_query(
            query_name="get_city_job_count",
            cypher_func=query_city_job_count if TEMPLATES_AVAILABLE else None,
            params={"year": year, "limit": limit},
        )
        return result.data if result.success else []
    
    def get_skill_by_city(self, skill_name: str, 
                           limit: int = 20) -> List[Dict[str, Any]]:
        """
        查询技能的城市分布
        
        Args:
            skill_name: 技能名称
            limit: 返回城市数量
            
        Returns:
            List[Dict]: 城市分布
        """
        result = self._execute_query(
            query_name="get_skill_by_city",
            cypher_func=query_skill_by_city if TEMPLATES_AVAILABLE else None,
            params={"skill_name": skill_name, "limit": limit},
        )
        return result.data if result.success else []
    
    def get_city_skill_profile(self, city: str, year: Optional[int] = None,
                                 limit: int = 30) -> List[Dict[str, Any]]:
        """
        查询城市技能需求画像
        
        Args:
            city: 城市名称
            year: 可选年份
            limit: 返回技能数量
            
        Returns:
            List[Dict]: 技能画像
        """
        params = {"city": city, "year": year, "limit": limit}
        
        result = self._execute_query(
            query_name="get_city_skill_profile",
            cypher_func=query_city_skill_profile if TEMPLATES_AVAILABLE else None,
            params=params,
        )
        return result.data if result.success else []
    
    def get_city_salary_comparison(self, skill_name: str,
                                     limit: int = 15) -> List[Dict[str, Any]]:
        """
        查询不同城市对同一技能的薪资对比
        
        Args:
            skill_name: 技能名称
            limit: 返回城市数量
            
        Returns:
            List[Dict]: 薪资对比
        """
        result = self._execute_query(
            query_name="get_city_salary_comparison",
            cypher_func=query_city_salary_comparison if TEMPLATES_AVAILABLE else None,
            params={"skill_name": skill_name, "limit": limit},
        )
        return result.data if result.success else []
    
    # ==================== 第五部分：企业分析 ====================
    
    def get_jobs_by_company(self, company_name: str, 
                             limit: int = 50) -> List[Dict[str, Any]]:
        """
        查询企业发布的AI岗位
        
        Args:
            company_name: 企业名称
            limit: 返回数量
            
        Returns:
            List[Dict]: 岗位列表
        """
        result = self._execute_query(
            query_name="get_jobs_by_company",
            cypher_func=query_jobs_by_company if TEMPLATES_AVAILABLE else None,
            params={"company_name": company_name, "limit": limit},
        )
        return result.data if result.success else []
    
    def get_company_skill_profile(self, company_name: str,
                                    limit: int = 30) -> List[Dict[str, Any]]:
        """
        查询企业技能需求画像
        
        Args:
            company_name: 企业名称
            limit: 返回技能数量
            
        Returns:
            List[Dict]: 技能画像
        """
        result = self._execute_query(
            query_name="get_company_skill_profile",
            cypher_func=query_company_skill_profile if TEMPLATES_AVAILABLE else None,
            params={"company_name": company_name, "limit": limit},
        )
        return result.data if result.success else []
    
    def get_company_recruitment_trend(self, company_name: str) -> List[Dict[str, Any]]:
        """
        查询企业历年招聘趋势
        
        Args:
            company_name: 企业名称
            
        Returns:
            List[Dict]: 招聘趋势
        """
        result = self._execute_query(
            query_name="get_company_recruitment_trend",
            cypher_func=query_company_recruitment_trend if TEMPLATES_AVAILABLE else None,
            params={"company_name": company_name},
        )
        return result.data if result.success else []
    
    def get_top_companies_by_ai_jobs(self, year: int,
                                       limit: int = 20) -> List[Dict[str, Any]]:
        """
        查询AI岗位发布最多的企业
        
        Args:
            year: 年份
            limit: 返回数量
            
        Returns:
            List[Dict]: 企业排名
        """
        result = self._execute_query(
            query_name="get_top_companies_by_ai_jobs",
            cypher_func=query_top_companies_by_ai_jobs if TEMPLATES_AVAILABLE else None,
            params={"year": year, "limit": limit},
        )
        return result.data if result.success else []
    
    # ==================== 第六部分：学历与经验分析 ====================
    
    def get_jobs_by_education(self, education: str, year: Optional[int] = None,
                               limit: int = 100) -> List[Dict[str, Any]]:
        """
        查询要求特定学历的岗位
        
        Args:
            education: 学历要求
            year: 可选年份
            limit: 返回数量
            
        Returns:
            List[Dict]: 岗位列表
        """
        params = {"education": education, "year": year, "limit": limit}
        
        result = self._execute_query(
            query_name="get_jobs_by_education",
            cypher_func=query_jobs_by_education if TEMPLATES_AVAILABLE else None,
            params=params,
        )
        return result.data if result.success else []
    
    def get_salary_by_education(self, year: int) -> List[Dict[str, Any]]:
        """
        查询不同学历要求的薪资对比
        
        Args:
            year: 年份
            
        Returns:
            List[Dict]: 薪资对比
        """
        result = self._execute_query(
            query_name="get_salary_by_education",
            cypher_func=query_salary_by_education if TEMPLATES_AVAILABLE else None,
            params={"year": year},
        )
        return result.data if result.success else []
    
    def get_education_distribution(self, year: int) -> List[Dict[str, Any]]:
        """
        查询学历要求分布
        
        Args:
            year: 年份
            
        Returns:
            List[Dict]: 学历分布
        """
        result = self._execute_query(
            query_name="get_education_distribution",
            cypher_func=query_education_distribution if TEMPLATES_AVAILABLE else None,
            params={"year": year},
        )
        return result.data if result.success else []
    
    def get_jobs_by_experience(self, min_exp: float, max_exp: Optional[float] = None,
                                 limit: int = 100) -> List[Dict[str, Any]]:
        """
        查询要求特定经验年限的岗位
        
        Args:
            min_exp: 最低经验年限
            max_exp: 最高经验年限（可选）
            limit: 返回数量
            
        Returns:
            List[Dict]: 岗位列表
        """
        params = {"min_exp": min_exp, "max_exp": max_exp, "limit": limit}
        
        result = self._execute_query(
            query_name="get_jobs_by_experience",
            cypher_func=query_jobs_by_experience if TEMPLATES_AVAILABLE else None,
            params=params,
        )
        return result.data if result.success else []
    
    # ==================== 第七部分：技能网络分析 ====================
    
    def get_skill_cooccurrence(self, skill_name: str, min_cooccurrence: int = 2,
                                 limit: int = 30) -> List[Dict[str, Any]]:
        """
        查询技能共现关系
        
        Args:
            skill_name: 目标技能
            min_cooccurrence: 最小共现次数
            limit: 返回数量
            
        Returns:
            List[Dict]: 共现技能列表
        """
        result = self._execute_query(
            query_name="get_skill_cooccurrence",
            cypher_func=query_skill_cooccurrence if TEMPLATES_AVAILABLE else None,
            params={
                "skill_name": skill_name,
                "min_cooccurrence": min_cooccurrence,
                "limit": limit,
            },
        )
        return result.data if result.success else []
    
    def get_skill_centrality(self, limit: int = 30) -> List[Dict[str, Any]]:
        """
        查询技能中心性排名
        
        Args:
            limit: 返回数量
            
        Returns:
            List[Dict]: 技能中心性排名
        """
        result = self._execute_query(
            query_name="get_skill_centrality",
            cypher_func=query_skill_centrality if TEMPLATES_AVAILABLE else None,
            params={"limit": limit},
        )
        return result.data if result.success else []
    
    def get_skill_transition(self, prev_skill: str, 
                              next_skill: str) -> List[Dict[str, Any]]:
        """
        查询从技能A到技能B的岗位迁移
        
        Args:
            prev_skill: 前置技能
            next_skill: 目标技能
            
        Returns:
            List[Dict]: 共同需求岗位
        """
        result = self._execute_query(
            query_name="get_skill_transition",
            cypher_func=query_skill_transition if TEMPLATES_AVAILABLE else None,
            params={"prev_skill": prev_skill, "next_skill": next_skill},
        )
        return result.data if result.success else []
    
    # ==================== 第八部分：时序分析 ====================
    
    def get_temporal_skill_evolution(self, start_year: int, end_year: int,
                                       limit: int = 20) -> List[Dict[str, Any]]:
        """
        查询技能时序演变
        
        Args:
            start_year: 起始年份
            end_year: 结束年份
            limit: 返回数量
            
        Returns:
            List[Dict]: 技能演变数据
        """
        result = self._execute_query(
            query_name="get_temporal_skill_evolution",
            cypher_func=query_temporal_skill_evolution if TEMPLATES_AVAILABLE else None,
            params={
                "start_year": start_year,
                "end_year": end_year,
                "limit": limit,
            },
        )
        return result.data if result.success else []
    
    def get_new_skills_by_year(self, year: int) -> List[Dict[str, Any]]:
        """
        查询某年新出现的技能
        
        Args:
            year: 年份
            
        Returns:
            List[Dict]: 新技能列表
        """
        result = self._execute_query(
            query_name="get_new_skills_by_year",
            cypher_func=query_new_skills_by_year if TEMPLATES_AVAILABLE else None,
            params={"year": year},
        )
        return result.data if result.success else []
    
    # ==================== 第九部分：AI关键词分析 ====================
    
    def get_jobs_by_keyword(self, keyword: str, 
                             limit: int = 100) -> List[Dict[str, Any]]:
        """
        查询AI关键词对应的岗位
        
        Args:
            keyword: AI关键词
            limit: 返回数量
            
        Returns:
            List[Dict]: 岗位列表
        """
        result = self._execute_query(
            query_name="get_jobs_by_keyword",
            cypher_func=query_jobs_by_keyword if TEMPLATES_AVAILABLE else None,
            params={"keyword": keyword, "limit": limit},
        )
        return result.data if result.success else []
    
    def get_keyword_trend(self, keyword: str) -> List[Dict[str, Any]]:
        """
        查询AI关键词热度趋势
        
        Args:
            keyword: AI关键词
            
        Returns:
            List[Dict]: 趋势数据
        """
        result = self._execute_query(
            query_name="get_keyword_trend",
            cypher_func=query_keyword_trend if TEMPLATES_AVAILABLE else None,
            params={"keyword": keyword},
        )
        return result.data if result.success else []
    
    # ==================== 第十部分：综合查询 ====================
    
    def get_graph_statistics(self) -> Dict[str, Any]:
        """
        查询知识图谱整体统计
        
        Returns:
            Dict: 统计信息
        """
        result = self._execute_query(
            query_name="get_graph_statistics",
            cypher_func=query_graph_statistics if TEMPLATES_AVAILABLE else None,
            params={},
            use_cache=False,
        )
        if result.success and result.data:
            return self.parser.to_key_value(result.data, "node_type", "node_count")
        return {}
    
    def get_yearly_summary(self, year: int) -> Dict[str, Any]:
        """
        查询年度综合统计
        
        Args:
            year: 年份
            
        Returns:
            Dict: 年度统计
        """
        result = self._execute_query(
            query_name="get_yearly_summary",
            cypher_func=query_yearly_summary if TEMPLATES_AVAILABLE else None,
            params={"year": year},
        )
        return result.data[0] if result.success and result.data else {}
    
    def search(self, search_term: str, limit: int = 50) -> List[Dict[str, Any]]:
        """
        全文搜索岗位
        
        Args:
            search_term: 搜索关键词
            limit: 返回数量
            
        Returns:
            List[Dict]: 匹配的岗位
        """
        result = self._execute_query(
            query_name="search",
            cypher_func=query_full_text_search if TEMPLATES_AVAILABLE else None,
            params={"search_term": search_term, "limit": limit},
            use_cache=False,
        )
        return result.data if result.success else []
    
    # ==================== 批量查询 ====================
    
    def get_skills_batch(self, job_names: List[str]) -> Dict[str, List[str]]:
        """
        批量查询多个岗位的技能
        
        Args:
            job_names: 岗位名称列表
            
        Returns:
            Dict[str, List[str]]: 岗位-技能映射
        """
        result = {}
        for job_name in job_names:
            result[job_name] = self.get_skills_by_job(job_name)
        return result
    
    def get_skill_trends_batch(self, skill_names: List[str]) -> Dict[str, List[Dict]]:
        """
        批量查询多个技能的趋势
        
        Args:
            skill_names: 技能名称列表
            
        Returns:
            Dict[str, List[Dict]]: 技能-趋势映射
        """
        result = {}
        for skill_name in skill_names:
            result[skill_name] = self.get_skill_trend(skill_name)
        return result
    
    # ==================== 复合查询 ====================
    
    def get_comprehensive_job_analysis(self, job_name: str) -> Dict[str, Any]:
        """
        获取岗位综合分析（技能、薪资、企业、地点）
        
        Args:
            job_name: 岗位名称
            
        Returns:
            Dict: 综合分析结果
        """
        return {
            "job_name": job_name,
            "skills": self.get_skills_by_job(job_name),
            "skill_details": self.get_skills_by_job_with_detail(job_name),
            "salary": self.get_salary_by_job(job_name),
            "skill_count": self.get_skill_count_by_job(job_name),
        }
    
    def get_comprehensive_skill_analysis(self, skill_name: str) -> Dict[str, Any]:
        """
        获取技能综合分析（趋势、薪资、城市分布、共现）
        
        Args:
            skill_name: 技能名称
            
        Returns:
            Dict: 综合分析结果
        """
        return {
            "skill_name": skill_name,
            "trend": self.get_skill_trend(skill_name),
            "salary": self.get_salary_by_skill(skill_name),
            "city_distribution": self.get_skill_by_city(skill_name),
            "cooccurrence": self.get_skill_cooccurrence(skill_name),
            "growth_rate": self.get_skill_growth_rate(skill_name),
        }
    
    def get_yearly_report(self, year: int) -> Dict[str, Any]:
        """
        获取年度综合报告
        
        Args:
            year: 年份
            
        Returns:
            Dict: 年度报告
        """
        return {
            "year": year,
            "summary": self.get_yearly_summary(year),
            "top_skills": self.get_top_skills_by_year(year),
            "top_companies": self.get_top_companies_by_ai_jobs(year),
            "city_ranking": self.get_city_job_count(year),
            "education_distribution": self.get_education_distribution(year),
            "skill_type_distribution": self.get_skill_type_distribution(year),
        }
    
    # ==================== 服务管理 ====================
    
    def get_service_stats(self) -> Dict[str, Any]:
        """获取服务统计"""
        with self._stats_lock:
            stats = self.stats.to_dict()
        if self.cache:
            stats["cache"] = self.cache.get_stats()
        return stats
    
    def clear_cache(self):
        """清除缓存"""
        if self.cache:
            self.cache.clear()
            logger.info("缓存已清除")
    
    def print_service_stats(self):
        """打印服务统计"""
        stats = self.get_service_stats()
        print("\n" + "=" * 60)
        print("📊 查询服务统计")
        print("=" * 60)
        print(f"总查询数: {stats['total_queries']}")
        print(f"成功: {stats['successful_queries']}")
        print(f"失败: {stats['failed_queries']}")
        print(f"平均执行时间: {stats['avg_execution_time_ms']}ms")
        
        if "cache" in stats:
            cache_stats = stats["cache"]
            print(f"\n缓存统计:")
            print(f"  大小: {cache_stats['size']}/{cache_stats['max_size']}")
            print(f"  命中率: {cache_stats['hit_rate']}%")
        
        if stats["top_queries"]:
            print(f"\n最常用查询:")
            for query_name, count in stats["top_queries"][:5]:
                print(f"  {query_name}: {count}次")
        print("-" * 60)
    
    def __enter__(self):
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        if self.connector and hasattr(self.connector, "disconnect"):
            self.connector.disconnect()


# ==================== 便捷函数 ====================

def create_query_service(uri: str = "bolt://localhost:7687",
                          username: str = "neo4j",
                          password: str = "",
                          database: str = "neo4j",
                          enable_cache: bool = True,
                          cache_ttl: int = 300,
                          raise_on_error: bool = False) -> QueryService:
    """
    创建查询服务实例（便捷函数）
    
    Args:
        uri: Neo4j连接URI
        username: 用户名
        password: 密码
        database: 数据库名
        enable_cache: 是否启用缓存
        cache_ttl: 缓存过期时间（秒）
        raise_on_error: 查询失败时是否抛出 QueryExecutionError
        
    Returns:
        QueryService: 查询服务实例
    """
    if CONNECTOR_AVAILABLE:
        config = Neo4jConfig(
            uri=uri,
            username=username,
            password=password,
            database=database,
        )
        connector = Neo4jConnector(config)
        connector.connect()
        return QueryService(
            connector,
            enable_cache=enable_cache,
            cache_ttl=cache_ttl,
            raise_on_error=raise_on_error,
        )
    else:
        raise ImportError("neo4j_connector模块不可用")


# ==================== 使用示例 ====================

if __name__ == "__main__":
    print("=" * 60)
    print("QueryService 使用示例")
    print("=" * 60)
    
    # 创建服务实例（需要Neo4j运行）
    # service = create_query_service(password="your_password")
    
    # 模拟演示
    print("""
使用方法：
    from query_service import QueryService, create_query_service
    
    # 方式1：使用便捷函数创建
    service = create_query_service(
        uri="bolt://localhost:7687",
        username="neo4j", 
        password="your_password"
    )
    
    # 方式2：手动创建
    from neo4j_connector import Neo4jConnector, Neo4jConfig
    config = Neo4jConfig(uri="bolt://localhost:7687", password="your_password")
    connector = Neo4jConnector(config)
    connector.connect()
    service = QueryService(connector, enable_cache=True)
    
    # 查询岗位技能
    skills = service.get_skills_by_job("Python工程师")
    print(f"Python工程师需要掌握的技能: {skills}")
    
    # 查询技能趋势
    trend = service.get_skill_trend("Python")
    print(f"Python技能趋势: {trend}")
    
    # 查询高薪技能
    high_salary = service.get_high_salary_skills(min_salary=30000)
    print(f"高薪技能: {high_salary}")
    
    # 获取年度报告
    report = service.get_yearly_report(2025)
    print(f"2025年度报告: {report}")
    
    # 综合技能分析
    analysis = service.get_comprehensive_skill_analysis("PyTorch")
    print(f"PyTorch综合分析: {analysis}")
    
    # 查看服务统计
    service.print_service_stats()
    """)
