"""
知识图谱构建与服务平台主入口 - main.py
项目总调度模块，实现全流程自动化执行

功能：
1. 模式选择：图谱构建 / 服务启动 / 全流程
2. 按序调用各子模块完成知识图谱构建
3. 构建完成后自动启动API服务
4. 进度显示与日志记录
5. 错误处理与回滚
6. 配置文件支持
7. 命令行参数解析

执行流程：
    读取CSV → data_cleaning.py → entity_mapping.py → relation_extraction.py
    → build_nodes.py → build_relations.py → neo4j_connector.py → 启动app.py

使用方式：
    # 完整构建+启动服务
    python main.py --mode all --data-dir ./data --password neo4j123
    
    # 仅构建图谱
    python main.py --mode build --data-dir ./data
    
    # 仅启动服务
    python main.py --mode serve
    
    # 使用配置文件
    python main.py --config config.json

Author: 知识图谱团队
Version: 1.0.0
"""

import os
import sys
import json
import time
import logging
import argparse
import traceback
import gc
from pathlib import Path
from logging.handlers import RotatingFileHandler
from typing import Dict, Iterable, Iterator, List, Optional, Any, Tuple, Union
from datetime import datetime
from enum import Enum
from dataclasses import dataclass, field, asdict

# Logging is configured by the CLI entry point. Importing this module should
# not create files or replace logging handlers owned by a test runner/library.
LOG_DIR = Path(__file__).resolve().parent / "logs"
logger = logging.getLogger(__name__)
logger.addHandler(logging.NullHandler())


def configure_logging(verbose: bool = False) -> None:
    """Configure bounded console/file logging for command-line runs."""
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    log_file = RotatingFileHandler(
        LOG_DIR / "knowledge_graph_build.log",
        maxBytes=10 * 1024 * 1024,
        backupCount=3,
        encoding="utf-8",
        delay=True,
    )
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(asctime)s - %(levelname)s - %(message)s",
        handlers=[logging.StreamHandler(sys.stdout), log_file],
        force=True,
    )


# ==================== 模式枚举 ====================

class BuildMode(str, Enum):
    """构建模式"""
    ALL = "all"           # 完整构建 + 启动服务
    BUILD = "build"       # 仅构建图谱
    SERVE = "serve"       # 仅启动API服务
    CLEAN = "clean"       # 仅数据清洗
    IMPORT = "import"     # 从已有清洗数据导入
    RESUME = "resume"     # 从断点续传


# ==================== 配置数据类 ====================

@dataclass
class BuildConfig:
    """构建配置"""
    # Neo4j配置
    neo4j_uri: str = "bolt://localhost:7687"
    neo4j_username: str = "neo4j"
    neo4j_password: str = ""
    neo4j_database: str = "neo4j"
    
    # 数据路径
    data_dir: str = "./data"
    output_dir: str = "./output"
    cleaned_data_path: str = "./output/cleaned_data.json"
    mapped_data_path: str = "./output/mapped_data.json"
    triples_path: str = "./output/triples.json"
    cypher_path: str = "./output/cypher_scripts"
    
    # 文件模式
    csv_pattern: str = "*.csv"
    
    # 构建选项
    skip_cleaning: bool = False
    skip_mapping: bool = False
    skip_extraction: bool = False
    skip_nodes: bool = False
    skip_relations: bool = False
    
    # 批量大小
    node_batch_size: int = 500
    relation_batch_size: int = 500
    
    # API服务配置
    api_host: str = "0.0.0.0"
    api_port: int = 8000
    api_reload: bool = False
    api_workers: int = 1
    
    # 其他
    clear_database: bool = False
    create_indexes: bool = True
    verbose: bool = False
    dry_run: bool = False
    force_rebuild: bool = False
    save_intermediate_artifacts: bool = False
    include_job_descriptions: bool = False
    processing_batch_size: int = 10000
    
    def to_dict(self) -> Dict[str, Any]:
        d = asdict(self)
        d["neo4j_password"] = "******"
        return d


# ==================== 构建状态追踪 ====================

@dataclass
class BuildState:
    """构建状态"""
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    current_step: str = "initializing"
    steps_completed: List[str] = field(default_factory=list)
    steps_failed: List[str] = field(default_factory=list)
    total_records: int = 0
    cleaned_records: int = 0
    mapped_entities: int = 0
    extracted_triples: int = 0
    nodes_created: int = 0
    relations_created: int = 0
    errors: List[Dict[str, Any]] = field(default_factory=list)
    
    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)
    
    def save(self, filepath: str):
        output_path = Path(filepath)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        temp_path = output_path.with_name(f"{output_path.name}.tmp")
        try:
            with temp_path.open('w', encoding='utf-8') as f:
                json.dump(self.to_dict(), f, ensure_ascii=False, indent=2)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp_path, output_path)
        except Exception:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                pass
            raise
    
    @classmethod
    def load(cls, filepath: str) -> 'BuildState':
        with open(filepath, 'r', encoding='utf-8') as f:
            data = json.load(f)
        return cls(**data)


# ==================== 步骤计时器 ====================

class StepTimer:
    """步骤计时器"""
    
    def __init__(self):
        self.timings: Dict[str, float] = {}
        self._current_step: Optional[str] = None
        self._start_time: Optional[float] = None
    
    def start(self, step_name: str):
        self._current_step = step_name
        self._start_time = time.time()
        logger.info(f"{'='*60}")
        logger.info(f"▶ 开始: {step_name}")
        logger.info(f"{'='*60}")
    
    def stop(self):
        if self._current_step and self._start_time:
            elapsed = time.time() - self._start_time
            self.timings[self._current_step] = self.timings.get(self._current_step, 0.0) + elapsed
            logger.info(f"✓ 完成: {self._current_step} (耗时: {elapsed:.2f}秒)")
            self._current_step = None
            self._start_time = None
    
    def summary(self) -> str:
        lines = ["\n" + "="*60]
        lines.append("⏱ 各步骤耗时统计")
        lines.append("="*60)
        total = 0
        for step, duration in self.timings.items():
            lines.append(f"  {step}: {duration:.2f}秒")
            total += duration
        lines.append(f"  {'─'*40}")
        lines.append(f"  总耗时: {total:.2f}秒 ({total/60:.1f}分钟)")
        lines.append("="*60)
        return "\n".join(lines)


