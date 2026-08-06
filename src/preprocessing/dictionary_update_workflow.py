#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""规则挖掘字典候选，DeepSeek语义审核，经可追溯批准后输出版本化字典。"""

from __future__ import annotations

import argparse
import csv
import hashlib
import heapq
import json
import re
import sqlite3
import tempfile
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional, Sequence, Set, Tuple

try:
    from ..common.data_isolation import assert_allowed_path
    from ..common.deepseek_client import DeepSeekConfig, DeepSeekJsonClient, run_cached_tasks
    from ..common.dictionary_paths import dictionary_paths
except ImportError:
    import sys
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
    from common.data_isolation import assert_allowed_path
    from common.deepseek_client import DeepSeekConfig, DeepSeekJsonClient, run_cached_tasks
    from common.dictionary_paths import dictionary_paths


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_INPUT = ROOT / "data" / "processed" / "cross_year_2020_2026" / "normalized_jds_2020_2026.jsonl"
DEFAULT_OUTPUT_DIR = ROOT / "outputs" / "cross_year_2020_2026" / "dictionary_update"
DEFAULT_CONFIG = ROOT / "config" / "llm.deepseek.json"
PRODUCTION_DICTIONARIES = dictionary_paths("production")
SKILL_DICT = PRODUCTION_DICTIONARIES["skill"]
POSITION_DICT = PRODUCTION_DICTIONARIES["position"]
RESPONSIBILITY_DICT = PRODUCTION_DICTIONARIES["responsibility"]
SCENARIO_DICT = PRODUCTION_DICTIONARIES["scenario"]


SYSTEM_PROMPT = """你是招聘能力词典审核助手。输入是程序从多条JD中挖出的候选词和原文证据。
你只能依据证据判断候选是新词、已有词别名、噪声还是继续观察，不得创造证据中没有的词。
技能类别和技术层必须优先复用给定可选值。岗位候选要排除职级、部门、福利、地点、编号和公司名。
输出单个JSON对象，不输出Markdown。"""

TOKEN_RE = re.compile(r"(?<![A-Za-z0-9])([A-Za-z][A-Za-z0-9+#._/\-]{1,31})(?![A-Za-z0-9])")
SENTENCE_SPLIT_RE = re.compile(r"[。！？!?；;\r\n]+")
LIST_SPLIT_RE = re.compile(r"\s*(?:、|，|,|/|以及|及其|和|或)\s*")
RESPONSIBILITY_CUE_RE = re.compile(
    r"(?:^|[：:，,\s])(?:负责|参与|承担|主导|协助|推动|开展|完成|制定|建设|搭建|开发|设计|维护|优化|管理|分析|实施|交付)"
    r"([^。！？!?；;\r\n，,]{2,36})"
)
SCENARIO_PATTERNS = (
    re.compile(r"(?:面向|针对)([\u4e00-\u9fffA-Za-z0-9+#._/\-]{2,18}?)(?:行业|领域|场景|业务)"),
    re.compile(r"(?:应用于|落地于)([\u4e00-\u9fffA-Za-z0-9+#._/\-]{2,18}?)(?:行业|领域|场景|业务)"),
    re.compile(r"在([\u4e00-\u9fffA-Za-z0-9+#._/\-]{2,18}?)(?:行业|领域|场景|业务)(?:中|内)"),
)
SKILL_CUE_RE = re.compile(
    r"(?:熟悉|掌握|精通|使用|运用|应用|具备|了解|熟练使用|熟练掌握)"
    r"([^。！？!?；;\r\n]{2,60})"
)
STOPWORDS = {
    "and", "or", "the", "with", "for", "from", "this", "that", "have", "will", "job", "work",
    "good", "strong", "plus", "office", "word", "excel", "ppt", "www", "http", "https", "com",
    "hr", "jd", "id", "no", "to", "of", "in", "on", "at", "is", "are", "be", "as", "by",
    "ai", "it", "app", "api", "pc", "web", "server",
    "nbsp", "power", "base", "data", "project", "engineering", "learning", "visual",
    "design", "experience", "team", "review", "system", "skills", "code", "service",
    "model", "core", "management", "development", "business", "knowledge", "related",
    "open", "years", "support", "requirements", "owner", "degree", "english",
}
LATIN_BUSINESS_NOISE = {
    "kpi", "roi", "tob", "b2b", "bd", "gmv", "kol", "offer", "oem", "hrbp", "cet4",
    "cet-6", "pr", "top", "nice", "communication", "responsibilities",
}
LOWERCASE_TECH_TERMS = {
    "spring", "prompt", "sklearn", "paddlepaddle", "dify", "matplotlib", "cmake",
    "zabbix", "jquery", "cadence", "ffmpeg", "ubuntu", "gazebo", "websocket",
    "rocketmq", "scipy", "kaggle", "openai", "gitlab", "jetson", "numpy", "pandas",
}
DOMAIN_TOKEN_RE = re.compile(r"^[A-Za-z0-9-]+\.(?:cn|com|net|org|io|ai)$", re.IGNORECASE)
CHINESE_NOISE_TERMS = {
    "相关技术", "相关工具", "相关系统", "相关平台", "相关工作", "相关业务", "专业知识",
    "工作经验", "项目经验", "开发经验", "较强能力", "良好能力", "沟通能力", "学习能力",
    "团队合作", "公司业务", "业务需求", "岗位职责", "任职要求", "优先考虑", "以上学历",
}
GENERIC_SKILL_TERMS = {
    "开发", "分析", "系统", "平台", "场景", "技术", "工具", "软件", "硬件", "编程",
    "沟通", "良好沟通", "较强沟通", "团队合作", "团队合作精神", "合作精神", "办公软件",
    "学习", "抗压", "逻辑思维", "团队协作精神", "沟通协调", "问题解决", "团队协作",
    "解决问题", "方法", "责任心", "客户需求", "协调", "经验", "沟通表达", "优化",
    "网络", "应用", "落地", "管理", "设计", "维护", "创新思维", "计算机", "表达",
    "产品", "需求", "流程", "一种", "多种", "创新", "实践", "执行力", "研究",
    "组织协调", "服务意识", "原理", "解决方案", "测试", "架构", "实现", "处理",
    "执行", "培训", "互联网", "配置", "业务", "情况", "理解", "专业", "理论",
}
SKILL_REQUIREMENT_RE = re.compile(
    r"经验|能力|意识|精神|责任心|沟通|协作|抗压|学习|优先|相关专业|至少|一种|多种|"
    r"客户|销售|市场|团队|职业|素养|功底|驱动力|服务"
)
TECHNICAL_CHINESE_RE = re.compile(
    r"算法|模型|框架|语言|数据库|协议|架构|编程|数据分析|数据挖掘|数据处理|"
    r"数据清洗|数据仓库|建模|识别|检测|预测|调优|优化|治理|虚拟化|云计算|"
    r"物联网|操作系统|图像处理|模式识别|网络安全|微服务|高并发|分布式|"
    r"机器学习|深度学习|神经网络|统计学|数学|设计模式|多线程|自动化|仿真|"
    r"特征工程|蒸馏|模型压缩"
)
SCENARIO_NOISE = {
    "实际", "业务", "不同", "公司", "产品", "具体", "特定", "实际业务", "工业",
    "项目", "实际应用", "真实", "复杂", "应用", "机器", "实践", "客户", "解决",
    "智能", "不同的", "垂直", "不同应用", "企业", "生产", "工作", "具体的",
    "数据", "自动", "各个", "不同的应用", "具体应用", "图像", "细分", "重点",
    "性的", "目标", "真实业务", "新的", "各种应用", "各业务", "设计", "工程",
    "不同业务", "复杂业务", "人工智能", "我们", "模型", "平台", "当前", "核心",
}
RESPONSIBILITY_NOISE_RE = re.compile(
    r"经验|能力|学历|专业|知识|背景|素质|精神|优先|"
    r"(?:领导|上级|公司|主管).{0,8}(?:交办|安排|交代).{0,8}(?:任务|工作|事项)"
)
TRAILING_REQUIREMENT_RE = re.compile(
    r"(?:等)?(?:相关)?(?:技术|工具|框架|平台)?(?:者)?(?:优先|经验|能力|知识|基础|者优先|工作)$"
)
TITLE_NOISE_RE = re.compile(
    r"\bMJ\d+\b|\bJ\d+\b|\d+[-—~至]\d+[kK]|五险|一金|双休|急聘|高薪|招聘|校招|社招",
    flags=re.IGNORECASE,
)