# ==================== 主构建器 ====================

class KnowledgeGraphBuilder:
    """
    知识图谱构建器
    
    按序执行各模块，完成从原始数据到知识图谱的全流程
    """
    
    def __init__(self, config: BuildConfig):
        """
        初始化构建器
        
        Args:
            config: 构建配置
        """
        self.config = config
        self.state = BuildState()
        self.timer = StepTimer()
        self._modules_loaded = False
        self._artifact_identity_backfilled = False
        self._precounted_triples = 0
        
        # 模块引用
        self.cleaner = None
        self.mapper = None
        self.extractor = None
        self.node_builder = None
        self.relation_builder = None
        self.connector = None
        
    def _mark_step_completed(self, step_name: str) -> None:
        """Record successful stages once, including repeated stream batches."""
        if step_name not in self.state.steps_completed:
            self.state.steps_completed.append(step_name)
    
    def _load_modules(self) -> bool:
        """
        加载所有子模块
        
        Returns:
            bool: 是否全部加载成功
        """
        if self._modules_loaded:
            return True
        
        logger.info("加载子模块...")
        errors = []
        
        # 加载数据清洗模块
        try:
            from data_processing.data_cleaning import DataCleaner, CleaningConfig, CSVDataLoader
            self.DataCleaner = DataCleaner
            self.CleaningConfig = CleaningConfig
            self.CSVDataLoader = CSVDataLoader
            logger.info("  ✓ data_cleaning.py")
        except ImportError as e:
            errors.append(f"data_cleaning.py: {e}")
            logger.warning(f"  ✗ data_cleaning.py: {e}")
        
        # 加载实体映射模块
        try:
            from data_processing.entity_mapping import EntityMapper, EntityType
            self.EntityMapper = EntityMapper
            self.EntityType = EntityType
            logger.info("  ✓ entity_mapping.py")
        except ImportError as e:
            errors.append(f"entity_mapping.py: {e}")
            logger.warning(f"  ✗ entity_mapping.py: {e}")
        
        # 加载关系抽取模块
        try:
            from data_processing.relation_extraction import RelationExtractor, Triple, EntityIDGenerator
            self.RelationExtractor = RelationExtractor
            self.Triple = Triple
            self.EntityIDGenerator = EntityIDGenerator
            logger.info("  ✓ relation_extraction.py")
        except ImportError as e:
            errors.append(f"relation_extraction.py: {e}")
            logger.warning(f"  ✗ relation_extraction.py: {e}")
        
        # 加载节点构建模块
        try:
            from graph_builder.build_nodes import NodeBuilder, EntityDataConverter
            self.NodeBuilder = NodeBuilder
            self.EntityDataConverter = EntityDataConverter
            logger.info("  ✓ build_nodes.py")
        except ImportError as e:
            errors.append(f"build_nodes.py: {e}")
            logger.warning(f"  ✗ build_nodes.py: {e}")
        
        # 加载关系构建模块
        try:
            from graph_builder.build_relations import RelationBuilder, Triple as RelTriple
            self.RelationBuilder = RelationBuilder
            self.RelTriple = RelTriple
            logger.info("  ✓ build_relations.py")
        except ImportError as e:
            errors.append(f"build_relations.py: {e}")
            logger.warning(f"  ✗ build_relations.py: {e}")
        
        # 加载Neo4j连接器
        try:
            from graph_builder.neo4j_connector import Neo4jConnector, Neo4jConfig
            self.Neo4jConnector = Neo4jConnector
            self.Neo4jConfig = Neo4jConfig
            logger.info("  ✓ neo4j_connector.py")
        except ImportError as e:
            errors.append(f"neo4j_connector.py: {e}")
            logger.warning(f"  ✗ neo4j_connector.py: {e}")
        
        if errors:
            logger.error(f"模块加载失败: {len(errors)}个")
            for err in errors:
                logger.error(f"  - {err}")
            return False
        
        self._modules_loaded = True
        return True
    
    def _init_neo4j_connection(self) -> bool:
        """
        初始化Neo4j连接
        
        Returns:
            bool: 是否连接成功
        """
        logger.info("初始化Neo4j连接...")
        
        neo4j_config = self.Neo4jConfig(
            uri=self.config.neo4j_uri,
            username=self.config.neo4j_username,
            password=self.config.neo4j_password,
            database=self.config.neo4j_database,
        )
        
        self.connector = self.Neo4jConnector(neo4j_config)
        
        if not self.connector.connect():
            logger.error("Neo4j连接失败")
            return False
        
        logger.info(f"✓ Neo4j连接成功 ({self.config.neo4j_uri})")
        
        # 可选：清空数据库
        if self.config.clear_database:
            logger.warning("正在清空数据库...")
            result = self.connector.clear_database(confirm=True)
            if result.success:
                logger.info("✓ 数据库已清空")
            else:
                raise RuntimeError(f"清空数据库失败: {result.error}")
        
        return True
    
    def _load_csv_files(self) -> List[Dict[str, Any]]:
        """
        加载CSV数据文件
        
        Returns:
            List[Dict]: 原始记录列表
        """
        logger.info("加载CSV数据文件...")
        
        csv_files = self._source_csv_files()
        
        if not csv_files:
            raise FileNotFoundError(f"在 {self.config.data_dir} 中未找到CSV文件")
        
        logger.info(f"找到 {len(csv_files)} 个CSV文件:")
        for f in csv_files:
            logger.info(f"  - {f.name}")
        
        loader = self.CSVDataLoader()
        all_records = loader.load_multiple_csv([str(f) for f in csv_files])
        
        self.state.total_records = len(all_records)
        logger.info(f"✓ 共加载 {len(all_records)} 条原始记录")
        
        return all_records

    def _source_csv_files(self) -> List[Path]:
        """按稳定顺序返回输入CSV文件。"""
        data_dir = Path(self.config.data_dir)
        if not data_dir.is_dir():
            return []
        # rglob also includes matching files directly under data_dir. Using it
        # unconditionally avoids silently ignoring nested files merely because
        # one CSV happens to exist at the root.
        return sorted(
            path for path in data_dir.rglob(self.config.csv_pattern)
            if path.is_file()
        )

    def _can_reuse(self, artifact_path: str, dependencies: List[Union[str, Path]]) -> bool:
        """仅在产物存在且比所有依赖更新时复用。"""
        if self.config.force_rebuild:
            return False
        artifact = Path(artifact_path)
        if not artifact.is_file() or artifact.stat().st_size == 0:
            return False
        dependency_paths = [Path(item) for item in dependencies]
        if any(not item.exists() for item in dependency_paths):
            return False
        return not dependency_paths or artifact.stat().st_mtime >= max(
            item.stat().st_mtime for item in dependency_paths
        )

    def _load_records_artifact(self, path: str, label: str) -> List[Dict[str, Any]]:
        logger.info(f"✓ 复用{label}: {path}")
        records = self.CSVDataLoader.load_json(path)
        # Backfill identities when reusing checkpoints produced by an older
        # version, so equal job titles are never collapsed into one graph node.
        ensure_identity = getattr(self.DataCleaner, "ensure_job_identity", None)
        if callable(ensure_identity):
            for record in records:
                had_identity = bool(record.get("job_key") and record.get("job_id"))
                ensure_identity(record)
                if not had_identity and record.get("job_key"):
                    self._artifact_identity_backfilled = True
        return records

    @staticmethod
    def _iter_json_array(path: str) -> Iterator[Any]:
        """Incrementally decode a top-level JSON array with the stdlib only."""
        decoder = json.JSONDecoder()
        with open(path, "r", encoding="utf-8") as stream:
            buffer = ""
            position = 0
            eof = False

            def read_more() -> bool:
                nonlocal buffer, position, eof
                if eof:
                    return False
                chunk = stream.read(1024 * 1024)
                if not chunk:
                    eof = True
                    return False
                # Compact only once per input chunk.  Slicing after every JSON
                # object makes large checkpoints quadratic to replay.
                if position:
                    buffer = buffer[position:]
                    position = 0
                buffer += chunk
                return True

            def skip_whitespace() -> bool:
                nonlocal position
                while True:
                    while position < len(buffer) and buffer[position].isspace():
                        position += 1
                    if position < len(buffer):
                        return True
                    if not read_more():
                        return False

            if not skip_whitespace() or buffer[position] != "[":
                raise ValueError(f"JSON顶层必须是数组: {path}")
            position += 1
            first = True

            while True:
                if not skip_whitespace():
                    raise ValueError(f"JSON数组为空或不完整: {path}")
                if buffer[position] == "]":
                    return

                if not first:
                    if buffer[position] != ",":
                        raise ValueError(f"JSON数组元素之间缺少逗号: {path}")
                    position += 1
                    if not skip_whitespace() or buffer[position] == "]":
                        raise ValueError(f"JSON数组存在尾随逗号或未完整写入: {path}")

                while True:
                    try:
                        value, end = decoder.raw_decode(buffer, position)
                    except json.JSONDecodeError as exc:
                        if not read_more():
                            raise ValueError(f"JSON数组损坏或未完整写入: {path}") from exc
                    else:
                        position = end
                        first = False
                        yield value
                        break

    def _iter_triples_artifact(self, path: str) -> Iterator[Any]:
        """Stream Triple objects from a saved extraction checkpoint."""
        for row in self._iter_json_array(path):
            if not isinstance(row, dict):
                raise ValueError(f"三元组记录必须是对象: {str(row)[:100]}")
            yield self.Triple(**row)
    
    def step1_data_cleaning(self, raw_records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        步骤1：数据清洗
        
        Args:
            raw_records: 原始记录列表
            
        Returns:
            List[Dict]: 清洗后的记录列表
        """
        if self.config.skip_cleaning:
            logger.info("跳过数据清洗步骤")
            return raw_records
        
        self.timer.start("步骤1: 数据清洗")
        self.state.current_step = "data_cleaning"
        
        # 配置清洗器
        cleaning_config = self.CleaningConfig(
            parse_salary=True,
            parse_experience=True,
            normalize_education=True,
            standardize_dates=True,
            remove_duplicates=True,
            extract_skills_from_desc=True,
        )
        cleaner = self.DataCleaner(cleaning_config)
        
        # 执行清洗
        cleaned_records = cleaner.clean_batch(raw_records)
        
        # 保存清洗结果
        output_path = self.config.cleaned_data_path
        self.CSVDataLoader.save_to_json(cleaned_records, output_path)

        # 更新状态
        self.state.cleaned_records = len(cleaned_records)
        
        # 打印统计
        cleaner.print_stats()
        
        self.timer.stop()
        self._mark_step_completed("data_cleaning")
        return cleaned_records
    
    def step2_entity_mapping(self, cleaned_records: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
        """
        步骤2：实体映射
        
        Args:
            cleaned_records: 清洗后的记录
            
        Returns:
            List[Dict]: 实体映射后的记录
        """
        if self.config.skip_mapping:
            logger.info("跳过实体映射步骤")
            return cleaned_records
        
        self.timer.start("步骤2: 实体映射")
        self.state.current_step = "entity_mapping"
        
        # Reuse one mapper across streaming batches. Model/index startup is
        # relatively expensive and its cache makes repeated skills essentially
        # free after the first batch.
        if self.mapper is None:
            self.mapper = self.EntityMapper()
        mapper = self.mapper
        mapped_before = int(mapper.get_stats().get("total_entities", 0))
        
        # 对每条记录的技能进行映射
        # Map in place to avoid holding a second copy of hundreds of thousands
        # of description-heavy records.
        mapped_records = cleaned_records
        skill_cache: Dict[str, str] = {}
        education_cache: Dict[str, str] = {}
        keyword_cache: Dict[str, List[str]] = {}
        skill_extractor = self.DataCleaner(self.CleaningConfig()).extract_skills_from_text

        for mapped_record in mapped_records:
            self.DataCleaner.ensure_job_identity(mapped_record)
            if not mapped_record.get("skills") and mapped_record.get("job_desc"):
                mapped_record["skills"] = skill_extractor(mapped_record["job_desc"])
            
            # 映射技能
            if "skills" in mapped_record and mapped_record["skills"]:
                original_skills = mapped_record["skills"]
                if isinstance(original_skills, str):
                    original_skills = [s.strip() for s in original_skills.split(",")]
                
                mapped_skills = []
                for skill in original_skills:
                    if skill not in skill_cache:
                        skill_cache[skill] = mapper.map_skill(skill)
                    mapped_skills.append(skill_cache[skill])
                mapped_skills = list(dict.fromkeys(mapped_skills))
                mapped_record["skills"] = mapped_skills
            
            # 映射学历
            if "edu_require" in mapped_record:
                original = mapped_record["edu_require"]
                if original is not None:
                    if original not in education_cache:
                        education_cache[original] = mapper.map_education(original)
                    mapped_record["edu_require"] = education_cache[original]
            
            # 映射AI关键词
            if "ai_keyword" in mapped_record:
                original = mapped_record["ai_keyword"]
                if original is not None:
                    if original not in keyword_cache:
                        keyword_cache[original] = mapper.map_keywords_batch(original)
                    mapped_keywords = keyword_cache[original]
                    mapped_record["ai_keywords"] = list(mapped_keywords)
                    # Keep the singular field for compatibility with older
                    # consumers while newer node/relation code uses the list.
                    mapped_record["ai_keyword"] = (
                        mapped_keywords[0] if mapped_keywords else None
                    )

        if self.config.save_intermediate_artifacts:
            self.CSVDataLoader.save_to_json(mapped_records, self.config.mapped_data_path)
        else:
            logger.info("跳过映射中间产物（可用 --save-intermediate 开启）")
        
        # 更新状态
        mapped_after = int(mapper.get_stats().get("total_entities", 0))
        self.state.mapped_entities += max(0, mapped_after - mapped_before)
        
        # 打印统计
        mapper.print_stats()
        
        self.timer.stop()
        self._mark_step_completed("entity_mapping")
        return mapped_records
    
    def step3_relation_extraction(self, mapped_records: List[Dict[str, Any]]) -> Iterable[Any]:
        """
        步骤3：关系抽取
        
        Args:
            mapped_records: 映射后的记录
            
        Returns:
            List: 三元组列表
        """
        if self.config.skip_extraction:
            logger.info("跳过关系抽取步骤")
            return []
        
        self.timer.start("步骤3: 关系抽取")
        self.state.current_step = "relation_extraction"
        
        # 初始化抽取器
        # Node construction is handled by step 4.  Avoid retaining a second
        # copy of every description-heavy Job entity during triple extraction.
        extractor = self.RelationExtractor(
            track_entities=False,
            # Cleaned postings have stable job_key identities and their skill/
            # keyword lists are already deduplicated.  Avoid a multi-million-
            # entry in-memory index; Neo4j MERGE remains idempotent on reruns.
            deduplicate=False,
        )
        
        if not self.config.save_intermediate_artifacts:
            logger.info("流式抽取三元组，不写入大型中间文件")
            self.timer.stop()

            def stream_triples():
                triple_count = 0
                try:
                    for triple in extractor.iter_batch(mapped_records):
                        triple_count += 1
                        yield triple
                finally:
                    # A streaming result can be consumed directly by callers
                    # (without step 5), so its public state must be complete at
                    # the point iteration finishes.  The marker tells step 5
                    # not to count the same stream a second time.
                    self.state.extracted_triples += triple_count
                    self._precounted_triples += triple_count
                    self._mark_step_completed("relation_extraction")
                    extractor.print_stats()

            return stream_triples()

        # Optional checkpoint mode streams extraction directly to disk.
        output_path = self.config.triples_path
        Path(output_path).parent.mkdir(parents=True, exist_ok=True)
        temp_path = f"{output_path}.tmp"
        triple_count = 0
        try:
            with open(temp_path, 'w', encoding='utf-8') as f:
                f.write("[")
                first = True
                for triple in extractor.iter_batch(mapped_records):
                    if not triple.is_valid():
                        continue
                    if not first:
                        f.write(",")
                    json.dump(triple.to_dict(), f, ensure_ascii=False, separators=(",", ":"))
                    first = False
                    triple_count += 1
                f.write("]")
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp_path, output_path)
        except Exception:
            if os.path.exists(temp_path):
                os.unlink(temp_path)
            raise

        self.state.extracted_triples = triple_count
        self._precounted_triples = triple_count
        
        # 打印统计
        extractor.print_stats()
        
        self.timer.stop()
        self._mark_step_completed("relation_extraction")
        return self._iter_triples_artifact(output_path)
    
    def step4_build_nodes(self, mapped_records: List[Dict[str, Any]]):
        """
        步骤4：构建节点
        
        Args:
            mapped_records: 映射后的记录
        """
        if self.config.skip_nodes:
            logger.info("跳过节点构建步骤")
            return
        
        self.timer.start("步骤4: 构建节点")
        self.state.current_step = "build_nodes"
        
        # 从记录提取实体
        entity_dict = self.EntityDataConverter.from_cleaned_records(
            mapped_records,
            include_job_descriptions=self.config.include_job_descriptions,
        )
        
        logger.info("实体统计:")
        for label, entities in entity_dict.items():
            logger.info(f"  {label}: {len(entities)} 个")
        
        # 初始化节点构建器
        if self.node_builder is None:
            self.node_builder = self.NodeBuilder(self.connector)
        
        # 构建节点
        stats = self.node_builder.build_and_execute(
            entity_dict, 
            batch_size=self.config.node_batch_size
        )
        
        # 更新状态
        self.state.nodes_created += stats.nodes_created
        
        # 打印统计
        self.node_builder.print_stats()

        if stats.errors:
            raise RuntimeError(
                f"节点写入存在 {stats.errors} 个错误；请检查上方批次错误详情"
            )
        
        self.timer.stop()
        self._mark_step_completed("build_nodes")
    
    def step5_build_relations(self, triples: Iterable[Any]):
        """
        步骤5：构建关系
        
        Args:
            triples: 三元组列表
        """
        if self.config.skip_relations:
            logger.info("跳过关系写入，仍消费抽取流以完成验证")
            triple_count = sum(1 for _ in triples)
            if self._precounted_triples:
                self._precounted_triples = 0
            else:
                self.state.extracted_triples += triple_count
            self._mark_step_completed("build_relations")
            return
        
        self.timer.start("步骤5: 构建关系")
        self.state.current_step = "build_relations"
        
        # 初始化关系构建器
        if self.relation_builder is None:
            self.relation_builder = self.RelationBuilder(self.connector)
        
        # 构建关系
        stats = self.relation_builder.build_relations(
            triples,
            batch_size=self.config.relation_batch_size
        )
        
        # 更新状态
        if self._precounted_triples:
            self._precounted_triples = 0
        else:
            self.state.extracted_triples += stats.total_input_triples
        self.state.relations_created += stats.relations_created
        
        # 打印统计
        self.relation_builder.print_stats()

        if stats.errors:
            raise RuntimeError(
                f"关系写入存在 {stats.errors} 个错误；请检查缺失端点或批次错误"
            )
        
        self.timer.stop()
        self._mark_step_completed("build_relations")
    
    def step6_verify(self) -> Dict[str, Any]:
        """
        步骤6：验证图谱构建结果
        
        Returns:
            Dict: 验证结果
        """
        self.timer.start("步骤6: 验证图谱")
        self.state.current_step = "verification"
        
        # 获取图谱统计
        stats = self.connector.get_graph_stats()
        
        logger.info("图谱验证结果:")
        logger.info(f"  总节点数: {stats.total_nodes}")
        logger.info(f"  总关系数: {stats.total_relations}")
        logger.info(f"  节点标签分布: {stats.node_labels}")
        logger.info(f"  关系类型分布: {stats.relation_types}")
        
        # 检查完整性
        is_valid = stats.total_nodes > 0 and stats.total_relations > 0
        
        if is_valid:
            logger.info("✓ 图谱构建验证通过")
        else:
            logger.error("图谱验证失败：数据库中没有可用的节点或关系")
        
        self.timer.stop()
        
        verification = {
            "valid": is_valid,
            "stats": stats.to_dict(),
        }
        if not is_valid:
            raise RuntimeError("图谱验证失败：节点数和关系数必须都大于 0")
        self._mark_step_completed("verification")
        return verification

    def _process_record_batch(self, records: List[Dict[str, Any]]):
        mapped = self.step2_entity_mapping(records)
        if not self.config.dry_run:
            self.step4_build_nodes(mapped)
        triples = self.step3_relation_extraction(mapped)
        if self.config.dry_run:
            triple_count = sum(1 for _ in triples)
            if self._precounted_triples:
                self._precounted_triples = 0
            else:
                self.state.extracted_triples += triple_count
        else:
            self.step5_build_relations(triples)

    def _build_from_cleaned_stream(self, artifact_path: str):
        """分块处理已清洗产物，使峰值内存不随数据总量增长。"""
        batch_size = max(1, int(self.config.processing_batch_size))
        batch: List[Dict[str, Any]] = []
        total = 0
        identities_backfilled = 0
        ensure_identity = getattr(self.DataCleaner, "ensure_job_identity", None)

        for row in self._iter_json_array(artifact_path):
            if not isinstance(row, dict):
                raise ValueError(f"清洗记录必须是对象: {str(row)[:100]}")
            # Older cleaning checkpoints do not contain the stable posting
            # identity introduced later.  Upgrade them while streaming so
            # jobs with the same title cannot collapse into one Neo4j node.
            if callable(ensure_identity):
                had_identity = bool(row.get("job_key") and row.get("job_id"))
                ensure_identity(row)
                if not had_identity and row.get("job_key"):
                    identities_backfilled += 1
            batch.append(row)
            total += 1
            if len(batch) >= batch_size:
                self._process_record_batch(batch)
                batch = []
                gc.collect()
        if batch:
            self._process_record_batch(batch)

        self.state.total_records = total
        self.state.cleaned_records = total
        self._mark_step_completed("data_cleaning")
        if identities_backfilled:
            logger.info(
                "✓ 已为旧版清洗产物补全 %s 条稳定岗位标识",
                identities_backfilled,
            )
        logger.info(f"✓ 分块处理完成: {total} 条记录")

    def _build_from_raw_files(self, csv_files: List[Path]):
        """Stream, clean, and import source files with bounded memory."""
        batch_size = max(1, int(self.config.processing_batch_size))
        cleaning_config = self.CleaningConfig(
            parse_salary=True,
            parse_experience=True,
            normalize_education=True,
            standardize_dates=True,
            remove_duplicates=True,
            extract_skills_from_desc=True,
        )
        total_raw = 0
        total_cleaned = 0
        for csv_file in csv_files:
            logger.info("流式加载文件: %s", csv_file)
            raw_rows = self.CSVDataLoader.iter_csv(str(csv_file))
            cleaner = None
            if self.config.skip_cleaning:
                records = raw_rows
            else:
                cleaner = self.DataCleaner(cleaning_config)
                records = cleaner.iter_clean(raw_rows)

            batch: List[Dict[str, Any]] = []
            file_output_count = 0
            for record in records:
                if self.config.skip_cleaning:
                    total_raw += 1
                file_output_count += 1
                batch.append(record)
                if len(batch) >= batch_size:
                    self._process_record_batch(batch)
                    batch = []
            if batch:
                self._process_record_batch(batch)

            if cleaner is not None:
                cleaning_stats = cleaner.get_stats()
                total_raw += int(cleaning_stats.get("total_records", 0))
                cleaner.print_stats()
            total_cleaned += file_output_count
            logger.info(
                "✓ 文件处理完成: %s (%s → %s 条)",
                csv_file.name,
                (cleaner.get_stats().get("total_records", 0)
                 if cleaner is not None else file_output_count),
                file_output_count,
            )
            gc.collect()

        self.state.total_records = total_raw
        self.state.cleaned_records = total_cleaned
        self._mark_step_completed("data_cleaning")
        logger.info(f"✓ 按文件流式处理完成: {total_raw} → {total_cleaned} 条")

    def _finish_successful_build(self) -> bool:
        """统一保存完成状态并输出摘要。"""
        self.state.finished_at = datetime.now().isoformat()
        self.state.current_step = "completed"
        self.state.save(os.path.join(self.config.output_dir, "build_state.json"))
        self._print_build_summary()
        logger.info("")
        logger.info("╔══════════════════════════════════════════════════╗")
        if self.config.dry_run:
            logger.info("║      ✓ 模拟运行完成，未修改 Neo4j                ║")
        else:
            logger.info("║      🎉 知识图谱构建完成！                       ║")
        logger.info("╚══════════════════════════════════════════════════╝")
        return True
    
    def run_build(self) -> bool:
        """
        执行完整的图谱构建流程
        
        Returns:
            bool: 是否构建成功
        """
        self.state.started_at = datetime.now().isoformat()
        
        logger.info("")
        logger.info("╔══════════════════════════════════════════════════╗")
        logger.info("║      AI招聘知识图谱构建流程启动                   ║")
        logger.info("╚══════════════════════════════════════════════════╝")
        logger.info("")
        logger.info(f"构建配置: {json.dumps(self.config.to_dict(), indent=2, ensure_ascii=False)}")
        logger.info("")
        
        try:
            # 加载模块
            if not self._load_modules():
                raise RuntimeError("模块加载失败")
            
            # 初始化数据库连接
            if not self.config.dry_run:
                if not self._init_neo4j_connection():
                    raise RuntimeError("Neo4j连接失败")

                # 创建索引
                if self.config.create_indexes:
                    logger.info("创建数据库索引...")
                    index_result = self.connector.create_indexes()
                    if not index_result.success:
                        raise RuntimeError(
                            f"创建数据库索引失败: {index_result.error or '未知错误'}"
                        )
            else:
                logger.info("模拟运行：不连接或修改Neo4j")
            
            # 步骤1：加载/清洗数据（自动复用已完成的检查点）
            csv_files = self._source_csv_files()
            if not csv_files:
                raise FileNotFoundError(f"在 {self.config.data_dir} 中未找到CSV文件")
            if not self.config.save_intermediate_artifacts:
                if self._can_reuse(self.config.cleaned_data_path, csv_files):
                    logger.info(f"✓ 流式复用清洗数据: {self.config.cleaned_data_path}")
                    self._build_from_cleaned_stream(self.config.cleaned_data_path)
                else:
                    logger.info("未找到可复用的清洗产物，按CSV文件分批导入")
                    self._build_from_raw_files(csv_files)
                if not self.config.dry_run:
                    self.step6_verify()
                return self._finish_successful_build()

            if self._can_reuse(self.config.cleaned_data_path, csv_files):
                cleaned_records = self._load_records_artifact(
                    self.config.cleaned_data_path, "清洗数据"
                )
                self.state.total_records = len(cleaned_records)
                self.state.cleaned_records = len(cleaned_records)
                self._mark_step_completed("data_cleaning")
            else:
                raw_records = self._load_csv_files()
                if not raw_records:
                    raise ValueError("未加载到任何数据")
                cleaned_records = self.step1_data_cleaning(raw_records)
                del raw_records
                gc.collect()
            
            # 步骤2：实体映射
            if (self.config.save_intermediate_artifacts and
                    self._can_reuse(self.config.mapped_data_path, [self.config.cleaned_data_path])):
                mapped_records = self._load_records_artifact(
                    self.config.mapped_data_path, "映射数据"
                )
                self._mark_step_completed("entity_mapping")
            else:
                mapped_records = self.step2_entity_mapping(cleaned_records)
            
            # 步骤3：先构建节点，避免节点转换和海量三元组同时占用内存
            if not self.config.dry_run:
                self.step4_build_nodes(mapped_records)

            # 步骤4：关系抽取（支持复用检查点）
            if (self.config.save_intermediate_artifacts and
                    not self._artifact_identity_backfilled and
                    self._can_reuse(self.config.triples_path, [self.config.mapped_data_path])):
                logger.info(f"✓ 流式复用三元组: {self.config.triples_path}")
                triples = self._iter_triples_artifact(self.config.triples_path)
                self._mark_step_completed("relation_extraction")
                if self.config.dry_run:
                    self.state.extracted_triples = sum(1 for _ in triples)
                    triples = iter(())
            else:
                triples = self.step3_relation_extraction(mapped_records)

            del mapped_records
            if "cleaned_records" in locals():
                del cleaned_records
            gc.collect()

            if not self.config.dry_run:
                # 步骤5：构建关系
                self.step5_build_relations(triples)

                # 步骤6：验证
                self.step6_verify()
            
            return self._finish_successful_build()
            
        except Exception as e:
            logger.error(f"构建过程出错: {e}")
            logger.error(traceback.format_exc())
            
            self.state.steps_failed.append(self.state.current_step)
            self.state.errors.append({
                "step": self.state.current_step,
                "error": str(e),
                "traceback": traceback.format_exc(),
            })

            try:
                self.state.finished_at = datetime.now().isoformat()
                self.state.save(os.path.join(self.config.output_dir, "build_state.json"))
            except Exception as state_error:
                logger.warning(f"保存失败状态时出错: {state_error}")

            return False
        finally:
            # Build-mode connections are not reused by the API service. Always
            # release the driver, including on authentication/query failures.
            if self.connector is not None:
                try:
                    self.connector.disconnect()
                except Exception:
                    logger.exception("关闭 Neo4j 连接时出错")
    
    def _print_build_summary(self):
        """打印构建汇总"""
        print("\n")
        print("╔══════════════════════════════════════════════════╗")
        print("║              📊 构建结果汇总                      ║")
        print("╠══════════════════════════════════════════════════╣")
        print(f"║  原始记录数:     {self.state.total_records:>8}                ║")
        print(f"║  清洗后记录:     {self.state.cleaned_records:>8}                ║")
        print(f"║  抽取三元组:     {self.state.extracted_triples:>8}                ║")
        print(f"║  创建节点数:     {self.state.nodes_created:>8}                ║")
        print(f"║  创建关系数:     {self.state.relations_created:>8}                ║")
        print("╠══════════════════════════════════════════════════╣")
        print(self.timer.summary())
        print("╚══════════════════════════════════════════════════╝")
    
    def run_serve(self):
        """启动API服务"""
        logger.info("")
        logger.info("╔══════════════════════════════════════════════════╗")
        logger.info("║      启动API服务...                              ║")
        logger.info("╚══════════════════════════════════════════════════╝")
        
        import uvicorn

        # The API is imported by Uvicorn in-process (or by worker processes),
        # so pass the effective CLI/file configuration through its documented
        # environment interface instead of falling back to default credentials.
        os.environ["NEO4J_URI"] = self.config.neo4j_uri
        os.environ["NEO4J_USERNAME"] = self.config.neo4j_username
        os.environ["NEO4J_PASSWORD"] = self.config.neo4j_password
        os.environ["NEO4J_DATABASE"] = self.config.neo4j_database
        
        logger.info(f"API服务地址: http://{self.config.api_host}:{self.config.api_port}")
        logger.info(f"API文档: http://{self.config.api_host}:{self.config.api_port}/docs")
        
        workers = self.config.api_workers
        if self.config.api_reload and workers != 1:
            logger.warning("热重载模式仅使用 1 个 worker")
            workers = 1

        uvicorn.run(
            "api.app:app",
            host=self.config.api_host,
            port=self.config.api_port,
            reload=self.config.api_reload,
            workers=workers,
            log_level="info",
        )


# ==================== 命令行参数解析 ====================

def parse_args() -> argparse.Namespace:
    """解析命令行参数"""
    parser = argparse.ArgumentParser(
        description="AI招聘知识图谱构建与服务平台",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
使用示例:
  # 完整构建并启动服务
  python main.py --mode all --data-dir ./data --password neo4j123
  
  # 仅构建图谱
  python main.py --mode build --data-dir ./data
  
  # 仅启动API服务
  python main.py --mode serve --port 8080
  
  # 使用配置文件
  python main.py --config config.json
        """
    )
    
    # 模式选择
    parser.add_argument(
        "--mode", "-m",
        type=str,
        choices=["all", "build", "serve", "clean", "import", "resume"],
        default=None,
        help="运行模式: all=完整流程, build=仅构建, serve=仅服务"
    )
    
    # 配置文件
    parser.add_argument(
        "--config", "-c",
        type=str,
        help="配置文件路径(JSON格式)"
    )
    
    # Neo4j配置
    parser.add_argument("--uri", type=str, default=None, help="Neo4j URI")
    parser.add_argument("--username", "-u", type=str, default=None, help="Neo4j用户名")
    parser.add_argument("--password", "-p", type=str, default=None, help="Neo4j密码")
    parser.add_argument("--database", "-d", type=str, default=None, help="数据库名称")
    
    # 数据路径
    parser.add_argument("--data-dir", type=str, default=None, help="CSV数据目录")
    parser.add_argument("--output-dir", type=str, default=None, help="输出目录")
    
    # API服务配置
    parser.add_argument("--host", type=str, default=None, help="API服务主机")
    parser.add_argument("--port", type=int, default=None, help="API服务端口")
    parser.add_argument("--workers", type=int, default=None, help="API工作进程数")
    parser.add_argument("--reload", action="store_true", default=None, help="开启热重载")
    
    # 构建选项
    parser.add_argument("--clear-db", action="store_true", default=None, help="构建前清空数据库")
    parser.add_argument("--skip-cleaning", action="store_true", default=None, help="跳过数据清洗")
    parser.add_argument("--skip-mapping", action="store_true", default=None, help="跳过实体映射")
    parser.add_argument("--skip-extraction", action="store_true", default=None, help="跳过关系抽取")
    parser.add_argument("--skip-nodes", action="store_true", default=None, help="跳过节点构建")
    parser.add_argument("--skip-relations", action="store_true", default=None, help="跳过关系构建")
    
    # 其他
    parser.add_argument("--verbose", "-v", action="store_true", default=None, help="详细日志输出")
    parser.add_argument("--dry-run", action="store_true", default=None, help="模拟运行（不实际操作数据库）")
    parser.add_argument("--force-rebuild", action="store_true", default=None, help="忽略已有中间产物")
    parser.add_argument("--save-intermediate", action="store_true", default=None, help="保存映射和三元组检查点（需要较大磁盘空间）")
    parser.add_argument("--include-job-descriptions", action="store_true", default=None, help="将完整职位描述写入Neo4j")
    parser.add_argument("--processing-batch-size", type=int, default=None, help="流式处理每批记录数")
    
    return parser.parse_args()


def load_config_from_file(filepath: str) -> Dict[str, Any]:
    """从文件加载配置"""
    with open(filepath, 'r', encoding='utf-8') as f:
        config = json.load(f)
    if not isinstance(config, dict):
        raise ValueError("配置文件顶层必须是 JSON 对象")
    return config


def _validate_build_config(config: BuildConfig) -> BuildConfig:
    """Fail early with actionable errors for values loaded from JSON."""
    positive_integer_fields = (
        "node_batch_size",
        "relation_batch_size",
        "processing_batch_size",
        "api_workers",
    )
    for field_name in positive_integer_fields:
        value = getattr(config, field_name)
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"{field_name} 必须是大于 0 的整数")

    if (
        isinstance(config.api_port, bool)
        or not isinstance(config.api_port, int)
        or not 1 <= config.api_port <= 65535
    ):
        raise ValueError("api_port 必须是 1 到 65535 之间的整数")

    for field_name in (
        "neo4j_uri",
        "neo4j_username",
        "neo4j_database",
        "data_dir",
        "output_dir",
        "cleaned_data_path",
        "mapped_data_path",
        "triples_path",
        "cypher_path",
        "csv_pattern",
        "api_host",
    ):
        value = getattr(config, field_name)
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"{field_name} 不能为空")
        setattr(config, field_name, value.strip())

    if not isinstance(config.neo4j_password, str):
        raise ValueError("neo4j_password 必须是字符串")

    for field_name in (
        "skip_cleaning",
        "skip_mapping",
        "skip_extraction",
        "skip_nodes",
        "skip_relations",
        "api_reload",
        "clear_database",
        "create_indexes",
        "verbose",
        "dry_run",
        "force_rebuild",
        "save_intermediate_artifacts",
        "include_job_descriptions",
    ):
        if not isinstance(getattr(config, field_name), bool):
            raise ValueError(f"{field_name} 必须是布尔值")

    return config