def read_json(path: Path) -> Dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def read_jsonl(path: Path) -> Iterator[Dict[str, Any]]:
    with path.open("r", encoding="utf-8") as handle:
        for line in handle:
            if line.strip():
                row = json.loads(line)
                if isinstance(row, dict):
                    yield row


def normalize_token(value: str) -> str:
    return value.strip("._/-").strip()


def candidate_key(value: str) -> str:
    """用于候选聚合的保守归一化键；只合并大小写、空白和常见分隔符变体。"""
    return re.sub(r"[\s_·\-—/（）()【】\[\]{}]+", "", value).casefold()


def ensure_non_blind_source(path: Path) -> None:
    """最终测试集不得进入候选发现或字典更新。"""
    assert_allowed_path(path, "字典候选发现")


def known_skill_terms(data: Dict[str, Any]) -> Set[str]:
    values = {candidate_key(str(name)) for name in data.get("skills", {})}
    for aliases in data.get("skill_synonyms", {}).values():
        values.update(candidate_key(str(alias)) for alias in aliases)
    return values


def known_taxonomy_terms(data: Dict[str, Any], collection: str) -> Set[str]:
    values: Set[str] = set()
    for item in data.get(collection, []):
        for value in [item.get("standard_name"), *(item.get("aliases") or [])]:
            key = candidate_key(str(value or ""))
            if key:
                values.add(key)
    return values


def position_standard_names(data: Dict[str, Any]) -> List[str]:
    """Read both the legacy mapping schema and the V1.3 list schema."""
    legacy = data.get("position_standard")
    if isinstance(legacy, dict):
        return sorted(str(name) for name in legacy)
    standards = data.get("standards")
    if isinstance(standards, list):
        return sorted({
            str(item.get("standard_position_name") or "").strip()
            for item in standards if isinstance(item, dict)
            if str(item.get("standard_position_name") or "").strip()
        })
    return []


def normalize_title(value: str) -> str:
    result = TITLE_NOISE_RE.sub("", value)
    result = re.sub(r"（[^）]*）|\([^)]*\)|【[^】]*】|\[[^\]]*\]|\{[^}]*\}", "", result)
    result = re.sub(r"[（(【\[{].*$", "", result)
    result = re.sub(r"\s+", " ", result).strip(" ,，、;；-—_/|")
    return result[:80]


def clean_phrase(value: str) -> str:
    value = re.sub(r"^[：:、，,\s\d.（()）【】\-]+", "", value)
    value = re.sub(r"[：:、，,\s（()）【】\-]+$", "", value)
    value = re.sub(r"\s+", " ", value).strip()
    return value


def valid_chinese_phrase(value: str, minimum: int = 2, maximum: int = 36) -> bool:
    compact = candidate_key(value)
    chinese_count = len(re.findall(r"[\u4e00-\u9fff]", value))
    if not (minimum <= len(compact) <= maximum) or chinese_count < 2:
        return False
    if compact in {candidate_key(item) for item in CHINESE_NOISE_TERMS}:
        return False
    if re.fullmatch(r"(?:相关|各类|各种|主要|日常|其他|一定|良好|较强|以上)+", compact):
        return False
    return True


def valid_latin_skill(token: str) -> bool:
    lower = token.casefold()
    if (
        lower in STOPWORDS
        or lower in LATIN_BUSINESS_NOISE
        or DOMAIN_TOKEN_RE.fullmatch(token)
        or lower.startswith(("http", "www"))
    ):
        return False
    if token.islower() and not re.search(r"[0-9+#._/\-]", token):
        return lower in LOWERCASE_TECH_TERMS
    if token.isupper() and len(token) <= 2 and lower not in {"bi", "vr", "ar", "ip", "io"}:
        return False
    return True


def extract_open_vocabulary_phrases(description: str) -> List[Tuple[str, str, str]]:
    """从中文JD中发现技能、职责和场景短语，不依赖当前字典。

    返回 ``(候选类型, 短语, 证据句)``。规则只负责高召回提名，后续仍需
    跨JD阈值、LLM和人工审核，不能直接发布到字典。
    """
    found: List[Tuple[str, str, str]] = []
    seen: Set[Tuple[str, str]] = set()
    chunks = re.split(r"(?:^|\s)\d{1,2}[.、）)]\s*", description)
    for sentence in (
        sentence
        for chunk in chunks
        for sentence in SENTENCE_SPLIT_RE.split(chunk)
    ):
        sentence = sentence.strip()
        if not sentence:
            continue

        for match in RESPONSIBILITY_CUE_RE.finditer(sentence):
            phrase = clean_phrase(match.group(1))
            if (
                valid_chinese_phrase(phrase, minimum=4, maximum=36)
                and not RESPONSIBILITY_NOISE_RE.search(phrase)
            ):
                key = ("responsibility", candidate_key(phrase))
                if key not in seen:
                    found.append(("responsibility", phrase, sentence))
                    seen.add(key)

        for pattern in SCENARIO_PATTERNS:
            for match in pattern.finditer(sentence):
                phrase = clean_phrase(match.group(1))
                phrase = re.sub(r"^(?:实际|具体|不同|特定|真实|复杂|垂直|现有|目标|新的|各类|各种)", "", phrase)
                if (
                    valid_chinese_phrase(phrase, minimum=2, maximum=12)
                    and candidate_key(phrase) not in {
                        candidate_key(item) for item in SCENARIO_NOISE
                    }
                ):
                    key = ("scenario", candidate_key(phrase))
                    if key not in seen:
                        found.append(("scenario", phrase, sentence))
                        seen.add(key)

        for match in SKILL_CUE_RE.finditer(sentence):
            clause = re.split(r"(?:，|,|\s+(?:并且|并)\s+|能够|可以|具有)", match.group(1), maxsplit=1)[0]
            for piece in LIST_SPLIT_RE.split(clause):
                phrase = clean_phrase(TRAILING_REQUIREMENT_RE.sub("", clean_phrase(piece)))
                phrase = re.sub(r"^(?:良好的?|较强的?|扎实的?|一定的?|优秀的?|出色的?|强烈的?|高度的?)", "", phrase)
                phrase = re.sub(r"的$", "", phrase)
                if (
                    valid_chinese_phrase(phrase, minimum=2, maximum=24)
                    and not SKILL_REQUIREMENT_RE.search(phrase)
                    and TECHNICAL_CHINESE_RE.search(phrase)
                    and candidate_key(phrase) not in {
                        candidate_key(item) for item in GENERIC_SKILL_TERMS
                    }
                ):
                    key = ("skill", candidate_key(phrase))
                    if key not in seen:
                        found.append(("skill", phrase, sentence))
                        seen.add(key)
    return found


def add_evidence(
    store: Any,
    candidate_type: str,
    term: str,
    record: Dict[str, Any],
    evidence_text: str,
    source: str = "rule",
) -> None:
    term = clean_phrase(term)
    normalized = candidate_key(term)
    if not normalized:
        return
    if isinstance(store, SqliteCandidateStore):
        store.add(candidate_type, normalized, term, record, evidence_text, source)
        return
    key = (candidate_type, normalized)
    candidate_hash = hashlib.sha1(f"{candidate_type}|{normalized}".encode("utf-8")).hexdigest()[:10].upper()
    row = store.setdefault(key, {
        "candidate_id": f"DICT_{candidate_type.upper()}_{candidate_hash}",
        "candidate_type": candidate_type,
        "raw_term": term,
        "frequency": 0,
        "mention_count": 0,
        "record_ids": set(),
        "years": set(),
        "companies": set(),
        "job_titles": set(),
        "raw_variants": set(),
        "sources": set(),
        "evidence": [],
    })
    row["raw_variants"].add(term)
    row["sources"].add(source)
    row["mention_count"] += 1
    record_id = str(record.get("jd_id") or "")
    support_id = record_id or hashlib.sha1(
        f"{record.get('year')}|{record.get('company')}|{record.get('raw_job_title')}|{evidence_text}".encode("utf-8")
    ).hexdigest()
    if support_id not in row["record_ids"]:
        row["record_ids"].add(support_id)
        row["frequency"] += 1
    row["years"].add(record.get("year"))
    if record.get("company"):
        row["companies"].add(str(record["company"]))
    if record.get("raw_job_title"):
        row["job_titles"].add(str(record["raw_job_title"]))
    if len(row["evidence"]) < 5:
        row["evidence"].append({
            "evidence_id": f"{row['candidate_id']}_EV{len(row['evidence']) + 1:02d}",
            "jd_id": record.get("jd_id"),
            "year": record.get("year"),
            "job_title": record.get("raw_job_title"),
            "text": evidence_text[:350],
        })