def create_config_from_args(args: argparse.Namespace) -> BuildConfig:
    """从环境、配置文件和命令行创建配置（后者优先）。"""
    config = BuildConfig()
    # Container deployments pass database settings through the environment.
    # Seed defaults here so ``run_serve`` does not overwrite a valid Compose
    # configuration with localhost/empty-password values.
    for environment_name, field_name in {
        "NEO4J_URI": "neo4j_uri",
        "NEO4J_USERNAME": "neo4j_username",
        "NEO4J_PASSWORD": "neo4j_password",
        "NEO4J_DATABASE": "neo4j_database",
    }.items():
        if environment_name in os.environ:
            setattr(config, field_name, os.environ[environment_name])
    file_config: Dict[str, Any] = {}
    config_path = getattr(args, "config", None)
    
    # 如果指定了配置文件，从文件加载
    if config_path:
        file_config = load_config_from_file(config_path)
        known_fields = set(BuildConfig.__dataclass_fields__)
        unknown_fields = sorted(set(file_config) - known_fields)
        if unknown_fields:
            logger.warning("忽略未知配置项: %s", ", ".join(unknown_fields))
        for key, value in file_config.items():
            if hasattr(config, key):
                setattr(config, key, value)
    
    # 命令行参数覆盖
    for attr in [
        "uri", "username", "password", "database",
        "data_dir", "output_dir", "host", "port", "workers",
        "reload", "clear_db", "skip_cleaning", "skip_mapping",
        "skip_extraction", "skip_nodes", "skip_relations",
        "verbose", "dry_run", "force_rebuild", "save_intermediate",
        "include_job_descriptions", "processing_batch_size"
    ]:
        if hasattr(args, attr) and getattr(args, attr) is not None:
            arg_value = getattr(args, attr)
            config_attr = attr
            
            # 映射属性名
            attr_map = {
                "uri": "neo4j_uri",
                "username": "neo4j_username",
                "password": "neo4j_password",
                "database": "neo4j_database",
                "clear_db": "clear_database",
                "reload": "api_reload",
                "host": "api_host",
                "port": "api_port",
                "workers": "api_workers",
                "save_intermediate": "save_intermediate_artifacts",
            }
            config_attr = attr_map.get(attr, attr)
            
            if hasattr(config, config_attr):
                setattr(config, config_attr, arg_value)

    # Keep generated artifacts together when callers select another output root.
    cli_output_dir = getattr(args, "output_dir", None)
    output_dir_from_file = "output_dir" in file_config
    if cli_output_dir is not None or output_dir_from_file:
        if not isinstance(config.output_dir, str) or not config.output_dir.strip():
            raise ValueError("output_dir 不能为空")
        config.output_dir = config.output_dir.strip()
        output_root = Path(config.output_dir)
        derived_paths = {
            "cleaned_data_path": output_root / "cleaned_data.json",
            "mapped_data_path": output_root / "mapped_data.json",
            "triples_path": output_root / "triples.json",
            "cypher_path": output_root / "cypher_scripts",
        }
        for field_name, path in derived_paths.items():
            # A CLI output root has highest precedence and redirects every
            # artifact. A file-level output root only fills paths that were not
            # explicitly customized in that same file.
            if cli_output_dir is not None or field_name not in file_config:
                setattr(config, field_name, str(path))
    
    return _validate_build_config(config)


# ==================== 主函数 ====================

def main():
    """主函数"""
    # 解析参数
    args = parse_args()
    
    # 创建配置
    config = create_config_from_args(args)

    configure_logging(config.verbose)
    
    # 打印横幅
    print_banner()
    
    # 创建构建器
    builder = KnowledgeGraphBuilder(config)
    
    # 根据模式执行
    mode = BuildMode(args.mode or BuildMode.ALL.value)
    
    if mode == BuildMode.SERVE:
        # 仅启动服务
        builder.run_serve()
    
    elif mode in (BuildMode.BUILD, BuildMode.RESUME, BuildMode.IMPORT):
        # 仅构建图谱
        success = builder.run_build()
        if not success:
            logger.error("图谱构建失败")
            sys.exit(1)
    
    elif mode == BuildMode.CLEAN:
        # 仅数据清洗
        builder._load_modules()
        raw_records = builder._load_csv_files()
        cleaned = builder.step1_data_cleaning(raw_records)
        logger.info(f"清洗完成: {len(cleaned)} 条记录")
    
    elif mode == BuildMode.ALL:
        # 完整流程：构建 + 启动服务
        success = builder.run_build()
        
        if success:
            logger.info("构建完成，正在启动API服务...")
            time.sleep(2)  # 短暂延迟
            builder.run_serve()
        else:
            logger.error("图谱构建失败，不启动服务")
            sys.exit(1)
    
    else:
        logger.error(f"未知模式: {mode}")
        sys.exit(1)


def print_banner():
    """打印启动横幅"""
    banner = r"""
    ╔══════════════════════════════════════════════════════════╗
    ║                                                          ║
    ║     🤖 AI招聘知识图谱构建与服务平台 v1.0.0              ║
    ║     Knowledge Graph for AI Recruitment                   ║
    ║                                                          ║
    ║     2020-2026年人工智能岗位能力知识图谱                  ║
    ║                                                          ║
    ╚══════════════════════════════════════════════════════════╝
    """
    print(banner)


# ==================== 程序入口 ====================

if __name__ == "__main__":
    main()