class SqliteCandidateStore:
    """面向全量语料的磁盘聚合器，避免数百万候选常驻内存。"""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.connection = sqlite3.connect(path)
        self.connection.executescript("""
            PRAGMA journal_mode=OFF;
            PRAGMA synchronous=OFF;
            PRAGMA temp_store=MEMORY;
            CREATE TABLE candidate (
                candidate_type TEXT NOT NULL,
                normalized_term TEXT NOT NULL,
                raw_term TEXT NOT NULL,
                mention_count INTEGER NOT NULL DEFAULT 0,
                PRIMARY KEY (candidate_type, normalized_term)
            );
            CREATE TABLE support (
                candidate_type TEXT NOT NULL,
                normalized_term TEXT NOT NULL,
                support_id TEXT NOT NULL,
                jd_id TEXT,
                year TEXT,
                company TEXT,
                job_title TEXT,
                evidence_text TEXT,
                PRIMARY KEY (candidate_type, normalized_term, support_id)
            );
            CREATE TABLE variant (
                candidate_type TEXT NOT NULL,
                normalized_term TEXT NOT NULL,
                value TEXT NOT NULL,
                PRIMARY KEY (candidate_type, normalized_term, value)
            );
            CREATE TABLE source (
                candidate_type TEXT NOT NULL,
                normalized_term TEXT NOT NULL,
                value TEXT NOT NULL,
                PRIMARY KEY (candidate_type, normalized_term, value)
            );
            CREATE INDEX support_candidate_idx
                ON support(candidate_type, normalized_term);
        """)

    def add(
        self,
        candidate_type: str,
        normalized: str,
        term: str,
        record: Dict[str, Any],
        evidence_text: str,
        source: str,
    ) -> None:
        record_id = str(record.get("jd_id") or "")
        support_id = record_id or hashlib.sha1(
            f"{record.get('year')}|{record.get('company')}|{record.get('raw_job_title')}|{evidence_text}".encode("utf-8")
        ).hexdigest()
        self.connection.execute(
            """
            INSERT INTO candidate(candidate_type, normalized_term, raw_term, mention_count)
            VALUES (?, ?, ?, 1)
            ON CONFLICT(candidate_type, normalized_term)
            DO UPDATE SET mention_count = mention_count + 1
            """,
            (candidate_type, normalized, term),
        )
        self.connection.execute(
            """
            INSERT OR IGNORE INTO support(
                candidate_type, normalized_term, support_id, jd_id, year,
                company, job_title, evidence_text
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                candidate_type, normalized, support_id, record_id,
                str(record.get("year") or ""), str(record.get("company") or ""),
                str(record.get("raw_job_title") or ""), evidence_text[:350],
            ),
        )
        self.connection.execute(
            "INSERT OR IGNORE INTO variant VALUES (?, ?, ?)",
            (candidate_type, normalized, term),
        )
        self.connection.execute(
            "INSERT OR IGNORE INTO source VALUES (?, ?, ?)",
            (candidate_type, normalized, source),
        )

    @staticmethod
    def _year(value: str) -> Any:
        return int(value) if value.isdigit() else value

    def _hydrate(self, summary: Tuple[Any, ...], status: str, reasons: List[str]) -> Dict[str, Any]:
        candidate_type, normalized, raw_term, mentions, frequency, company_count, job_title_count, year_count = summary
        support = self.connection.execute(
            """
            SELECT jd_id, year, company, job_title, evidence_text
            FROM support
            WHERE candidate_type=? AND normalized_term=?
            ORDER BY year, support_id
            """,
            (candidate_type, normalized),
        ).fetchall()
        variants = [
            row[0] for row in self.connection.execute(
                "SELECT value FROM variant WHERE candidate_type=? AND normalized_term=? ORDER BY length(value), value LIMIT 20",
                (candidate_type, normalized),
            )
        ]
        sources = [
            row[0] for row in self.connection.execute(
                "SELECT value FROM source WHERE candidate_type=? AND normalized_term=? ORDER BY value",
                (candidate_type, normalized),
            )
        ]
        candidate_hash = hashlib.sha1(
            f"{candidate_type}|{normalized}".encode("utf-8")
        ).hexdigest()[:10].upper()
        candidate_id = f"DICT_{str(candidate_type).upper()}_{candidate_hash}"
        evidence = [{
            "evidence_id": f"{candidate_id}_EV{index:02d}",
            "jd_id": row[0] or None,
            "year": self._year(row[1]) if row[1] else None,
            "job_title": row[3] or None,
            "text": row[4],
        } for index, row in enumerate(support[:5], start=1)]
        years = sorted({self._year(row[1]) for row in support if row[1]}, key=str)
        companies = sorted({row[2] for row in support if row[2]})[:20]
        job_titles = sorted({row[3] for row in support if row[3]})[:20]
        return {
            "candidate_id": candidate_id,
            "candidate_type": candidate_type,
            "raw_term": raw_term,
            "frequency": frequency,
            "mention_count": mentions,
            "years": years,
            "company_count": company_count,
            "job_title_count": job_title_count,
            "companies": companies,
            "job_titles": job_titles,
            "raw_variants": variants,
            "sources": sources,
            "evidence": evidence,
            "status": status,
            "observation_reasons": reasons,
            "year_count": year_count,
        }

    def finish(
        self,
        min_frequency: int,
        min_companies: int,
        include_observations: bool,
        observation_limit: int,
    ) -> Tuple[List[Dict[str, Any]], Dict[str, int]]:
        self.connection.commit()
        summaries = self.connection.execute("""
            SELECT c.candidate_type, c.normalized_term, c.raw_term, c.mention_count,
                   COUNT(s.support_id) AS frequency,
                   COUNT(DISTINCT NULLIF(s.company, '')) AS company_count,
                   COUNT(DISTINCT NULLIF(s.job_title, '')) AS job_title_count,
                   COUNT(DISTINCT NULLIF(s.year, '')) AS year_count
            FROM candidate c
            JOIN support s
              ON s.candidate_type=c.candidate_type
             AND s.normalized_term=c.normalized_term
            GROUP BY c.candidate_type, c.normalized_term
        """)
        qualified: List[Tuple[Tuple[Any, ...], List[str]]] = []
        observation_heap: List[Tuple[Tuple[int, int, int, str], Tuple[Any, ...], List[str]]] = []
        discovered = 0
        for summary in summaries:
            discovered += 1
            candidate_type = str(summary[0])
            effective_min_frequency = (
                min(min_frequency, 2)
                if candidate_type in {"responsibility", "scenario"}
                else min_frequency
            )
            reasons = []
            if int(summary[4]) < effective_min_frequency:
                reasons.append(f"frequency<{effective_min_frequency}")
            if int(summary[5]) < min_companies:
                reasons.append(f"companies<{min_companies}")
            if not reasons:
                qualified.append((summary, reasons))
            elif include_observations:
                rank = (int(summary[5]), int(summary[7]), int(summary[4]), str(summary[1]))
                item = (rank, summary, reasons)
                if observation_limit <= 0:
                    observation_heap.append(item)
                elif len(observation_heap) < observation_limit:
                    heapq.heappush(observation_heap, item)
                elif rank > observation_heap[0][0]:
                    heapq.heapreplace(observation_heap, item)

        result = [
            self._hydrate(summary, "review", reasons)
            for summary, reasons in qualified
        ]
        result.extend(
            self._hydrate(summary, "observe", reasons)
            for _, summary, reasons in sorted(observation_heap, reverse=True)
        )
        report = {
            "discovered_candidate_count": discovered,
            "threshold_passed_count": len(qualified),
            "observation_total_count": discovered - len(qualified),
            "retained_observation_count": len(observation_heap),
        }
        return result, report

    def close(self) -> None:
        self.connection.close()


def mine_candidates(
    input_path: Path,
    min_frequency: int,
    min_companies: int,
    max_records: int,
    overlays_path: Optional[Path] = None,
    skill_dict_path: Path = SKILL_DICT,
    responsibility_dict_path: Path = RESPONSIBILITY_DICT,
    scenario_dict_path: Path = SCENARIO_DICT,
    include_observations: bool = False,
    aggregation_backend: str = "memory",
    observation_limit: int = 0,
    aggregation_db_path: Optional[Path] = None,
) -> List[Dict[str, Any]]:
    ensure_non_blind_source(input_path)
    if overlays_path:
        ensure_non_blind_source(overlays_path)
    skill_data = read_json(skill_dict_path)
    known_by_type = {
        "skill": known_skill_terms(skill_data),
        "responsibility": known_taxonomy_terms(read_json(responsibility_dict_path), "responsibility_taxonomy"),
        "scenario": known_taxonomy_terms(read_json(scenario_dict_path), "scenario_dictionary"),
    }
    temporary_db: Optional[Path] = None
    if aggregation_backend == "sqlite":
        if aggregation_db_path is None:
            handle = tempfile.NamedTemporaryFile(prefix="dictionary_candidates_", suffix=".sqlite3", delete=False)
            handle.close()
            temporary_db = Path(handle.name)
            aggregation_db_path = temporary_db
        elif aggregation_db_path.exists():
            raise FileExistsError(f"候选聚合库已存在，请换一个输出路径：{aggregation_db_path}")
        candidates: Any = SqliteCandidateStore(aggregation_db_path)
    elif aggregation_backend == "memory":
        candidates = {}
    else:
        raise ValueError(f"不支持的候选聚合后端：{aggregation_backend}")
    overlay_rows = list(read_jsonl(overlays_path)) if overlays_path and overlays_path.exists() else []
    overlay_jd_ids = {str(row.get("jd_id") or "") for row in overlay_rows}
    overlay_context: Dict[str, Dict[str, Any]] = {}
    for index, record in enumerate(read_jsonl(input_path), start=1):
        record_id = str(record.get("jd_id") or "")
        if record_id in overlay_jd_ids:
            overlay_context[record_id] = {
                "jd_id": record_id,
                "year": record.get("year"),
                "raw_job_title": record.get("raw_job_title"),
                "company": record.get("company"),
            }
        description = str(record.get("cleaned_description") or "")
        for match in TOKEN_RE.finditer(description):
            token = normalize_token(match.group(1))
            lower = token.lower()
            if (
                len(token) < 2 or candidate_key(token) in known_by_type["skill"]
                or token.isdigit() or not valid_latin_skill(token)
            ):
                continue
            start = max(match.start() - 100, 0)
            end = min(match.end() + 100, len(description))
            add_evidence(candidates, "skill", token, record, description[start:end].strip(), "latin_token_rule")

        for candidate_type, phrase, evidence in extract_open_vocabulary_phrases(description):
            if candidate_key(phrase) not in known_by_type[candidate_type]:
                add_evidence(candidates, candidate_type, phrase, record, evidence, "chinese_phrase_rule")

        if record.get("job_is_pending"):
            title = normalize_title(str(record.get("raw_job_title") or ""))
            if 2 <= len(title) <= 80:
                add_evidence(candidates, "position", title, record, title, "pending_position")
        if max_records and index >= max_records:
            break

    for overlay in overlay_rows:
            pseudo_record = {
                "jd_id": overlay.get("jd_id"), "year": None,
                "raw_job_title": None, "company": None,
                **overlay_context.get(str(overlay.get("jd_id") or ""), {}),
            }
            for item in overlay.get("dictionary_candidates") or []:
                candidate_type = str(item.get("type") or "")
                # 先按模型建议标准名聚合，避免“智能体开发/Agent开发”等同义表述
                # 因原始写法不同而永远达不到跨企业频次阈值。
                term = str(item.get("suggested_standard_name") or item.get("raw_term") or "").strip()
                if candidate_type in {"skill", "position", "responsibility", "scenario"} and term:
                    if candidate_key(term) not in known_by_type.get(candidate_type, set()):
                        add_evidence(
                            candidates, candidate_type, term, pseudo_record,
                            str(item.get("evidence") or ""), "llm_overlay",
                        )

    if isinstance(candidates, SqliteCandidateStore):
        try:
            result, aggregation_report = candidates.finish(
                min_frequency, min_companies, include_observations, observation_limit,
            )
        finally:
            candidates.close()
            if temporary_db and temporary_db.exists():
                temporary_db.unlink()
        mine_candidates.last_report = aggregation_report
        return sorted(
            result,
            key=lambda row: (
                row["status"] != "review", -row["company_count"], -len(row["years"]),
                -row["frequency"], row["raw_term"],
            ),
        )

    result = []
    for row in candidates.values():
        effective_min_frequency = (
            min(min_frequency, 2)
            if row["candidate_type"] in {"responsibility", "scenario"}
            else min_frequency
        )
        threshold_reasons = []
        if row["frequency"] < effective_min_frequency:
            threshold_reasons.append(f"frequency<{effective_min_frequency}")
        if len(row["companies"]) < min_companies:
            threshold_reasons.append(f"companies<{min_companies}")
        if threshold_reasons and not include_observations:
            continue
        result.append({
            **{key: value for key, value in row.items() if key != "record_ids"},
            "years": sorted(year for year in row["years"] if year is not None),
            "company_count": len(row["companies"]),
            "job_title_count": len(row["job_titles"]),
            "companies": sorted(row["companies"])[:20],
            "job_titles": sorted(row["job_titles"])[:20],
            "raw_variants": sorted(row["raw_variants"], key=lambda value: (len(value), value))[:20],
            "sources": sorted(row["sources"]),
            "status": "observe" if threshold_reasons else "review",
            "observation_reasons": threshold_reasons,
        })
    return sorted(
        result,
        key=lambda row: (
            row["status"] != "review", -row["company_count"], -len(row["years"]),
            -row["frequency"], row["raw_term"],
        ),
    )


mine_candidates.last_report = {}


def select_candidate_mix(candidates: Sequence[Dict[str, Any]], limit: int) -> List[Dict[str, Any]]:
    """为四类字典保留审核配额，剩余名额再按全局排名补齐。"""
    if limit <= 0 or len(candidates) <= limit:
        return list(candidates)
    ratios = {"skill": 0.45, "position": 0.25, "responsibility": 0.20, "scenario": 0.10}
    selected: List[Dict[str, Any]] = []
    selected_ids: Set[str] = set()
    for candidate_type, ratio in ratios.items():
        quota = max(1, int(limit * ratio))
        typed = [row for row in candidates if row["candidate_type"] == candidate_type]
        for row in typed[:quota]:
            selected.append(row)
            selected_ids.add(str(row["candidate_id"]))
    for row in candidates:
        if len(selected) >= limit:
            break
        if str(row["candidate_id"]) not in selected_ids:
            selected.append(row)
            selected_ids.add(str(row["candidate_id"]))
    return selected[:limit]


def build_llm_tasks(
    candidates: Sequence[Dict[str, Any]],
    skill_dict_path: Path = SKILL_DICT,
    position_dict_path: Path = POSITION_DICT,
    responsibility_dict_path: Path = RESPONSIBILITY_DICT,
    scenario_dict_path: Path = SCENARIO_DICT,
) -> List[Dict[str, Any]]:
    skills = read_json(skill_dict_path)
    positions = read_json(position_dict_path)
    responsibilities = read_json(responsibility_dict_path)
    scenarios = read_json(scenario_dict_path)
    existing_names = {
        "skill": sorted(skills.get("skills", {})),
        "position": position_standard_names(positions),
        "responsibility": sorted(
            str(item.get("standard_name")) for item in responsibilities.get("responsibility_taxonomy", [])
        ),
        "scenario": sorted(str(item.get("standard_name")) for item in scenarios.get("scenario_dictionary", [])),
    }
    return [{
        "task_id": row["candidate_id"],
        "candidate_type": row["candidate_type"],
        "raw_term": row["raw_term"],
        "frequency": row["frequency"],
        "company_count": row["company_count"],
        "years": row["years"],
        "mention_count": row.get("mention_count", row["frequency"]),
        "raw_variants": row.get("raw_variants", [row["raw_term"]]),
        "discovery_sources": row.get("sources", []),
        "evidence": row["evidence"],
        "existing_standard_names": existing_names.get(row["candidate_type"], []),
        "allowed_skill_categories": skills.get("skill_categories", []),
        "allowed_skill_layers": skills.get("skill_layers", []),
        "output_schema": {
            "task_id": "string",
            "decision": "add|merge_alias|reject|observe",
            "suggested_standard_name": "string",
            "category": "string|null",
            "layer": "string|null",
            "aliases": ["string"],
            "definition": "string",
            "reason": "string",
            "confidence": "0-1",
            "evidence_ids": ["必须来自输入evidence_id"],
        },
    } for row in candidates]


def validate_decision(task: Dict[str, Any], result: Dict[str, Any]) -> Dict[str, Any]:
    allowed_ids = {str(item["evidence_id"]) for item in task.get("evidence") or []}
    cited = {str(value) for value in result.get("evidence_ids") or []}
    decision = str(result.get("decision") or "observe")
    errors = []
    if decision not in {"add", "merge_alias", "reject", "observe"}:
        errors.append("非法decision")
        decision = "observe"
    if decision in {"add", "merge_alias"} and not cited:
        errors.append("新增或合并必须引用证据")
        decision = "observe"
    if cited - allowed_ids:
        errors.append("引用了不存在的evidence_id")
        decision = "observe"
    standard = str(result.get("suggested_standard_name") or task["raw_term"]).strip()
    existing = set(task.get("existing_standard_names") or [])
    if decision == "merge_alias" and standard not in existing:
        errors.append("merge_alias必须指向已有标准词")
        decision = "observe"
    if decision == "add" and standard in existing:
        errors.append("建议标准词已存在，自动改为merge_alias")
        decision = "merge_alias"
    if decision == "add" and task.get("candidate_type") == "skill":
        if result.get("category") not in set(task.get("allowed_skill_categories") or []):
            errors.append("新增技能类别不在允许范围")
            decision = "observe"
        if result.get("layer") not in set(task.get("allowed_skill_layers") or []):
            errors.append("新增技能层级不在允许范围")
            decision = "observe"
    return {
        "candidate_id": task["task_id"],
        "candidate_type": task["candidate_type"],
        "raw_term": task["raw_term"],
        "frequency": task.get("frequency"),
        "company_count": task.get("company_count"),
        "years": task.get("years", []),
        "mention_count": task.get("mention_count"),
        "raw_variants": task.get("raw_variants", []),
        "sources": task.get("discovery_sources", []),
        "evidence_summary": [
            f"{item.get('evidence_id')} | {item.get('year')} | {item.get('job_title')} | {item.get('text')}"
            for item in (task.get("evidence") or [])
        ],
        "decision": decision,
        "suggested_standard_name": standard,
        "category": result.get("category"),
        "layer": result.get("layer"),
        "aliases": [str(value) for value in result.get("aliases") or []],
        "definition": str(result.get("definition") or ""),
        "reason": str(result.get("reason") or ""),
        "confidence": result.get("confidence"),
        "evidence_ids": sorted(cited & allowed_ids),
        "validation_errors": errors,
        "human_decision": "",
        "human_comment": "",
    }


def write_review_csv(path: Path, rows: Sequence[Dict[str, Any]]) -> None:
    fields = [
        "candidate_id", "candidate_type", "raw_term", "frequency", "company_count", "years",
        "mention_count", "raw_variants", "sources",
        "evidence_summary", "decision", "suggested_standard_name",
        "category", "layer", "aliases", "definition", "reason", "confidence", "evidence_ids",
        "validation_errors", "human_decision", "human_comment",
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        for row in rows:
            writer.writerow({
                field: json.dumps(row.get(field), ensure_ascii=False) if isinstance(row.get(field), list) else row.get(field, "")
                for field in fields
            })


def parse_list_cell(value: str) -> List[str]:
    try:
        parsed = json.loads(value or "[]")
        return [str(item) for item in parsed] if isinstance(parsed, list) else []
    except json.JSONDecodeError:
        return [item.strip() for item in value.split(",") if item.strip()]


def apply_approved(
    review_path: Path,
    output_dir: Path,
    skill_dict_path: Path = SKILL_DICT,
    position_dict_path: Path = POSITION_DICT,
    responsibility_dict_path: Path = RESPONSIBILITY_DICT,
    scenario_dict_path: Path = SCENARIO_DICT,
    strict_evidence: bool = True,
    require_human_approval: bool = False,
) -> Dict[str, int]:
    resolved_output = output_dir.resolve(strict=False)
    input_directories = {
        path.resolve(strict=False).parent
        for path in (
            skill_dict_path, position_dict_path,
            responsibility_dict_path, scenario_dict_path,
        )
    }
    if resolved_output in input_directories:
        raise ValueError("拒绝覆盖输入或正式字典目录；请输出到独立候选版本目录")
    skill_data = read_json(skill_dict_path)
    position_data = read_json(position_dict_path)
    responsibility_data = read_json(responsibility_dict_path)
    scenario_data = read_json(scenario_dict_path)
    counts = Counter()
    with review_path.open("r", encoding="utf-8-sig", newline="") as handle:
        for row in csv.DictReader(handle):
            publication_decision = str(
                row.get("human_decision")
                if require_human_approval
                else row.get("publication_decision") or row.get("human_decision") or ""
            ).strip().lower()
            if publication_decision not in {"approve", "批准", "通过", "yes"}:
                continue
            if strict_evidence:
                evidence_ids = parse_list_cell(str(row.get("evidence_ids") or ""))
                evidence_summary = parse_list_cell(str(row.get("evidence_summary") or ""))
                validation_errors = parse_list_cell(str(row.get("validation_errors") or ""))
                try:
                    frequency = int(float(str(row.get("frequency") or "0")))
                    company_count = int(float(str(row.get("company_count") or "0")))
                except ValueError:
                    frequency = company_count = 0
                if (
                    not evidence_ids or not evidence_summary or validation_errors
                    or frequency < 2 or company_count < 2
                ):
                    counts["approved_rows_rejected_by_evidence_gate"] += 1
                    continue
            candidate_type = str(row.get("candidate_type") or "")
            action = str(row.get("decision") or "")
            raw = str(row.get("raw_term") or "").strip()
            standard = str(row.get("suggested_standard_name") or raw).strip()
            aliases = sorted(set([raw] + parse_list_cell(str(row.get("aliases") or ""))))
            definition = str(row.get("definition") or row.get("human_comment") or "").strip()
            if candidate_type == "skill" and action == "add":
                skill_data.setdefault("skills", {}).setdefault(standard, {
                    "category": row.get("category") or "其他",
                    "layer": row.get("layer") or "tools",
                })
                skill_data.setdefault("skill_synonyms", {}).setdefault(standard, aliases)
                counts["skills_added"] += 1
            elif candidate_type == "skill" and action == "merge_alias" and standard in skill_data.get("skills", {}):
                current = set(skill_data.setdefault("skill_synonyms", {}).get(standard, []))
                skill_data["skill_synonyms"][standard] = sorted(current | set(aliases))
                counts["skill_aliases_merged"] += 1
            elif candidate_type == "position" and action in {"add", "merge_alias"}:
                legacy_positions = position_data.get("position_standard")
                if isinstance(legacy_positions, dict):
                    if action == "add":
                        legacy_positions.setdefault(standard, aliases)
                        counts["positions_added"] += 1
                    elif standard in legacy_positions:
                        current = set(legacy_positions[standard])
                        legacy_positions[standard] = sorted(current | set(aliases))
                        counts["position_aliases_merged"] += 1
                elif isinstance(position_data.get("standards"), list):
                    standards = position_data["standards"]
                    current = next(
                        (item for item in standards if item.get("standard_position_name") == standard),
                        None,
                    )
                    if action == "add" and current is None:
                        standard_id = "POS_" + hashlib.sha1(standard.encode("utf-8")).hexdigest()[:10].upper()
                        current = {
                            "standard_position_id": standard_id,
                            "standard_position_name": standard,
                            "position_family_id": "FAM_PENDING_REVIEW",
                            "position_family_name": "待治理",
                            "definition": definition,
                            "status": "candidate_human_approved",
                            "source_version": "unified_dictionary_build_v1",
                            "review_status": "人工批准候选，尚未切换生产别名",
                        }
                        standards.append(current)
                        counts["positions_added"] += 1
                    if current is not None:
                        alias_rows = position_data.setdefault("aliases", [])
                        existing_aliases = {
                            str(item.get("alias_name") or "")
                            for item in alias_rows if isinstance(item, dict)
                        }
                        for alias in aliases:
                            if not alias or alias in existing_aliases:
                                continue
                            alias_rows.append({
                                "alias_id": "PAL_" + hashlib.sha1(alias.encode("utf-8")).hexdigest()[:10].upper(),
                                "alias_name": alias,
                                "original_standard_position_id": current["standard_position_id"],
                                "original_standard_position_name": standard,
                                "standard_position_id": current["standard_position_id"],
                                "standard_position_name": standard,
                                "audit_decision": "HUMAN_APPROVED_CANDIDATE",
                                "match_level": "HARD_ALIAS",
                                "confidence": 1.0,
                                "reason": definition or "统一字典构筑入口人工批准",
                                "source": "unified_dictionary_build_v1",
                                "review_status": "candidate_not_production",
                            })
                            existing_aliases.add(alias)
                            counts["position_aliases_merged"] += 1
            elif candidate_type == "responsibility":
                taxonomy = responsibility_data.setdefault("responsibility_taxonomy", [])
                current = next((item for item in taxonomy if item.get("standard_name") == standard), None)
                if action == "add" and current is None:
                    taxonomy.append({
                        "responsibility_id": f"RESP_{len(taxonomy) + 1:03d}",
                        "standard_name": standard,
                        "definition": definition,
                        "aliases": aliases,
                        "included_examples": [],
                        "excluded_examples": [],
                    })
                    counts["responsibilities_added"] += 1
                elif action == "merge_alias" and current is not None:
                    current["aliases"] = sorted(set(current.get("aliases", [])) | set(aliases))
                    counts["responsibility_aliases_merged"] += 1
            elif candidate_type == "scenario":
                dictionary = scenario_data.setdefault("scenario_dictionary", [])
                current = next((item for item in dictionary if item.get("standard_name") == standard), None)
                if action == "add" and current is None:
                    dictionary.append({
                        "scenario_id": f"SCENE_{len(dictionary) + 1:03d}",
                        "standard_name": standard,
                        "aliases": aliases,
                        "definition": definition,
                        "evidence_examples": [],
                        "confidence": 1.0,
                    })
                    counts["scenarios_added"] += 1
                elif action == "merge_alias" and current is not None:
                    current["aliases"] = sorted(set(current.get("aliases", [])) | set(aliases))
                    counts["scenario_aliases_merged"] += 1
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "skill_dict.reviewed.json").write_text(json.dumps(skill_data, ensure_ascii=False, indent=2), encoding="utf-8")
    (output_dir / "position_dict.reviewed.json").write_text(json.dumps(position_data, ensure_ascii=False, indent=2), encoding="utf-8")
    (output_dir / "responsibility_dict.reviewed.json").write_text(
        json.dumps(responsibility_data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (output_dir / "scenario_dict.reviewed.json").write_text(
        json.dumps(scenario_data, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return dict(counts)


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="AI辅助、人工或双模型共识批准的版本化字典更新")
    parser.add_argument("--input", default=str(DEFAULT_INPUT))
    parser.add_argument("--output-dir", default=str(DEFAULT_OUTPUT_DIR))
    parser.add_argument("--llm-overlays", help="可选：低置信度LLM输出中的字典候选JSONL")
    parser.add_argument("--min-frequency", type=int, default=5)
    parser.add_argument("--min-companies", type=int, default=2)
    parser.add_argument("--max-records", type=int, default=0)
    parser.add_argument("--max-candidates", type=int, default=500)
    parser.add_argument(
        "--candidate-types", nargs="+",
        choices=("skill", "position", "responsibility", "scenario"),
        default=["skill", "position", "responsibility", "scenario"],
        help="只保留指定类型的字典候选",
    )
    parser.add_argument(
        "--max-observation-candidates", type=int, default=5000,
        help="保留未达到发布阈值的长尾候选数量；0表示全部保留",
    )
    parser.add_argument(
        "--aggregation-backend", choices=("sqlite", "memory"), default="sqlite",
        help="全量运行默认使用sqlite磁盘聚合，避免候选全部驻留内存",
    )
    parser.add_argument(
        "--aggregation-db",
        help="SQLite候选聚合账本路径；默认保存在输出目录且不删除，已有文件时拒绝覆盖",
    )
    parser.add_argument("--budget-yuan", type=float, default=20.0)
    parser.add_argument("--config", default=str(DEFAULT_CONFIG))
    parser.add_argument("--skill-dict", default=str(SKILL_DICT))
    parser.add_argument("--position-dict", default=str(POSITION_DICT))
    parser.add_argument("--responsibility-dict", default=str(RESPONSIBILITY_DICT))
    parser.add_argument("--scenario-dict", default=str(SCENARIO_DICT))
    parser.add_argument("--execute", action="store_true", help="显式调用DeepSeek；默认只生成候选和任务")
    parser.add_argument("--concurrency", type=int, default=8)
    parser.add_argument("--apply-approved", help="读取人工已填写的审核CSV并生成新版字典，不覆盖正式字典")
    parser.add_argument("--reviewed-output-dir", help="新版字典输出目录")
    parser.add_argument(
        "--require-human-approval", action="store_true",
        help="应用审核表时只认 human_decision，不接受程序预填的 publication_decision",
    )
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    output_dir = Path(args.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    skill_dict_path = Path(args.skill_dict)
    position_dict_path = Path(args.position_dict)
    responsibility_dict_path = Path(args.responsibility_dict)
    scenario_dict_path = Path(args.scenario_dict)
    if args.apply_approved:
        reviewed_dir = Path(args.reviewed_output_dir or output_dir / "reviewed_dictionaries")
        counts = apply_approved(
            Path(args.apply_approved), reviewed_dir,
            skill_dict_path, position_dict_path, responsibility_dict_path, scenario_dict_path,
            require_human_approval=args.require_human_approval,
        )
        print(json.dumps({"applied": counts, "output_dir": str(reviewed_dir)}, ensure_ascii=False, indent=2))
        return

    aggregation_db_path: Optional[Path] = None
    if args.aggregation_backend == "sqlite":
        aggregation_db_path = (
            Path(args.aggregation_db)
            if args.aggregation_db
            else output_dir / "candidate_aggregation.sqlite3"
        )
    inventory = mine_candidates(
        Path(args.input), args.min_frequency, args.min_companies, args.max_records,
        Path(args.llm_overlays) if args.llm_overlays else None,
        skill_dict_path, responsibility_dict_path, scenario_dict_path,
        include_observations=True,
        aggregation_backend=args.aggregation_backend,
        observation_limit=args.max_observation_candidates,
        aggregation_db_path=aggregation_db_path,
    )
    allowed_candidate_types = set(args.candidate_types)
    inventory = [
        row for row in inventory
        if str(row.get("candidate_type") or "") in allowed_candidate_types
    ]
    all_candidates = [row for row in inventory if row["status"] == "review"]
    observations = [row for row in inventory if row["status"] == "observe"]
    if args.max_observation_candidates > 0:
        observations = observations[:args.max_observation_candidates]
    candidates = select_candidate_mix(all_candidates, args.max_candidates)
    selected_ids = {str(row["candidate_id"]) for row in candidates}
    backlog = [row for row in all_candidates if str(row["candidate_id"]) not in selected_ids]
    (output_dir / "dictionary_candidates.json").write_text(json.dumps(candidates, ensure_ascii=False, indent=2), encoding="utf-8")
    (output_dir / "dictionary_review_backlog.json").write_text(
        json.dumps(backlog, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    (output_dir / "dictionary_observation_pool.json").write_text(
        json.dumps(observations, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    tasks = build_llm_tasks(
        candidates, skill_dict_path, position_dict_path,
        responsibility_dict_path, scenario_dict_path,
    )
    (output_dir / "llm_dictionary_tasks.json").write_text(json.dumps(tasks, ensure_ascii=False, indent=2), encoding="utf-8")
    config = DeepSeekConfig.load(Path(args.config))
    batch = run_cached_tasks(
        client=DeepSeekJsonClient(config), system_prompt=SYSTEM_PROMPT, tasks=tasks,
        cache_path=output_dir / "deepseek_dictionary_cache.jsonl",
        execute=args.execute, max_tasks=args.max_candidates,
        budget_cny=args.budget_yuan, expected_output_tokens=400,
        concurrency=args.concurrency,
    )
    task_lookup = {task["task_id"]: task for task in tasks}
    decisions = []
    if args.execute:
        for row in batch["results"]:
            if row.get("result") and not row.get("error"):
                task_id = str(row.get("task_id") or row["result"].get("task_id") or "")
                if task_id in task_lookup:
                    decisions.append(validate_decision(task_lookup[task_id], row["result"]))
    else:
        decisions = [{
            "candidate_id": row["candidate_id"], "candidate_type": row["candidate_type"],
            "raw_term": row["raw_term"], "frequency": row["frequency"],
            "company_count": row["company_count"], "years": row["years"],
            "mention_count": row.get("mention_count"),
            "raw_variants": row.get("raw_variants", []),
            "sources": row.get("sources", []),
            "evidence_summary": [
                f"{item.get('evidence_id')} | {item.get('year')} | {item.get('job_title')} | {item.get('text')}"
                for item in row.get("evidence", [])
            ],
            "decision": "observe", "suggested_standard_name": row["raw_term"],
            "category": "", "layer": "", "aliases": [], "definition": "", "reason": "等待DeepSeek或人工审核",
            "confidence": "", "evidence_ids": [], "validation_errors": [],
            "human_decision": "", "human_comment": "",
        } for row in candidates]
    write_review_csv(output_dir / "dictionary_human_review.csv", decisions)
    report = {k: v for k, v in batch.items() if k != "results"}
    estimated_cost = float(report.get("estimated_or_actual_spent_cny") or 0)
    report.update({
        "api_called": bool(args.execute),
        "actual_spent_cny": estimated_cost if args.execute else 0.0,
        "estimated_cost_if_executed_cny": estimated_cost if not args.execute else None,
    })
    aggregation_report = getattr(mine_candidates, "last_report", {})
    report.update({
        "aggregation_backend": args.aggregation_backend,
        "discovered_candidate_count": aggregation_report.get("discovered_candidate_count", len(inventory)),
        "threshold_passed_count": aggregation_report.get("threshold_passed_count", len(all_candidates)),
        "candidate_count": len(candidates),
        "review_backlog_count": len(backlog),
        "observation_pool_count": len(observations),
        "observation_total_count": aggregation_report.get(
            "observation_total_count", len(observations)
        ),
        "full_candidate_ledger": (
            str(aggregation_db_path.resolve())
            if aggregation_db_path is not None else None
        ),
        "review_row_count": len(decisions),
        "model": config.model,
        "candidate_types": sorted(allowed_candidate_types),
    })
    (output_dir / "run_report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(report, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
