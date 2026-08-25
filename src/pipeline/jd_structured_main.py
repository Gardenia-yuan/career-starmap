#!/usr/bin/env python3
"""Candidate main flow: raw JD -> normalized graph input -> downstream jobs.

The entry point is deliberately safe by default: it processes at most three
records, never reads a gold file, and never calls an API unless explicitly
requested.  Dictionary-only results and routed open-skill results keep their
provenance separate.
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
import re
import subprocess
import sys
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable, Iterator, Mapping, Optional, Sequence


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "src"))

from preprocessing.skill_extraction_router import (  # noqa: E402
    route_skill_extraction,
    select_flash_task_ids,
)
from common.deepseek_client import DeepSeekConfig, DeepSeekJsonClient, JsonlCache  # noqa: E402
from acquisition.career_source_adapter import adapt_file as adapt_career_source  # noqa: E402
from pipeline.local_batch_semantic import LocalBatchSemanticEnhancer  # noqa: E402
from preprocessing.multilingual_jd import restore_original_evidence  # noqa: E402


DEFAULT_CONFIG = ROOT / "config" / "main_pipeline_candidate_v2.json"
FORBIDDEN_INPUT_PARTS = {"evaluation", "test", "gold", "raw-out"}
GENERIC_DIRECT_SKILL_SURFACES = {
    "人工智能", "算法", "常用算法", "计算", "计算机", "数学", "安全",
    "网络", "线程", "消息", "高性能", "并发", "研发", "工作流",
}

POSITION_FLASH_SYSTEM = """你是岗位解析器的语义归一模块。根据JD标题、完整职责和候选岗位边界，输出唯一主要岗位。

判定顺序：
1. 先概括JD的主要产出和占比最高的职责，再选岗位；标题和best_alias只能召回候选，不能直接决定结果。
2. candidate_details.score只是检索排序分，禁止把最高分当答案。
3. negative_signals是岗位边界排除条件：JD核心职责命中某候选的负向信号时，原则上不得选择该候选。
4. SPECIALIZED能够覆盖核心职责时必须优先于BROAD_FALLBACK；BROAD_FALLBACK只能在没有专业岗位覆盖时使用。
5. 训练/推理平台、模型发布监控、模型生命周期工程化优先判断MLOps；底层算子、CUDA、异构计算和纯性能优化优先判断高性能计算；不能因为标题含“算法”而回退算法工程师。
6. 职级、行业、地区和工具不是独立岗位。EXISTING只能从候选ID选择。候选都不能覆盖且职责稳定独立时才用NEW_POSITION；信息不足时REVIEW。

严格输出JSON：{"decision":"EXISTING|NEW_POSITION|REVIEW","target_standard_position_id":"","new_position_name":"","confidence":0.0,"rationale":""}。rationale必须说明核心职责、所选候选的正向边界，以及为何排除最高分候选。"""


SCENARIO_FLASH_SYSTEM = """你是招聘JD场景分类器。根据JD标题和完整描述，从候选标准场景中选择适用的场景。

规则：
1. 候选场景包含standard_name、definition和可能的evidence_examples。
2. 只选择JD中明确涉及或高度相关的场景。场景必须与JD的核心业务、技术方向或行业直接相关。
3. 短词或通用词（如"推荐""制造""金融""教育""医疗""机器人""自动化""企业级"）需结合上下文判断。
4. 优先考虑JD的核心业务和产出方向。
5. 宁缺毋滥，最多选择2个最确定的场景。如果无法确定，输出空数组。
6. 当JD内容与某场景的definition或evidence_examples高度匹配时，即使没有直接的关键词匹配，也应选择该场景。
7. 次要提及或作为背景出现的场景不选。
8. 对每个选中的场景独立评分：0.9+=非常确定，0.8+=较确定。低于0.8的不要输出。

严格输出JSON：{"matched_scenarios":[{"scenario_id":"","confidence":0.9}],"rationale":""}。scenario_id必须从候选项中选择；无法确定时matched_scenarios输出空数组。"""


# High-precision scenarios requiring explicit text evidence to reduce FP
# Key: scenario_id, Value: list of evidence keywords that MUST appear in JD text
SCENARIO_EVIDENCE_REQUIREMENTS: dict[str, list[str]] = {
    "SCENE_V53_87EE30BB": ["自动驾驶", "无人驾驶", "ADAS", "智能驾驶", "L2", "L3", "L4", "L5"],
    "SCENE_V53_4D07AA13": ["具身", "embodied", "人形机器人"],
    "SCENE_V53_C2FF628F": ["生物", "医学", "医疗", "bio", "medical", "制药", "基因"],
    "SCENE_V53_C0EE3A41": ["机器视觉", "工业视觉", "视觉检测"],
    "SCENE_V53_1A5FA175": ["视觉检测", "外观检测", "缺陷检测"],
    "SCENE_023": ["内容生产", "创作", "content creation", "文案创作", "文案生成"],
    "SCENE_V53_FC505768": ["企业级", "enterprise", "大规模部署"],
    "SCENE_V54_6A905E46": ["材料", "研发", "AI for Science", "新材料"],
}


SCENARIO_VERIFY_SYSTEM = """你是招聘JD场景验证器。验证候选场景是否确实适用于该JD。

对每个候选场景：
- YES: 场景与JD核心业务/技术/行业直接相关，有明确文本证据
- NO: 场景仅被次要提及、作为背景、或与JD核心内容无直接关联

严格输出JSON：{"verified": {"scenario_id": "YES|NO", ...}}"""


RESPONSIBILITY_FLASH_SYSTEM = """你是招聘JD职责抽取专家。请从JD中抽取“岗位职责”，即这个岗位实际要完成的工作产出或任务类型。

注意：
1. 职责不是技能词。不要把Python、SQL、Docker、PyTorch、RAG等工具/技术单独抽为职责。
2. 职责应回答“这个岗位要做什么”，例如：模型训练、模型部署、算法优化、数据治理、需求分析、系统集成、客户交付。
3. 每条JD抽取2-6个职责；没有明确证据时不要强行抽取。
4. 每个职责必须有JD原文证据。
5. 尽量使用动宾结构或任务短语，避免过泛表达，如“负责研发”“参与项目”。

输出JSON：{"responsibility_mentions":[{"raw_responsibility":"","normalized_hint":"","level1":"","evidence":"","confidence":0.0}]}

一级职责只能从以下类别中选择：
- 算法研发
- 软件/平台开发
- 数据处理与治理
- 系统部署与运维
- 产品/需求/方案
- 项目交付与客户支持
- 测试验证与质量保障
- 研究探索与技术预研
- 管理协同与文档规范"""


RESPONSIBILITY_VERIFY_SYSTEM = """你是职责归一化确认器。对每个待确认职责，从候选标准职责中选出最匹配的一个，或判定都不匹配。

规则：
1. 只选与raw_responsibility和normalized_hint语义最匹配的候选。
2. 候选都不匹配时，responsibility_id返回"NONE"。
3. 每个mention独立判断，不要相互影响。
4. confidence：0.9+=非常确定，0.8+=较确定，低于0.8不要输出。

严格输出JSON：{"results":[{"mention_idx":0,"responsibility_id":"RESP_xxx或NONE","confidence":0.9}]}"""


def position_key(value: Any) -> str:
    return re.sub(r"[^0-9a-z\u3400-\u9fff]+", "", clean(value).casefold())


def position_dice(left: Any, right: Any) -> float:
    def grams(value: Any) -> list[str]:
        text = position_key(value)
        return [text] if len(text) < 2 and text else [text[i:i + 2] for i in range(len(text) - 1)]
    a, b = grams(left), grams(right)
    remaining = Counter(a)
    overlap = 0
    for item in b:
        if remaining[item]:
            overlap += 1
            remaining[item] -= 1
    return 2 * overlap / (len(a) + len(b)) if a or b else 0.0


def clean(value: Any) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(value or ""))).strip()


def norm(value: Any) -> str:
    return clean(value).casefold()


def truthy(value: Any) -> bool:
    return str(value or "").strip().casefold() in {"1", "true", "yes", "y"}


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def resolve_config_path(value: str) -> Path:
    path = Path(value)
    return path if path.is_absolute() else ROOT / path


def first(row: Mapping[str, Any], names: Sequence[str]) -> Any:
    for name in names:
        if name in row and row[name] not in (None, ""):
            return row[name]
    return ""


def iter_input(path: Path) -> Iterator[dict[str, Any]]:
    suffix = path.suffix.casefold()
    if suffix == ".jsonl":
        with path.open("r", encoding="utf-8-sig") as handle:
            for line in handle:
                if line.strip():
                    value = json.loads(line)
                    if isinstance(value, dict):
                        yield value
        return
    if suffix == ".json":
        value = read_json(path)
        rows = value if isinstance(value, list) else value.get("rows", [])
        for row in rows:
            if isinstance(row, dict):
                yield row
        return
    if suffix == ".csv":
        with path.open("r", encoding="utf-8-sig", newline="") as handle:
            for row in csv.DictReader(handle):
                yield dict(row)
        return
    raise ValueError(f"不支持的输入格式: {path.suffix}")


@dataclass(frozen=True)
class Hit:
    start: int
    end: int
    alias: str
    target: Any


class TrieMatcher:
    """Small dependency-free multi-pattern matcher with ASCII boundaries."""

    END = "\0"

    def __init__(self, pairs: Iterable[tuple[str, Any]]) -> None:
        self.root: dict[str, Any] = {}
        for alias, target in pairs:
            key = norm(alias)
            if not key or (len(key) == 1 and not key.isascii()):
                continue
            node = self.root
            for char in key:
                node = node.setdefault(char, {})
            node.setdefault(self.END, []).append((alias, target))

    @staticmethod
    def _boundary_ok(text: str, start: int, end: int, key: str) -> bool:
        if not re.fullmatch(r"[a-z0-9+#.\-]+", key):
            return True
        before = text[start - 1] if start else ""
        after = text[end] if end < len(text) else ""
        ascii_alnum = lambda char: bool(char and re.fullmatch(r"[A-Za-z0-9]", char))
        return not (ascii_alnum(before) or ascii_alnum(after))

    def find(self, source: str) -> list[Hit]:
        text = norm(source)
        hits: list[Hit] = []
        for start in range(len(text)):
            node = self.root
            for end in range(start, len(text)):
                node = node.get(text[end])
                if node is None:
                    break
                for alias, target in node.get(self.END, []):
                    stop = end + 1
                    if self._boundary_ok(text, start, stop, norm(alias)):
                        hits.append(Hit(start, stop, alias, target))
        return hits


def evidence(source: str, start: int, end: int, radius: int = 90) -> str:
    return clean(source[max(0, start - radius): min(len(source), end + radius)])


class PositionV14Extractor:
    def __init__(
        self,
        path: Path,
        semantic_seed_path: Path | None = None,
        semantic_client: DeepSeekJsonClient | None = None,
        api_cache_path: Path | None = None,
        api_budget_cny: float = 0.5,
        api_max_calls: int = 3,
    ) -> None:
        data = read_json(path)
        self.standards = data["standards"]
        self.by_name = {row["standard_position_name"]: row for row in data["standards"]}
        self.by_id = {row["standard_position_id"]: row for row in data["standards"]}
        self.aliases_by_id: dict[str, list[dict[str, Any]]] = defaultdict(list)
        pairs = []
        alias_rows = data.get("aliases")
        if not isinstance(alias_rows, list):
            alias_rows = []
            for standard in self.standards:
                standard_id = clean(standard.get("standard_position_id"))
                for alias in standard.get("aliases") or []:
                    if isinstance(alias, Mapping):
                        row = dict(alias)
                        alias_name = clean(row.get("alias_name") or row.get("name"))
                    else:
                        row = {}
                        alias_name = clean(alias)
                    if standard_id and alias_name:
                        row.update({
                            "standard_position_id": standard_id,
                            "alias_name": alias_name,
                            "match_level": clean(row.get("match_level")) or (
                                "HARD_ALIAS"
                                if position_key(alias_name) == position_key(standard.get("standard_position_name"))
                                else "CANDIDATE_ALIAS"
                            ),
                        })
                        alias_rows.append(row)
        for row in alias_rows:
            if row.get("audit_decision") == "REMOVE_NOISE":
                continue
            pairs.append((row["alias_name"], row))
            self.aliases_by_id[row["standard_position_id"]].append(row)
        self.matcher = TrieMatcher(pairs)
        self.semantic_client = semantic_client
        self.api_cache = JsonlCache(api_cache_path) if api_cache_path else None
        self.api_budget_cny = max(0.0, float(api_budget_cny))
        self.api_max_calls = max(0, int(api_max_calls))
        self.api_called = 0
        self.api_cached = 0
        self.api_spent_cny = 0.0
        self.api_errors: list[str] = []
        self.semantic_seed: dict[str, dict[str, Any]] = {}
        if semantic_seed_path and semantic_seed_path.exists():
            payload = read_json(semantic_seed_path)
            for row in payload.get("rows", []):
                test_id = clean(row.get("test_id"))
                if test_id:
                    self.semantic_seed[test_id] = row

    @staticmethod
    def _title_variant(title: str) -> str:
        value = re.sub(r"\b(?:j|mj)\d+\b", " ", clean(title), flags=re.I)
        value = re.sub(r"[（(][^（）()]*(?:招聘|急招|五险|薪资|实习)[^（）()]*[）)]", " ", value, flags=re.I)
        return clean(value)

    def _ranked_candidates(self, title: str, description: str) -> list[dict[str, Any]]:
        variant = self._title_variant(title)
        title_key = position_key(variant)
        description_key = position_key(description)
        ranked = []
        for standard in self.standards:
            standard_id = standard["standard_position_id"]
            score = max(position_dice(title, standard["standard_position_name"]), position_dice(variant, standard["standard_position_name"]))
            best_alias = standard["standard_position_name"]
            exact_level = ""
            contained_length = 0
            for alias in self.aliases_by_id.get(standard_id, []):
                alias_score = max(position_dice(title, alias["alias_name"]), position_dice(variant, alias["alias_name"]))
                if alias_score > score:
                    score, best_alias = alias_score, alias["alias_name"]
                alias_key = position_key(alias["alias_name"])
                if title_key == alias_key:
                    exact_level = alias.get("match_level", "")
                if len(alias_key) >= 4 and alias_key in title_key:
                    contained_length = max(contained_length, len(alias_key))
            positives = [position_key(part) for part in re.split(r"[，,;；]", str(standard.get("positive_signals") or "")) if len(position_key(part)) >= 2]
            negatives = [position_key(part) for part in re.split(r"[，,;；]", str(standard.get("negative_signals") or "")) if len(position_key(part)) >= 2]
            score += min(0.20, sum(signal in description_key for signal in positives) * 0.04)
            score -= min(0.10, sum(signal in description_key for signal in negatives) * 0.025)
            score += 0.25 if exact_level == "HARD_ALIAS" else 0.10 if exact_level == "CANDIDATE_ALIAS" else 0
            if contained_length:
                score += min(0.18, contained_length / max(12, len(title_key)) * 0.15)
            ranked.append({
                "id": standard_id,
                "name": standard["standard_position_name"],
                "family": standard.get("position_family_name", ""),
                "score": round(score, 4),
                "best_alias": best_alias,
                "core_definition": standard.get("core_definition", ""),
                "positive_signals": standard.get("positive_signals", ""),
                "negative_signals": standard.get("negative_signals", ""),
                "boundary_type": standard.get("fallback_or_specialized", ""),
            })
        return sorted(ranked, key=lambda row: row["score"], reverse=True)

    def _hard_result(self, title: str) -> dict[str, Any] | None:
        title_key = position_key(self._title_variant(title))
        exact = []
        contained = []
        for standard_id, aliases in self.aliases_by_id.items():
            for alias in aliases:
                if alias.get("match_level") != "HARD_ALIAS":
                    continue
                alias_key = position_key(alias["alias_name"])
                if title_key == alias_key:
                    exact.append((standard_id, alias["alias_name"]))
                if len(alias_key) >= 4 and alias_key in title_key:
                    contained.append((len(alias_key), standard_id, alias["alias_name"]))
        exact_ids = {item[0] for item in exact}
        if len(exact_ids) == 1:
            name = self.by_id[next(iter(exact_ids))]["standard_position_name"]
            if self.by_name[name].get("fallback_or_specialized") != "BROAD_FALLBACK":
                return self._position(name, "V13_HARD_EXACT", f"安全强别名命中：{exact[0][1]}", 1.0)
        if contained:
            max_len = max(item[0] for item in contained)
            top = [item for item in contained if item[0] == max_len]
            ids = {item[1] for item in top}
            if len(ids) == 1 and max_len / max(1, len(title_key)) >= 0.72:
                name = self.by_id[next(iter(ids))]["standard_position_name"]
                if self.by_name[name].get("fallback_or_specialized") != "BROAD_FALLBACK":
                    return self._position(name, "V13_LONGEST_HARD_ALIAS", f"最长强别名命中：{top[0][2]}", 1.0)
        return None

    def _api_result(self, record_id: str, title: str, description: str) -> dict[str, Any] | None:
        if self.semantic_client is None or self.api_cache is None:
            return None
        candidates = self._ranked_candidates(title, description)[:12]
        task = {
            "task_id": record_id,
            "title": clean(title),
            "description": clean(description)[:1700],
            "candidate_details": candidates,
        }
        task_hash = self.semantic_client.task_hash(POSITION_FLASH_SYSTEM, task)
        cached = self.api_cache.get(task_hash)
        result: Mapping[str, Any] | None = None
        method = "V13_SEMANTIC_RUNTIME_CACHE"
        if cached and not cached.get("error"):
            result = cached.get("result") or {}
            self.api_cached += 1
        elif self.api_called < self.api_max_calls:
            estimate = self.semantic_client.estimate_request_cost_cny(POSITION_FLASH_SYSTEM, task, 900)
            if self.api_spent_cny + estimate > self.api_budget_cny:
                self.api_errors.append(f"{record_id}:预算不足")
                return None
            try:
                result, usage = self.semantic_client.call_json(POSITION_FLASH_SYSTEM, task, max_tokens=900)
                cost = float(usage.get("estimated_cost_cny") or estimate)
                self.api_spent_cny += cost
                self.api_called += 1
                self.api_cache.append({"task_hash": task_hash, "task_id": record_id, "result": result, "usage": usage})
                method = "V13_SEMANTIC_FLASH"
            except Exception as exc:
                self.api_spent_cny += estimate
                self.api_errors.append(f"{record_id}:{type(exc).__name__}:{exc}")
                self.api_cache.append({"task_hash": task_hash, "task_id": record_id, "error": str(exc), "estimated_cost_cny": estimate})
                return None
        if not result:
            return None
        if isinstance(result.get("results"), list):
            result = next((row for row in result["results"] if clean(row.get("test_id") or row.get("task_id")) == record_id), result["results"][0] if result["results"] else {})
        decision = clean(result.get("decision")).upper()
        target_id = clean(result.get("target_standard_position_id") or result.get("standard_position_id") or result.get("target_id"))
        confidence = max(0.0, min(1.0, float(result.get("confidence") or 0)))
        reason = clean(result.get("rationale") or result.get("reason"))
        if decision == "EXISTING" and target_id in {row["id"] for row in candidates}:
            name = self.by_id[target_id]["standard_position_name"]
            value = self._position(name, method, reason, confidence)
            value["job_normalization_method"] = method
            return value
        if decision == "NEW_POSITION" and clean(result.get("new_position_name")):
            return {
                "standard_job_id": "",
                "standard_job_name": "新岗位：" + clean(result.get("new_position_name")),
                "job_normalization_confidence": confidence,
                "job_normalization_method": method,
                "job_normalization_rule": "NEW_POSITION",
                "job_normalization_reason": reason,
                "job_is_pending": False,
            }
        return None

    def api_report(self) -> dict[str, Any]:
        return {
            "called": self.api_called,
            "cache_hits": self.api_cached,
            "estimated_cost_cny": round(self.api_spent_cny, 6),
            "errors": self.api_errors,
        }

    def _position(self, name: str, rule: str, reason: str, confidence: float = 0.9) -> dict[str, Any]:
        row = self.by_name[name]
        return {
            "standard_job_id": row["standard_position_id"],
            "standard_job_name": name,
            "job_normalization_confidence": confidence,
            "job_normalization_method": "V14_BOUNDARY_RULE",
            "job_normalization_rule": rule,
            "job_normalization_reason": reason,
            "job_is_pending": False,
        }

    def _boundary_rule(self, title: str, description: str, predicted: str) -> dict[str, Any] | None:
        title, description, predicted = clean(title), clean(description), clean(predicted)
        all_text = f"{title}\n{description}"
        has = lambda text, pattern: bool(re.search(pattern, text, re.I))
        if predicted.startswith(("新岗位:", "新岗位：")):
            redirects = [
                (r"计算机视觉", "图像算法工程师", "NEW_TO_EXISTING_CV"),
                (r"SLAM", "SLAM算法工程师", "NEW_TO_EXISTING_SLAM"),
                (r"AI平台性能优化|AI算子", "高性能计算工程师", "NEW_TO_EXISTING_HPC"),
                (r"具身数据", "数据采集工程师", "NEW_TO_EXISTING_DATA_COLLECTION"),
                (r"光谱算法", "数据建模工程师", "NEW_TO_EXISTING_SPECTRAL_MODEL"),
                (r"微波雷达传感器", "系统工程师", "NEW_TO_EXISTING_SENSOR_SYSTEM"),
                (r"无人机飞控算法", "嵌入式开发工程师", "NEW_TO_EXISTING_FLIGHT_CONTROL"),
                (r"控制算法|伺服算法|自动驾驶算法|故障预测与诊断", "算法工程师", "NEW_TO_EXISTING_GENERAL_ALGORITHM"),
            ]
            for pattern, name, rule in redirects:
                if name in self.by_name and has(predicted, pattern):
                    return self._position(name, rule, "V1.4将明显重复的新岗位表述吸收到已有标准岗位。")
        rules = [
            (r"AI产品经理", r"项目实施|项目管理|项目方案|客户需求", "项目经理", "DUTY_OVERRIDE_AI_PRODUCT"),
            (r"强化学习算法工程师.*兼职", r"视频讲解|在线答疑|辅导|教材|教学", "人工智能讲师", "DUTY_OVERRIDE_TEACHING"),
            (r"人工智能工程师", r"整体架构设计.*(?:技术选型|可扩展性|高可用性)", "系统架构师", "DUTY_OVERRIDE_ARCHITECTURE"),
            (r"AI大数据开发工程师", r"模型训练|大模型优化算法|深度优化", "算法工程师", "DUTY_OVERRIDE_MODEL_RESEARCH"),
            (r"算法工程师/专家", r"智能Agent|设计策略算法", "AI应用开发工程师", "DUTY_OVERRIDE_AGENT"),
            (r"机器人算法|高级机器人|机械臂算法|机器人强化学习", r"机器人|机械臂|导航|规划|控制|具身", "机器人工程师", "SPECIALIZED_ROBOTICS"),
            (r"人工智能开发工程师", r"计算机视觉|图像/视频|目标分类|目标检测", "图像算法工程师", "SPECIALIZED_CV_DUTY"),
            (r"高级目标追踪算法工程师", r"雷达目标追踪|目标跟踪", "算法工程师", "SPECIALIZED_TRACKING_FALLBACK"),
            (r"深度学习框架研发", r"AI处理器|并行|CUDA|异构计算|算子|性能优化", "高性能计算工程师", "SPECIALIZED_DL_FRAMEWORK_HPC"),
            (r"AI软件工程师", r"AI应用|产品|服务|落地", "AI应用开发工程师", "SPECIALIZED_AI_APPLICATION"),
            (r"Agent算法开发|NLP算法工程师", r"大模型|Agent|RAG|应用", "AI应用开发工程师", "SPECIALIZED_AGENT_NLP_APP"),
            (r"数据分析算法工程师", r"统计分析|预警|控制模型|模型部署", "数据建模工程师", "SPECIALIZED_STATISTICAL_MODEL"),
            (r"机器学习算法工程师", r"业务|实验|数据分析|决策|统计", "数据科学家", "SPECIALIZED_DATA_SCIENCE"),
            (r"算法实习生", r"数据分析.*(?:实验设计|数据建模|决策支持)", "数据科学家", "SPECIALIZED_DATA_SCIENCE_INTERN"),
            (r"模型算法工程师", r"数据挖掘.*(?:数据清洗|特征|预测|调优)", "数据挖掘工程师", "SPECIALIZED_DATA_MINING"),
        ]
        for title_pattern, duty_pattern, name, rule in rules:
            # The frozen V1.4 JavaScript rule intentionally used a case-sensitive
            # ``NLP`` title match.  Preserve that behavior for exact replay; using
            # the global case-insensitive helper changes one calibrated row.
            title_matches = (
                bool(re.search(title_pattern, title))
                if rule == "SPECIALIZED_AGENT_NLP_APP"
                else has(title, title_pattern)
            )
            if name in self.by_name and title_matches and has(description, duty_pattern):
                return self._position(name, rule, "V1.4按岗位职责边界覆盖宽泛或误导性标题。")
        if "数据科学家" in self.by_name and has(title, r"AI工程师") and has(description, r"运用数据统计方法|业务数据进行深入分析|为决策提供数据支持") and not has(description, r"目标检测|图像|分类及分割|计算机视觉"):
            return self._position("数据科学家", "SPECIALIZED_AI_DATA_SCIENCE", "业务分析与决策支持为核心。")
        return None

    def _seed_result(self, record_id: str, title: str) -> dict[str, Any] | None:
        """Replay a prior gold-free semantic decision only for the identical JD.

        The title check prevents a reused row ID from inheriting an unrelated
        historical decision.  This cache is an API optimization, not a rule or
        evaluation label; unseen JDs remain pending until the semantic API stage.
        """
        row = self.semantic_seed.get(clean(record_id))
        if not row or clean(row.get("title")) != clean(title):
            return None
        decision = clean(row.get("decision")).upper()
        if decision == "EXISTING" and row.get("target_standard_position_name") in self.by_name:
            return self._position(
                clean(row["target_standard_position_name"]),
                "V13_SEMANTIC_CACHE",
                "复用同一JD的V1.3 Flash语义归一缓存。",
                float(row.get("confidence") or 0),
            )
        if decision == "NEW_POSITION":
            return {
                "standard_job_id": "",
                "standard_job_name": "新岗位：" + clean(row.get("new_position_name")),
                "job_normalization_confidence": float(row.get("confidence") or 0),
                "job_normalization_method": "V13_SEMANTIC_CACHE",
                "job_normalization_rule": "NEW_POSITION",
                "job_normalization_reason": clean(row.get("reason") or row.get("rationale")),
                "job_is_pending": False,
            }
        return None

    def extract(self, title: str, description: str, record_id: str = "") -> dict[str, Any]:
        seeded = self._seed_result(record_id, title)
        if seeded is not None:
            predicted = seeded["standard_job_name"]
            return self._boundary_rule(title, description, predicted) or seeded
        base = self._hard_result(title) or self._api_result(record_id, title, description)
        if base is None:
            base = {
                "standard_job_id": "",
                "standard_job_name": "未输出/无法判断",
                "job_normalization_confidence": 0.0,
                "job_normalization_method": "NO_SEMANTIC_POSITION_RESULT",
                "job_normalization_rule": "PENDING_REVIEW",
                "job_normalization_reason": "未命中安全强别名，且未取得有效V1.3语义归一结果。",
                "job_is_pending": True,
            }
        predicted = base["standard_job_name"]
        return self._boundary_rule(title, description, predicted) or base


class SkillV32Extractor:
    def __init__(self, directory: Path) -> None:
        standards = read_csv(directory / "standard_skills.csv")
        aliases = read_csv(directory / "skill_aliases.csv")
        policies = read_csv(directory / "surface_match_policies.csv")
        self.standards = {row["standard_id"]: row for row in standards}
        self.policies = {norm(row["surface"]): row for row in policies if row.get("status") == "active"}
        pairs: list[tuple[str, tuple[str, bool]]] = []
        for standard_id, row in self.standards.items():
            key = norm(row["standard_name"])
            policy = self.policies.get(key)
            candidate_only = self._candidate_only(row, key, policy)
            pairs.append((row["standard_name"], (standard_id, candidate_only)))
        for row in aliases:
            if row.get("status") != "active" or row.get("standard_id") not in self.standards:
                continue
            key = norm(row["alias_name"])
            policy = self.policies.get(key)
            candidate_only = self._candidate_only(self.standards[row["standard_id"]], key, policy)
            pairs.append((row["alias_name"], (row["standard_id"], candidate_only)))
        self.matcher = TrieMatcher(pairs)
        self.standard_id_by_name = {
            row["standard_name"]: standard_id
            for standard_id, row in self.standards.items()
        }

    @staticmethod
    def _candidate_only(
        standard: Mapping[str, str],
        surface_key: str,
        policy: Mapping[str, str] | None,
    ) -> bool:
        if policy and not truthy(policy.get("direct_keyword_accept")):
            return True
        if clean(standard.get("structure_review_status")).upper() not in {"KEEP", "RENAME", "SPLIT"}:
            return True
        if clean(standard.get("status")).casefold() in {"broad_generic", "inactive", "removed"}:
            return True
        if standard.get("label_type") != "hard_skill":
            return True
        if standard.get("category_name") == "其他硬技能":
            return True
        if clean(standard.get("standard_name")) in GENERIC_DIRECT_SKILL_SURFACES:
            return True
        if clean(surface_key) in GENERIC_DIRECT_SKILL_SURFACES:
            return True
        return False

    @staticmethod
    def _negated(source: str, start: int) -> bool:
        return bool(re.search(r"(?:不要求|无需|无须|不需要|不熟悉|未使用).{0,8}$", source[max(0, start - 20):start]))

    @staticmethod
    def _context_allows(source: str, hit: Hit, standard_name: str) -> bool:
        """Block known ambiguous short surfaces unless their local context is technical.

        This is a publication gate, not a dictionary deletion: unambiguous aliases
        such as ``C语言`` continue to match, while overloaded abbreviations and
        ordinary-language aliases must show evidence for the intended skill.
        """
        alias_key = norm(hit.alias)
        local = clean(source[max(0, hit.start - 32): min(len(source), hit.end + 32)])

        if alias_key == "c":
            after = source[hit.end: hit.end + 2]
            # A bare C joined to a Chinese word is normally a business label such
            # as C端/C轮, not the programming language. Full aliases (C语言/C编程)
            # are separate, longer trie hits and therefore do not enter this rule.
            if after and re.match(r"[\u3400-\u9fff]", after[0]):
                return False

        if alias_key == "sdl":
            return bool(re.search(
                r"Simple\s+DirectMedia\s+Layer|SDL\s*2|多媒体|图形|音频|视频|游戏|"
                r"(?:跨平台|客户端).{0,8}(?:开发|库)",
                local,
                re.I,
            ))

        if alias_key == "事务" and clean(standard_name) == "数据库事务":
            return bool(re.search(
                r"数据库|SQL|ACID|提交|回滚|隔离级别|并发控制|事务管理|事务处理|事务机制|事务锁",
                local,
                re.I,
            ))

        return True

    def extract(self, description: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        accepted: dict[str, Hit] = {}
        candidate: dict[str, Hit] = {}
        raw_hits = sorted(
            self.matcher.find(description),
            key=lambda hit: (-(hit.end - hit.start), hit.start),
        )
        selected_hits: list[Hit] = []
        occupied: list[tuple[int, int]] = []
        for hit in raw_hits:
            if any(hit.start < end and start < hit.end for start, end in occupied):
                continue
            selected_hits.append(hit)
            occupied.append((hit.start, hit.end))
        for hit in selected_hits:
            standard_id, candidate_only = hit.target
            if self._negated(description, hit.start):
                continue
            if not self._context_allows(description, hit, self.standards[standard_id]["standard_name"]):
                continue
            target = candidate if candidate_only else accepted
            old = target.get(standard_id)
            if old is None or hit.end - hit.start > old.end - old.start:
                target[standard_id] = hit
        def materialize(values: Mapping[str, Hit], confidence: float, status: str) -> list[dict[str, Any]]:
            rows = []
            for standard_id, hit in sorted(values.items(), key=lambda item: item[1].start):
                standard = self.standards[standard_id]
                rows.append({
                    "skill_id": standard_id,
                    "standard_name": standard["standard_name"],
                    "raw_skill": hit.alias,
                    "label_type": standard.get("label_type", ""),
                    "category": standard.get("category_name", ""),
                    "evidence": evidence(description, hit.start, hit.end),
                    "confidence": confidence,
                    "method": "v3_2_contextual_surface_policy",
                    "publication_status": status,
                })
            return rows
        return materialize(accepted, 0.95, "accepted"), materialize(candidate, 0.6, "candidate_only")


class TaxonomyExtractor:
    def __init__(self, rows: Sequence[dict[str, Any]], id_field: str) -> None:
        pairs = []
        for row in rows:
            for alias in [row.get("standard_name", ""), *(row.get("aliases") or [])]:
                if clean(alias):
                    pairs.append((str(alias), row))
        self.matcher = TrieMatcher(pairs)
        self.id_field = id_field

    def extract(self, source: str, kind: str, limit: int) -> list[dict[str, Any]]:
        found: dict[str, Hit] = {}
        for hit in self.matcher.find(source):
            item_id = str(hit.target[self.id_field])
            old = found.get(item_id)
            if old is None or hit.end - hit.start > old.end - old.start:
                found[item_id] = hit
        output = []
        for item_id, hit in sorted(found.items(), key=lambda item: item[1].start)[:limit]:
            key = "responsibility_id" if kind == "responsibility" else "scenario_id"
            output.append({
                key: item_id,
                "standard_name": hit.target["standard_name"],
                f"raw_{kind}": hit.alias,
                "evidence": evidence(source, hit.start, hit.end),
                "confidence": 0.9,
                "method": "conservative_exact_alias_with_evidence",
            })
        return output


SCENARIO_SHORT_ALIAS_MIN_LENGTH = 4


class ScenarioSemanticExtractor:
    """Two-stage scenario extraction: alias pre-screen + LLM confirmation.

    Stage 1 (pre_screen): alias-based matching with short-alias filtering.
        Aliases shorter than SCENARIO_SHORT_ALIAS_MIN_LENGTH chars are treated
        as weak signals and stored separately. Scenarios with no aliases are
        collected for LLM-only evaluation.
    Stage 2 (classify): LLM confirms pre-screened candidates and evaluates
        no-alias scenarios, reducing FP from generic short aliases and
        improving recall for scenarios without aliases.
    """

    def __init__(
        self,
        scenarios: Sequence[dict[str, Any]],
        client: DeepSeekJsonClient,
        cache_path: Path,
        budget_cny: float = 5.0,
        max_calls: int = 10,
        verify_cache_path: Optional[Path] = None,
    ) -> None:
        self.scenarios = list(scenarios)
        self.client = client
        self.cache = JsonlCache(cache_path)
        self.cache_path = cache_path
        self.verify_cache = JsonlCache(verify_cache_path) if verify_cache_path else None
        self.budget_cny = budget_cny
        self.max_calls = max_calls
        self.api_spent_cny = 0.0
        self.api_called = 0
        self.api_cached = 0
        self.api_errors: list[str] = []
        self.pre_screen = TaxonomyExtractor(scenarios, "scenario_id")
        self._no_alias_ids = [
            str(s["scenario_id"])
            for s in scenarios
            if not (s.get("aliases") or [])
        ]
        self._build_alias_index()

    def _build_alias_index(self) -> None:
        self._short_alias_ids: set[str] = set()
        self._alias_to_ids: dict[str, list[str]] = {}
        for s in self.scenarios:
            sid = str(s["scenario_id"])
            for alias in s.get("aliases") or []:
                a = clean(alias)
                if not a:
                    continue
                self._alias_to_ids.setdefault(a, []).append(sid)
                if len(a) < SCENARIO_SHORT_ALIAS_MIN_LENGTH:
                    self._short_alias_ids.add(sid)
        self._build_tfidf_index()

    @staticmethod
    def _tokenize_chinese(text: str) -> list[str]:
        tokens: list[str] = []
        cleaned = re.sub(r"[^\u4e00-\u9fff\w]", " ", text)
        for segment in cleaned.split():
            if re.match(r"^\w+$", segment):
                tokens.append(segment.lower())
            else:
                for i in range(len(segment)):
                    tokens.append(segment[i])
                for i in range(len(segment) - 1):
                    tokens.append(segment[i:i + 2])
        return tokens

    def _build_tfidf_index(self) -> None:
        self._scenario_docs: dict[str, list[str]] = {}
        self._scenario_idf: dict[str, dict[str, float]] = {}
        all_tokens: set[str] = set()
        for s in self.scenarios:
            sid = str(s["scenario_id"])
            parts = [s.get("standard_name", "")]
            if s.get("definition"):
                parts.append(str(s["definition"]))
            for alias in s.get("aliases") or []:
                parts.append(str(alias))
            doc_text = " ".join(parts)
            tokens = self._tokenize_chinese(doc_text)
            self._scenario_docs[sid] = tokens
            all_tokens.update(tokens)
        n_docs = len(self._scenario_docs)
        for token in all_tokens:
            df = sum(1 for tokens in self._scenario_docs.values() if token in tokens)
            idf = float(n_docs) / (1.0 + df)
            for sid, tokens in self._scenario_docs.items():
                if token in tokens:
                    self._scenario_idf.setdefault(sid, {})[token] = idf

    def _retrieve_top_k(self, jd_text: str, k: int = 10) -> list[str]:
        tokens = self._tokenize_chinese(jd_text)
        tf: dict[str, float] = {}
        for t in tokens:
            tf[t] = tf.get(t, 0.0) + 1.0
        total = max(len(tokens), 1)
        for t in tf:
            tf[t] /= total
        scores: dict[str, float] = {}
        for sid in self._scenario_docs:
            score = 0.0
            sidf = self._scenario_idf.get(sid, {})
            for token, freq in tf.items():
                if token in sidf:
                    score += freq * sidf[token]
            scores[sid] = score
        ranked = sorted(scores.keys(), key=lambda s: scores[s], reverse=True)
        return [sid for sid in ranked[:k] if scores[sid] > 0]

    def pre_screen_ids(self, source: str) -> tuple[set[str], set[str]]:
        strong: set[str] = set()
        weak: set[str] = set()
        for hit in self.pre_screen.matcher.find(source):
            sid = str(hit.target["scenario_id"])
            alias_len = len(clean(hit.alias))
            if alias_len >= SCENARIO_SHORT_ALIAS_MIN_LENGTH:
                strong.add(sid)
            else:
                weak.add(sid)
        return strong, weak

    def classify(
        self,
        title: str,
        description: str,
        strong_ids: set[str],
        weak_ids: set[str],
        record_id: str,
    ) -> list[dict[str, Any]]:
        candidates: list[dict[str, Any]] = []
        included_ids: set[str] = set()

        for sid in sorted(strong_ids | weak_ids):
            if sid in included_ids:
                continue
            included_ids.add(sid)
            scenario = next((s for s in self.scenarios if str(s["scenario_id"]) == sid), None)
            if scenario:
                candidates.append({
                    "scenario_id": sid,
                    "standard_name": scenario["standard_name"],
                    "definition": scenario.get("definition", ""),
                    "source": "alias_match_strong" if sid in strong_ids else "alias_match_weak",
                })

        for sid in self._no_alias_ids:
            if sid in included_ids:
                continue
            included_ids.add(sid)
            scenario = next((s for s in self.scenarios if str(s["scenario_id"]) == sid), None)
            if scenario:
                candidates.append({
                    "scenario_id": sid,
                    "standard_name": scenario["standard_name"],
                    "definition": scenario.get("definition", ""),
                    "source": "no_alias_llm_only",
                })

        if not strong_ids and not weak_ids:
            for scenario in self.scenarios:
                sid = str(scenario["scenario_id"])
                if sid in included_ids:
                    continue
                included_ids.add(sid)
                candidates.append({
                    "scenario_id": sid,
                    "standard_name": scenario["standard_name"],
                    "definition": scenario.get("definition", ""),
                    "source": "full_taxonomy_fallback",
                })

        task = {
            "task_id": record_id,
            "title": clean(title),
            "description": clean(description)[:1700],
            "candidates": candidates,
        }
        task_hash = self.client.task_hash(SCENARIO_FLASH_SYSTEM, task)
        cached = self.cache.get(task_hash)

        if cached and not cached.get("error"):
            result = cached.get("result") or {}
            self.api_cached += 1
        elif self.api_called < self.max_calls:
            estimate = self.client.estimate_request_cost_cny(
                SCENARIO_FLASH_SYSTEM, task, 500
            )
            if self.api_spent_cny + estimate > self.budget_cny:
                self.api_errors.append(f"{record_id}:场景预算不足")
                return self._fallback(strong_ids, weak_ids, record_id)
            try:
                result, usage = self.client.call_json(
                    SCENARIO_FLASH_SYSTEM, task, max_tokens=500
                )
                cost = float(usage.get("estimated_cost_cny") or estimate)
                self.api_spent_cny += cost
                self.api_called += 1
                self.cache.append({
                    "task_hash": task_hash,
                    "task_id": record_id,
                    "result": result,
                    "usage": usage,
                })
            except Exception as exc:
                self.api_spent_cny += estimate
                self.api_errors.append(f"{record_id}:{type(exc).__name__}:{exc}")
                self.cache.append({
                    "task_hash": task_hash,
                    "task_id": record_id,
                    "error": str(exc),
                    "estimated_cost_cny": estimate,
                })
                return self._fallback(strong_ids, weak_ids, record_id)
        else:
            return self._fallback(strong_ids, weak_ids, record_id)

        matched_items = []
        if isinstance(result.get("matched_scenarios"), list):
            for item in result["matched_scenarios"]:
                if isinstance(item, dict):
                    sid = str(item.get("scenario_id", ""))
                    conf = float(item.get("confidence", 0.0))
                    if sid and conf >= 0.80:
                        matched_items.append((sid, conf))
        elif isinstance(result.get("matched_scenario_ids"), list):
            for sid in result["matched_scenario_ids"]:
                matched_items.append((str(sid), float(result.get("confidence") or 0.8)))

        # Evidence-based post-filtering for high-FP scenarios
        jd_text = f"{title}\n{description}"
        filtered_items = []
        for sid, conf in matched_items:
            evidence_keywords = SCENARIO_EVIDENCE_REQUIREMENTS.get(sid)
            if evidence_keywords:
                has_evidence = any(kw.lower() in jd_text.lower() for kw in evidence_keywords)
                if not has_evidence:
                    continue
            filtered_items.append((sid, conf))
        matched_items = filtered_items

        output: list[dict[str, Any]] = []
        for sid, conf in matched_items[:2]:
            scenario = next((s for s in self.scenarios if str(s["scenario_id"]) == sid), None)
            if scenario:
                output.append({
                    "scenario_id": sid,
                    "standard_name": scenario["standard_name"],
                    "raw_scenario": scenario["standard_name"],
                    "evidence": "",
                    "confidence": conf,
                    "method": "v10_evidence_filtered_llm",
                })
        return output

    def _verify_scenarios(
        self,
        title: str,
        description: str,
        matched_items: list[tuple[str, float]],
        record_id: str,
    ) -> list[tuple[str, float]]:
        """Second-pass LLM verification of predicted scenarios.

        Asks the LLM to confirm each predicted scenario is definitely
        applicable to the JD, filtering out uncertain or background matches.
        """
        verify_candidates = []
        for sid, conf in matched_items:
            scenario = next((s for s in self.scenarios if str(s["scenario_id"]) == sid), None)
            if scenario:
                verify_candidates.append({
                    "scenario_id": sid,
                    "standard_name": scenario["standard_name"],
                    "definition": scenario.get("definition", ""),
                })

        if not verify_candidates:
            return []

        task = {
            "task_id": f"verify_{record_id}",
            "title": clean(title),
            "description": clean(description)[:1700],
            "candidates": verify_candidates,
        }
        task_hash = self.client.task_hash(SCENARIO_VERIFY_SYSTEM, task)
        cached = self.verify_cache.get(task_hash)

        if cached and not cached.get("error"):
            result = cached.get("result") or {}
            self.api_cached += 1
        elif self.api_called < self.max_calls:
            estimate = self.client.estimate_request_cost_cny(
                SCENARIO_VERIFY_SYSTEM, task, 200
            )
            if self.api_spent_cny + estimate > self.budget_cny:
                return matched_items  # budget exceeded, keep all
            try:
                result, usage = self.client.call_json(
                    SCENARIO_VERIFY_SYSTEM, task, max_tokens=200
                )
                cost = float(usage.get("estimated_cost_cny") or estimate)
                self.api_spent_cny += cost
                self.api_called += 1
                self.verify_cache.append({
                    "task_hash": task_hash,
                    "task_id": record_id,
                    "result": result,
                    "usage": usage,
                })
            except Exception as exc:
                self.api_spent_cny += estimate
                self.api_errors.append(f"{record_id}:verify:{type(exc).__name__}:{exc}")
                return matched_items  # on error, keep all

        verified: list[tuple[str, float]] = []
        verified_map = result.get("verified", {}) if isinstance(result, dict) else {}
        for sid, conf in matched_items:
            if verified_map.get(sid, "").upper() == "YES":
                verified.append((sid, conf))
        return verified

    def _fallback(
        self,
        strong_ids: set[str],
        weak_ids: set[str],
        record_id: str,
    ) -> list[dict[str, Any]]:
        output: list[dict[str, Any]] = []
        for sid in strong_ids:
            scenario = next((s for s in self.scenarios if str(s["scenario_id"]) == sid), None)
            if scenario:
                output.append({
                    "scenario_id": sid,
                    "standard_name": scenario["standard_name"],
                    "raw_scenario": scenario["standard_name"],
                    "evidence": "",
                    "confidence": 0.9,
                    "method": "v5_4_fallback_strong_alias_only",
                })
        return output

    def extract(
        self,
        title: str,
        description: str,
        record_id: str = "",
    ) -> list[dict[str, Any]]:
        source = f"{title}\n{description}"
        strong_ids, weak_ids = self.pre_screen_ids(source)
        return self.classify(title, description, strong_ids, weak_ids, record_id)

    def api_report(self) -> dict[str, Any]:
        return {
            "called": self.api_called,
            "cache_hits": self.api_cached,
            "estimated_cost_cny": round(self.api_spent_cny, 6),
            "errors": self.api_errors,
        }


class ResponsibilitySemanticExtractor:
    """Three-stage responsibility extraction minimizing API calls.

    Stage 1 (extract, 1 LLM call/record): LLM outputs raw_responsibility /
        level1 / normalized_hint / evidence using a 9-class level1 taxonomy.
    Stage 2 (local map, no API): map each mention to RESP_xxx via
        alias-exact -> standard_name substring -> cosine TF-IDF top-k, with a
        normalized confidence and alternatives list.
    Stage 3 (confirm, 1 LLM call/record only when needed): batch-confirm only
        uncertain mentions (no candidate / confidence<0.85 / top1-top2 gap
        <0.08 / multi-hit conflict), picking the best RESP or NONE.

    Typical cost: 200 extract + ~20-40% confirm calls => ~240-280 total.
    """

    CONF_CONFIRM_THRESHOLD = 0.85
    CONF_GAP_THRESHOLD = 0.08

    def __init__(
        self,
        responsibilities: Sequence[dict[str, Any]],
        client: DeepSeekJsonClient,
        cache_path: Path,
        budget_cny: float = 5.0,
        max_calls: int = 300,
        verify_cache_path: Optional[Path] = None,
    ) -> None:
        self.responsibilities = list(responsibilities)
        self.client = client
        self.cache = JsonlCache(cache_path)
        self.cache_path = cache_path
        self.verify_cache = JsonlCache(verify_cache_path) if verify_cache_path else None
        self.budget_cny = budget_cny
        self.max_calls = max_calls
        self.api_spent_cny = 0.0
        self.api_called = 0
        self.api_cached = 0
        self.verify_called = 0
        self.verify_cached = 0
        self.api_errors: list[str] = []
        # ④ 语义兜底（BGE）懒加载字段：缺 fastembed 依赖时自动降级为当前行为
        self._bge_ready: bool | None = None
        self._bge = None
        self._bge_np = None
        self._resp_vec = None
        self._resp_names: list[str] = []
        self._resp_n2i: dict[str, str] = {}
        self.alias_matcher = TaxonomyExtractor(responsibilities, "responsibility_id")
        self._by_id: dict[str, dict[str, Any]] = {
            str(r["responsibility_id"]): r for r in self.responsibilities
        }
        self._build_tfidf_index()

    @staticmethod
    def _tokenize_chinese(text: str) -> list[str]:
        tokens: list[str] = []
        cleaned = re.sub(r"[^\u4e00-\u9fff\w]", " ", text)
        for segment in cleaned.split():
            if re.match(r"^[a-zA-Z0-9+#]+$", segment):
                tokens.append(segment.lower())
            else:
                for i in range(len(segment)):
                    tokens.append(segment[i])
                for i in range(len(segment) - 1):
                    tokens.append(segment[i:i + 2])
        return tokens

    def _build_tfidf_index(self) -> None:
        self._doc_tokens: dict[str, list[str]] = {}
        self._idf_global: dict[str, float] = {}
        self._doc_vectors: dict[str, dict[str, float]] = {}
        self._doc_norms: dict[str, float] = {}
        all_tokens: set[str] = set()
        for r in self.responsibilities:
            rid = str(r["responsibility_id"])
            parts = [r.get("standard_name", "")]
            if r.get("definition"):
                parts.append(str(r["definition"]))
            for alias in r.get("aliases") or []:
                parts.append(str(alias))
            tokens = self._tokenize_chinese(" ".join(parts))
            self._doc_tokens[rid] = tokens
            all_tokens.update(tokens)
        n_docs = len(self._doc_tokens)
        for token in all_tokens:
            df = sum(1 for tokens in self._doc_tokens.values() if token in tokens)
            self._idf_global[token] = float(n_docs) / (1.0 + df)
        for rid, tokens in self._doc_tokens.items():
            tf = Counter(tokens)
            total = sum(tf.values()) or 1
            vec = {t: (c / total) * self._idf_global.get(t, 0.0) for t, c in tf.items()}
            self._doc_vectors[rid] = vec
            self._doc_norms[rid] = sum(v * v for v in vec.values()) ** 0.5

    def _cosine_top_k(self, text: str, k: int = 5) -> list[tuple[str, float]]:
        tokens = self._tokenize_chinese(text)
        if not tokens:
            return []
        tf = Counter(tokens)
        total = sum(tf.values()) or 1
        qvec = {
            t: (c / total) * self._idf_global.get(t, 0.0)
            for t, c in tf.items() if t in self._idf_global
        }
        qnorm = sum(v * v for v in qvec.values()) ** 0.5
        if qnorm == 0:
            return []
        scores: list[tuple[str, float]] = []
        for rid, dvec in self._doc_vectors.items():
            dnorm = self._doc_norms[rid]
            if dnorm == 0:
                continue
            dot = 0.0
            for t, qw in qvec.items():
                dw = dvec.get(t)
                if dw:
                    dot += qw * dw
            if dot > 0:
                scores.append((rid, dot / (qnorm * dnorm)))
        scores.sort(key=lambda x: x[1], reverse=True)
        return scores[:k]

    def _local_map(self, hint: str, raw: str) -> tuple[str, str, float, list[tuple[str, str, float]]]:
        """Map hint/raw to (best_rid, best_name, confidence, alternatives).

        confidence is normalized 0-1: alias-exact=1.0, substring=0.95,
        cosine TF-IDF=raw cosine score. alternatives lists close matches for
        conflict detection (rid, name, score).
        """
        alias_hits: list[str] = []
        for source in (hint, raw):
            if not source:
                continue
            for hit in self.alias_matcher.matcher.find(source):
                rid = str(hit.target["responsibility_id"])
                if rid not in alias_hits:
                    alias_hits.append(rid)
        if alias_hits:
            if len(alias_hits) == 1:
                r = self._by_id[alias_hits[0]]
                return alias_hits[0], r["standard_name"], 1.0, []
            alts = [(rid, self._by_id[rid]["standard_name"], 1.0) for rid in alias_hits[1:]]
            return alias_hits[0], self._by_id[alias_hits[0]]["standard_name"], 0.6, alts

        hint_clean = clean(hint) or clean(raw)
        if not hint_clean:
            return "", "", 0.0, []

        sub_hits: list[str] = []
        for r in self.responsibilities:
            name = clean(r.get("standard_name", ""))
            if name and len(name) >= 3 and (name in hint_clean or hint_clean in name):
                rid = str(r["responsibility_id"])
                if rid not in sub_hits:
                    sub_hits.append(rid)
        if sub_hits:
            if len(sub_hits) == 1:
                r = self._by_id[sub_hits[0]]
                return sub_hits[0], r["standard_name"], 0.95, []
            alts = [(rid, self._by_id[rid]["standard_name"], 0.95) for rid in sub_hits[1:]]
            return sub_hits[0], self._by_id[sub_hits[0]]["standard_name"], 0.7, alts

        ranked = self._cosine_top_k(hint_clean, k=5)
        if not ranked:
            return "", "", 0.0, []
        top_rid, top_score = ranked[0]
        alts = [(rid, self._by_id[rid]["standard_name"], score) for rid, score in ranked[1:3]]
        return top_rid, self._by_id[top_rid]["standard_name"], top_score, alts

    # ---- ④ 无候选 mention 的语义兜底（BGE，懒加载 + 守卫降级） ----
    def _ensure_bge(self) -> bool:
        """Lazily load BGE + responsibility embeddings; False if unavailable."""
        if self._bge_ready is not None:
            return bool(self._bge_ready)
        self._bge_ready = False
        try:
            import numpy as np
            from fastembed import TextEmbedding

            names = sorted(
                {str(r.get("standard_name", "")) for r in self.responsibilities if r.get("standard_name")}
            )
            if not names:
                return False
            self._bge_np = np
            self._bge = TextEmbedding(
                model_name="BAAI/bge-small-zh-v1.5",
                cache_dir=str(ROOT / ".cache" / "fastembed"),
            )
            self._resp_names = names
            self._resp_n2i = {
                str(r.get("standard_name", "")): str(r["responsibility_id"])
                for r in self.responsibilities
                if r.get("standard_name")
            }
            vecs = np.asarray(list(self._bge.embed(names)), dtype=np.float32)
            n = np.linalg.norm(vecs, axis=1, keepdims=True)
            n[n == 0] = 1.0
            self._resp_vec = vecs / n
            self._bge_ready = True
        except Exception:
            self._bge_ready = False
        return bool(self._bge_ready)

    def _semantic_candidates(self, text: str, k: int = 3) -> list[tuple[str, str, float]]:
        """Top-k (rid, name, score) responsibilities semantically close to text."""
        if not text or not self._ensure_bge():
            return []
        np = self._bge_np
        q = np.asarray(list(self._bge.embed([text])), dtype=np.float32)
        qn = np.linalg.norm(q, axis=1, keepdims=True)
        qn[qn == 0] = 1.0
        q = q / qn
        sim = (q @ self._resp_vec.T)[0]
        idxs = np.argpartition(-sim, k - 1)[:k]
        out: list[tuple[str, str, float]] = []
        for ix in idxs:
            s = float(sim[ix])
            if s < 0.62:
                continue
            nm = self._resp_names[ix]
            rid = self._resp_n2i.get(nm)
            if rid:
                out.append((rid, nm, s))
        return out

    def _llm_extract(self, title: str, description: str, record_id: str) -> dict[str, Any]:
        """Stage 1: single LLM call to extract responsibility mentions."""
        task = {
            "task_id": record_id,
            "title": clean(title),
            "description": clean(description)[:3000],  # ④ 描述截断 1700→3000，给长 JD 更完整上下文提召回
        }
        task_hash = self.client.task_hash(RESPONSIBILITY_FLASH_SYSTEM, task)
        cached = self.cache.get(task_hash)
        if cached and not cached.get("error"):
            self.api_cached += 1
            return cached.get("result") or {}
        if self.api_called >= self.max_calls:
            self.api_errors.append(f"{record_id}:职责抽取调用次数上限")
            return {}
        estimate = self.client.estimate_request_cost_cny(RESPONSIBILITY_FLASH_SYSTEM, task, 1200)  # ④ 预算估算同步放宽
        if self.api_spent_cny + estimate > self.budget_cny:
            self.api_errors.append(f"{record_id}:职责预算不足")
            return {}
        try:
            result, usage = self.client.call_json(RESPONSIBILITY_FLASH_SYSTEM, task, max_tokens=1200)  # ④ 放宽输出上限，避免长 JD 多职责被截断为空
        except Exception as exc:
            self.api_spent_cny += estimate
            self.api_errors.append(f"{record_id}:extract:{type(exc).__name__}:{exc}")
            self.cache.append({
                "task_hash": task_hash, "task_id": record_id,
                "error": str(exc), "estimated_cost_cny": estimate,
            })
            return {}
        cost = float(usage.get("estimated_cost_cny") or estimate)
        self.api_spent_cny += cost
        self.api_called += 1
        self.cache.append({
            "task_hash": task_hash, "task_id": record_id,
            "result": result, "usage": usage,
        })
        return result or {}

    def _confirm_uncertain(
        self,
        record_id: str,
        uncertain: list[tuple[int, str, str, list[dict[str, Any]]]],
    ) -> dict[int, tuple[str, str, float]]:
        """Stage 3: one batched LLM call to confirm uncertain mentions.

        uncertain: list of (mention_idx, hint, raw, candidates).
        Returns {mention_idx: (responsibility_id, standard_name, confidence)};
        responsibility_id=="NONE" means LLM rejected all candidates.
        """
        if not uncertain:
            return {}
        if self.api_called >= self.max_calls:
            self.api_errors.append(f"{record_id}:确认调用次数上限")
            return {}
        task = {
            "task_id": f"confirm_{record_id}",
            "mentions": [
                {
                    "mention_idx": idx,
                    "raw_responsibility": raw,
                    "normalized_hint": hint,
                    "candidates": cands,
                }
                for idx, hint, raw, cands in uncertain
            ],
        }
        task_hash = self.client.task_hash(RESPONSIBILITY_VERIFY_SYSTEM, task)
        cached = self.verify_cache.get(task_hash) if self.verify_cache else None
        if cached and not cached.get("error"):
            self.verify_cached += 1
            result = cached.get("result") or {}
        else:
            if self.api_called >= self.max_calls:
                self.api_errors.append(f"{record_id}:确认调用次数上限")
                return {}
            estimate = self.client.estimate_request_cost_cny(RESPONSIBILITY_VERIFY_SYSTEM, task, 400)
            if self.api_spent_cny + estimate > self.budget_cny:
                self.api_errors.append(f"{record_id}:确认预算不足")
                return {}
            try:
                result, usage = self.client.call_json(RESPONSIBILITY_VERIFY_SYSTEM, task, max_tokens=400)
            except Exception as exc:
                self.api_spent_cny += estimate
                self.api_errors.append(f"{record_id}:confirm:{type(exc).__name__}:{exc}")
                if self.verify_cache:
                    self.verify_cache.append({
                        "task_hash": task_hash, "task_id": record_id,
                        "error": str(exc), "estimated_cost_cny": estimate,
                    })
                return {}
            cost = float(usage.get("estimated_cost_cny") or estimate)
            self.api_spent_cny += cost
            self.api_called += 1
            self.verify_called += 1
            if self.verify_cache:
                self.verify_cache.append({
                    "task_hash": task_hash, "task_id": record_id,
                    "result": result, "usage": usage,
                })

        confirmed: dict[int, tuple[str, str, float]] = {}
        results = result.get("results") if isinstance(result, dict) else None
        if not isinstance(results, list):
            return {}
        for item in results:
            if not isinstance(item, dict):
                continue
            idx_raw = item.get("mention_idx")
            try:
                idx = int(idx_raw)
            except (TypeError, ValueError):
                continue
            rid = clean(item.get("responsibility_id", ""))
            try:
                conf = float(item.get("confidence") or 0.0)
            except (TypeError, ValueError):
                conf = 0.8
            if rid and rid != "NONE":
                r = self._by_id.get(rid)
                if r:
                    confirmed[idx] = (rid, r["standard_name"], conf)
            else:
                confirmed[idx] = ("NONE", "", conf)
        return confirmed

    def extract(
        self,
        title: str,
        description: str,
        record_id: str = "",
    ) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """Return (mentions, normalized_responsibilities).

        mentions: rich LLM output with level1 / evidence / mapping_confidence.
        normalized_responsibilities: RESP_xxx-mapped items populating
            unique_responsibility_ids for gold alignment.
        """
        result = self._llm_extract(title, description, record_id)
        raw_items = result.get("responsibility_mentions") if isinstance(result, dict) else None
        if not isinstance(raw_items, list):
            raw_items = []

        mentions: list[dict[str, Any]] = []
        normalized_description = clean(description)
        for item in raw_items:
            if not isinstance(item, dict):
                continue
            raw = clean(item.get("raw_responsibility", ""))
            hint = clean(item.get("normalized_hint", "")) or raw
            evidence = clean(item.get("evidence", ""))
            try:
                conf = float(item.get("confidence") or 0.0)
            except (TypeError, ValueError):
                conf = 0.0
            if (
                conf < 0.5
                or not (raw or hint)
                or not evidence
                or evidence not in normalized_description
            ):
                continue
            mentions.append({
                "raw_responsibility": raw,
                "normalized_hint": hint,
                "level1": clean(item.get("level1", "")),
                "evidence": evidence,
                "confidence": round(conf, 4),
                "responsibility_id": "",
                "standard_name": "",
                "mapping_confidence": 0.0,
                "method": "v10_resp_llm_extracted",
            })

        # Stage 2: local mapping for each mention
        uncertain: list[tuple[int, str, str, list[dict[str, Any]]]] = []
        for i, m in enumerate(mentions):
            rid, name, mconf, alts = self._local_map(m["normalized_hint"], m["raw_responsibility"])
            m["responsibility_id"] = rid
            m["standard_name"] = name
            m["mapping_confidence"] = round(mconf, 4)
            m["method"] = "v10_resp_local_alias" if mconf >= 1.0 else (
                "v10_resp_local_substring" if mconf >= 0.9 else (
                    "v10_resp_local_cosine" if rid else "v10_resp_local_nomatch"
                )
            )
            if not rid and not alts:
                # ④ 无候选 → 语义兜底找候选，再交 LLM 确认（保 precision）
                sem = self._semantic_candidates(m["normalized_hint"] or m["raw_responsibility"])
                if not sem:
                    continue  # 语义检索也无候选，丢弃
                alts = [(srid, sname, sscore) for srid, sname, sscore in sem]
                top_rid, top_name, top_score = alts[0]
                if top_score >= 0.82:
                    rid, name, mconf = top_rid, top_name, top_score
            top2 = alts[0][2] if alts else 0.0
            gap = (mconf - top2) if rid else 0.0
            needs_confirm = (
                not rid
                or mconf < self.CONF_CONFIRM_THRESHOLD
                or gap < self.CONF_GAP_THRESHOLD
            )
            if not needs_confirm:
                continue
            candidates: list[dict[str, Any]] = []
            if rid:
                r = self._by_id.get(rid, {})
                candidates.append({
                    "responsibility_id": rid,
                    "standard_name": name,
                    "definition": r.get("definition", ""),
                })
            for arid, aname, _ in alts[:2]:
                r = self._by_id.get(arid, {})
                candidates.append({
                    "responsibility_id": arid,
                    "standard_name": aname,
                    "definition": r.get("definition", ""),
                })
            if candidates:
                uncertain.append((i, m["normalized_hint"], m["raw_responsibility"], candidates))

        # Stage 3: batch-confirm uncertain mentions
        if uncertain:
            confirmed = self._confirm_uncertain(record_id, uncertain)
            for idx, (rid, name, conf) in confirmed.items():
                m = mentions[idx]
                if rid and rid != "NONE":
                    m["responsibility_id"] = rid
                    m["standard_name"] = name
                    m["mapping_confidence"] = round(conf, 4)
                    m["method"] = "v10_resp_llm_local_plus_confirm"
                else:
                    m["responsibility_id"] = ""
                    m["standard_name"] = ""
                    m["method"] = "v10_resp_llm_confirm_rejected"

        normalized: list[dict[str, Any]] = []
        seen_ids: set[str] = set()
        for m in mentions:
            rid = m.get("responsibility_id", "")
            if rid and rid not in seen_ids:
                seen_ids.add(rid)
                normalized.append({
                    "responsibility_id": rid,
                    "standard_name": m["standard_name"],
                    "raw_responsibility": m["raw_responsibility"],
                    "evidence": m["evidence"],
                    "confidence": m["confidence"],
                    "level1": m["level1"],
                    "mapping_confidence": m["mapping_confidence"],
                    "method": m["method"],
                })
        return mentions, normalized

    def api_report(self) -> dict[str, Any]:
        return {
            "called": self.api_called,
            "cache_hits": self.api_cached,
            "confirm_called": self.verify_called,
            "confirm_cache_hits": self.verify_cached,
            "estimated_cost_cny": round(self.api_spent_cny, 6),
            "errors": self.api_errors,
        }


class MainPipeline:
    def __init__(
        self,
        config_path: Path,
        input_sha256: str = "",
        execute_position_api: bool = False,
        position_api_cache: Path | None = None,
        position_api_budget_cny: float = 0.5,
        disable_position_seed: bool = False,
        position_api_max_calls: int = 3,
        execute_scenario_api: bool = False,
        scenario_api_cache: Path | None = None,
        scenario_verify_cache: Path | None = None,
        scenario_api_budget_cny: float = 5.0,
        scenario_api_max_calls: int = 300,
        execute_responsibility_api: bool = False,
        enable_responsibility: bool | None = None,
        responsibility_api_cache: Path | None = None,
        responsibility_api_budget_cny: float = 5.0,
        responsibility_api_max_calls: int = 300,
        enable_local_batch_semantic: bool = False,
    ) -> None:
        self.config_path = config_path
        self.config = read_json(config_path)
        self.position_path = resolve_config_path(self.config["position"]["dictionary"])
        self.skill_dir = resolve_config_path(self.config["skill"]["dictionary_dir"])
        self.responsibility_path = resolve_config_path(self.config["responsibility"]["dictionary"])
        self.scenario_path = resolve_config_path(self.config["scenario"]["dictionary"])
        seed_value = self.config["position"].get("semantic_seed_cache", "")
        self.position_seed_path = resolve_config_path(seed_value) if seed_value and not disable_position_seed else None
        self.position_flash_config_path = resolve_config_path(
            self.config["position"].get("flash_config", "config/llm.deepseek.json")
        )
        position_client = None
        if execute_position_api:
            position_client = DeepSeekJsonClient(DeepSeekConfig.load(self.position_flash_config_path))
        self.position = PositionV14Extractor(
            self.position_path,
            self.position_seed_path,
            semantic_client=position_client,
            api_cache_path=position_api_cache,
            api_budget_cny=position_api_budget_cny,
            api_max_calls=position_api_max_calls,
        )
        self.skill = SkillV32Extractor(self.skill_dir)
        skill_seed_value = self.config["skill"].get("semantic_seed_cache", "")
        expected_input_hash = clean(self.config["skill"].get("semantic_seed_input_sha256"))
        self.skill_seed_path = resolve_config_path(skill_seed_value) if skill_seed_value else None
        self.skill_seed_by_id: dict[str, list[dict[str, str]]] = defaultdict(list)
        if (
            self.skill_seed_path
            and self.skill_seed_path.exists()
            and input_sha256
            and input_sha256 == expected_input_hash
        ):
            for seed_row in read_csv(self.skill_seed_path):
                self.skill_seed_by_id[clean(seed_row.get("test_id"))].append(seed_row)
        responsibility_config = self.config.get("responsibility") or {}
        self.responsibility_enabled = (
            bool(responsibility_config.get("enabled", False))
            if enable_responsibility is None
            else bool(enable_responsibility)
        )
        responsibilities = (
            read_json(self.responsibility_path)["responsibility_taxonomy"]
            if self.responsibility_enabled
            else []
        )
        scenarios = read_json(self.scenario_path)["scenario_dictionary"]
        self.responsibility = TaxonomyExtractor(responsibilities, "responsibility_id")
        self.scenario = TaxonomyExtractor(scenarios, "scenario_id")
        self.local_batch_semantic: LocalBatchSemanticEnhancer | None = None
        local_config = self.config.get("batch_local_semantic") or {}
        if enable_local_batch_semantic and bool(local_config.get("enabled", False)):
            self.local_batch_semantic = LocalBatchSemanticEnhancer(
                position_standards=self.position.standards,
                position_aliases=self.position.aliases_by_id,
                skill_standards=self.skill.standards,
                scenarios=scenarios,
                config=local_config,
            )
        self.scenario_semantic: ScenarioSemanticExtractor | None = None
        if execute_scenario_api:
            scenario_client = DeepSeekJsonClient(DeepSeekConfig.load(self.position_flash_config_path))
            self.scenario_semantic = ScenarioSemanticExtractor(
                scenarios,
                scenario_client,
                scenario_api_cache or (self.config_path.parent / "scenario_semantic_cache.jsonl"),
                budget_cny=scenario_api_budget_cny,
                max_calls=scenario_api_max_calls,
                verify_cache_path=scenario_verify_cache or (self.config_path.parent / "scenario_verify_cache.jsonl"),
            )
        self.responsibility_semantic: ResponsibilitySemanticExtractor | None = None
        if execute_responsibility_api and not self.responsibility_enabled:
            raise ValueError("职责抽取默认不进入主流程；调用职责API前需显式启用职责模块。")
        if execute_responsibility_api:
            resp_client = DeepSeekJsonClient(DeepSeekConfig.load(self.position_flash_config_path))
            responsibility_cache_path = responsibility_api_cache or (
                self.config_path.parent / "responsibility_semantic_cache.jsonl"
            )
            self.responsibility_semantic = ResponsibilitySemanticExtractor(
                responsibilities,
                resp_client,
                responsibility_cache_path,
                budget_cny=responsibility_api_budget_cny,
                max_calls=responsibility_api_max_calls,
                verify_cache_path=responsibility_cache_path.parent / "responsibility_verify_cache.jsonl",
            )

    def transform(self, row: Mapping[str, Any], index: int) -> dict[str, Any]:
        title_value = first(row, ["招聘岗位", "岗位名称", "职位名称", "title", "raw_job_title", "job_title"])
        description_value = first(row, ["职位描述", "岗位描述", "JD文本", "description", "jd_text", "job_description"])
        title = clean(title_value)
        description = clean(description_value)
        analysis_title = clean(first(row, ["analysis_title_zh", "analysis_title"])) or title
        analysis_description = clean(first(row, ["analysis_jd_text_zh", "analysis_jd_text"])) or description
        preserve_original_text = bool(row.get("analysis_jd_text_zh") or row.get("translation_segments"))
        output_title = str(title_value) if preserve_original_text else title
        output_description = str(description_value) if preserve_original_text else description
        company = clean(first(row, ["公司名称", "企业名称", "company", "company_name"]))
        city = clean(first(row, ["工作城市", "城市", "city", "work_city", "location"]))
        region = clean(first(row, ["工作区域", "区域", "region", "work_region"]))
        raw_id = clean(first(row, ["jd_id", "JD_ID", "记录ID", "id", "测试ID"]))
        year_value = first(row, ["year", "年份", "数据年份"])
        try:
            year = int(float(year_value)) if str(year_value).strip() else 0
        except ValueError:
            year = 0
        jd_id = raw_id or "JD_" + hashlib.sha256(f"{year}\x1f{company}\x1f{title}\x1f{description}".encode()).hexdigest()[:16].upper()
        position = self.position.extract(analysis_title, analysis_description, raw_id)
        skills, skill_candidates = self.skill.extract(analysis_description)
        skill_open_entities: list[dict[str, Any]] = []
        if raw_id in self.skill_seed_by_id:
            skills = []
            for item in self.skill_seed_by_id[raw_id]:
                raw_span = clean(item.get("raw_span"))
                confidence = float(item.get("confidence") or 0)
                if confidence < 0.85:
                    continue
                standard_id = clean(item.get("standard_id"))
                if standard_id:
                    standard = self.skill.standards.get(standard_id, {})
                    skills.append({
                        "skill_id": standard_id,
                        "standard_name": clean(item.get("standard_name")),
                        "raw_skill": raw_span,
                        "label_type": clean(item.get("label_type")),
                        "category": clean(standard.get("category_name")),
                        "evidence": raw_span,
                        "confidence": confidence,
                        "method": "v3_2_v3_3_full_semantic_cache",
                        "publication_status": "accepted",
                        "normalization_method": clean(item.get("normalization_method")),
                    })
                else:
                    skill_open_entities.append({
                        "raw_span": raw_span,
                        "normalized_key": clean(item.get("normalized_key")),
                        "label_type": clean(item.get("label_type")),
                        "confidence": confidence,
                        "source": clean(item.get("source")),
                        "reason": clean(item.get("reason")),
                    })
        responsibility_mentions: list[dict[str, Any]] = []
        if not self.responsibility_enabled:
            responsibilities = []
        elif self.responsibility_semantic is not None:
            responsibility_mentions, responsibilities = self.responsibility_semantic.extract(analysis_title, analysis_description, raw_id)
        else:
            responsibilities = self.responsibility.extract(analysis_description, "responsibility", 15)
        if self.scenario_semantic is not None:
            scenarios = self.scenario_semantic.extract(analysis_title, analysis_description, raw_id)
        else:
            scenarios = self.scenario.extract(f"{analysis_title}\n{analysis_description}", "scenario", 8)
        route = route_skill_extraction(
            raw_title=analysis_title,
            jd_text=analysis_description,
            keyword_count=len(skills),
            candidate_only_count=len(skill_candidates),
        )
        translation_segments = row.get("translation_segments") or []
        source_language = clean(row.get("source_language")) or "zh"
        original_evidence_restored = 0
        if translation_segments:
            original_evidence_restored += restore_original_evidence(
                skills, translation_segments, raw_keys=("raw_skill", "standard_name"), source_language=source_language,
            )
            original_evidence_restored += restore_original_evidence(
                responsibilities, translation_segments,
                raw_keys=("raw_responsibility", "standard_name"), source_language=source_language,
            )
            original_evidence_restored += restore_original_evidence(
                scenarios, translation_segments, raw_keys=("raw_scenario", "standard_name"), source_language=source_language,
            )
        return {
            "jd_id": jd_id,
            "source_row_number": index,
            "year": year,
            "company": company,
            "company_name": company,
            "city": city,
            "work_city": city,
            "region": region,
            "salary_min": row.get("salary_min") or row.get("最低月薪"),
            "salary_max": row.get("salary_max") or row.get("最高月薪"),
            "education_requirement": row.get("education_requirement") or row.get("学历要求"),
            "experience_requirement": row.get("experience_requirement") or row.get("要求经验"),
            "raw_job_title": output_title,
            "jd_text": output_description,
            "analysis_title_zh": analysis_title if analysis_title != title else "",
            "analysis_jd_text_zh": analysis_description if analysis_description != description else "",
            "source_language": source_language,
            "language_routing": row.get("language_routing") or {},
            "translation_status": row.get("translation_status") or "not_needed",
            "translation_truncated": bool(row.get("translation_truncated")),
            "translation_segments": translation_segments,
            "original_evidence_restored_count": original_evidence_restored,
            **position,
            "normalized_skills": skills,
            "unique_skill_ids": sorted({item["skill_id"] for item in skills}),
            "unique_skill_names": [item["standard_name"] for item in skills],
            "skill_candidate_only_matches": skill_candidates,
            "skill_open_entities": skill_open_entities,
            "skill_oov_or_unresolved": [],
            "skill_extraction_route": route,
            "normalized_responsibilities": responsibilities,
            "responsibility_mentions": responsibility_mentions,
            "unique_responsibility_ids": sorted({item["responsibility_id"] for item in responsibilities if item.get("responsibility_id")}),
            "unique_responsibility_names": [item["standard_name"] for item in responsibilities if item.get("standard_name")],
            "normalized_scenarios": scenarios,
            "unique_scenario_ids": sorted({item["scenario_id"] for item in scenarios}),
            "unique_scenario_names": [item["standard_name"] for item in scenarios],
            "publish_time": row.get("publish_time"),
            "fetched_at": row.get("fetched_at"),
            "identity_hash": row.get("identity_hash"),
            "content_hash": row.get("content_hash"),
            "source_name": row.get("source_name"),
            "source_type": row.get("source_type"),
            "source_url": row.get("source_url"),
            "source_raw_job_id": row.get("source_raw_job_id"),
            "source_version_id": row.get("source_version_id"),
            "source_version_number": row.get("source_version_number"),
            "source_provenance": row.get("source_provenance") or [],
            "source_count": int(row.get("source_count") or 0),
            "collection_quality": row.get("collection_quality") or {},
            "pipeline_version": self.config["pipeline_version"],
        }

    def asset_hashes(self) -> dict[str, str]:
        files = [
            self.config_path,
            self.position_path,
            self.position_flash_config_path,
            self.responsibility_path,
            self.scenario_path,
            self.skill_dir / "standard_skills.csv",
            self.skill_dir / "skill_aliases.csv",
            self.skill_dir / "surface_match_policies.csv",
            self.skill_dir / "skill_dict.reviewed.json",
        ]
        for optional_name in ("standard_redirects.csv", "expression_decomposition_rules.csv"):
            optional_path = self.skill_dir / optional_name
            if optional_path.exists():
                files.append(optional_path)
        if self.position_seed_path:
            files.append(self.position_seed_path)
        if self.skill_seed_path:
            files.append(self.skill_seed_path)
        hashes: dict[str, str] = {}
        for path in files:
            try:
                label = str(path.relative_to(ROOT)).replace("\\", "/")
            except ValueError:
                # The opt-in English smoke profile may reuse private local
                # dictionaries from a separate runtime root.  Hash those
                # assets without leaking an absolute workstation path.
                identity = hashlib.sha256(str(path.resolve()).encode("utf-8")).hexdigest()[:12]
                label = f"external_runtime_asset/{identity}/{path.name}"
            hashes[label] = sha256(path)
        return hashes

    def enhance_local_batch(self, rows: list[dict[str, Any]]) -> dict[str, Any]:
        if self.local_batch_semantic is None:
            return {
                "enabled": False,
                "available": False,
                "external_api_called": False,
            }
        return self.local_batch_semantic.enhance_rows(rows)


def write_jsonl(path: Path, rows: Iterable[Mapping[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")


def assert_safe_input(path: Path, allow_restricted_input: bool) -> None:
    lowered = {part.casefold() for part in path.resolve().parts}
    if not allow_restricted_input and lowered & FORBIDDEN_INPUT_PARTS:
        raise ValueError("默认禁止使用evaluation/test/gold/raw-out路径；如确为非金标输入需显式传入--allow-restricted-input。")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="挑战杯JD结构化抽取主流程V2")
    parser.add_argument("--input", required=True, help="CSV、JSON或JSONL原始JD")
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--config", default=str(DEFAULT_CONFIG))
    parser.add_argument("--max-records", type=int, default=3)
    parser.add_argument("--allow-large-run", action="store_true")
    parser.add_argument("--resume", action="store_true", help="大批量零LLM流式任务从检查点继续")
    parser.add_argument("--force-streaming", action="store_true", help="强制使用分块流式模式（测试/低内存环境）")
    parser.add_argument(
        "--disable-local-batch-semantic",
        action="store_true",
        help="关闭本地BGE增强，仅保留规则、字典和证据门控；用于可重复的快速消融/回放。",
    )
    parser.add_argument("--allow-restricted-input", action="store_true")
    parser.add_argument(
        "--career-source-export", action="store_true",
        help="输入为 jd-source-hub normalization-record 的离线 JSON/JSONL 导出",
    )
    parser.add_argument("--execute-skill-api", action="store_true")
    parser.add_argument("--execute-position-api", action="store_true")
    parser.add_argument("--execute-scenario-api", action="store_true")
    parser.add_argument("--disable-position-seed", action="store_true")
    parser.add_argument("--position-api-budget-cny", type=float, default=0.5)
    parser.add_argument("--scenario-api-budget-cny", type=float, default=5.0)
    parser.add_argument("--scenario-api-max-calls", type=int, default=300)
    parser.add_argument("--execute-responsibility-api", action="store_true")
    parser.add_argument(
        "--enable-responsibility",
        action="store_true",
        help="显式启用兼容职责抽取；V2默认关闭职责模块",
    )
    parser.add_argument("--responsibility-api-budget-cny", type=float, default=5.0)
    parser.add_argument("--responsibility-api-max-calls", type=int, default=300)
    parser.add_argument("--api-budget-cny", type=float)
    parser.add_argument("--run-discovery", action="store_true")
    parser.add_argument("--run-evolution", action="store_true")
    parser.add_argument("--run-job-heat", action="store_true")
    parser.add_argument("--run-skill-trends", action="store_true")
    parser.add_argument("--target-year", type=int)
    parser.add_argument("--partial-years", nargs="*", type=int, default=[])
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    source_input_path = Path(args.input).resolve()
    assert_safe_input(source_input_path, args.allow_restricted_input)
    if args.max_records < 0:
        raise ValueError("--max-records不能为负数")
    if (args.max_records == 0 or args.max_records > 10) and not args.allow_large_run:
        raise ValueError("超过10条或不限量运行必须显式传入--allow-large-run")
    output_dir = Path(args.output_dir).resolve()
    output_dir.mkdir(parents=True, exist_ok=True)
    config_path = Path(args.config).resolve()
    input_digest = sha256(source_input_path)
    input_path = source_input_path
    acquisition_report: dict[str, Any] | None = None
    if args.career_source_export:
        acquisition_report = adapt_career_source(
            source_input_path,
            output_dir / "acquisition",
            max_records=args.max_records,
        )
        input_path = Path(acquisition_report["output"])
    if args.execute_position_api and (args.max_records == 0 or args.max_records > 3):
        raise ValueError("岗位实时API入口当前只允许最多3条跑通测试。")
    any_external_api = bool(
        args.execute_skill_api
        or args.execute_position_api
        or args.execute_scenario_api
        or args.execute_responsibility_api
    )
    if args.force_streaming and any_external_api:
        raise ValueError("流式大批量模式只支持零LLM/零外部API通道。")
    pipeline = MainPipeline(
        config_path,
        input_digest,
        execute_position_api=args.execute_position_api,
        position_api_cache=output_dir / "position_semantic_cache.jsonl",
        position_api_budget_cny=args.position_api_budget_cny,
        disable_position_seed=args.disable_position_seed,
        position_api_max_calls=min(args.max_records or 3, 3),
        execute_scenario_api=args.execute_scenario_api,
        scenario_api_cache=output_dir / "scenario_semantic_cache.jsonl",
        scenario_verify_cache=output_dir / "scenario_verify_cache.jsonl",
        scenario_api_budget_cny=args.scenario_api_budget_cny,
        scenario_api_max_calls=args.scenario_api_max_calls,
        execute_responsibility_api=args.execute_responsibility_api,
        enable_responsibility=(args.enable_responsibility or args.execute_responsibility_api),
        responsibility_api_cache=output_dir / "responsibility_semantic_cache.jsonl",
        responsibility_api_budget_cny=args.responsibility_api_budget_cny,
        responsibility_api_max_calls=args.responsibility_api_max_calls,
        enable_local_batch_semantic=not any_external_api and not args.disable_local_batch_semantic,
    )
    rows: list[dict[str, Any]] = []
    year_match = re.search(r"20(?:2[0-6])", input_path.name)
    inferred_year = int(year_match.group()) if year_match else 0
    structured_path = output_dir / "structured_jds.jsonl"
    queue_path = output_dir / "skill_open_review_queue.jsonl"
    local_cfg = pipeline.config.get("batch_local_semantic") or {}
    streaming_threshold = int(local_cfg.get("streaming_threshold") or 5000)
    chunk_size = max(1, int(local_cfg.get("chunk_size") or 256))
    streaming_mode = bool(
        args.force_streaming
        or (
            pipeline.local_batch_semantic is not None
            and (args.max_records == 0 or args.max_records > streaming_threshold)
        )
    )
    processed_count = 0
    streaming_counts = Counter()
    queue: list[dict[str, Any]] = []
    checkpoint_path = output_dir / "batch_checkpoint.json"

    def finalize_source_row(transformed: dict[str, Any]) -> None:
        if not transformed["year"] and inferred_year:
            transformed["year"] = inferred_year
            transformed["year_source"] = "input_filename"
        else:
            transformed["year_source"] = "record_field"

    if streaming_mode:
        structured_path.parent.mkdir(parents=True, exist_ok=True)
        resume_from = 0
        previous_local_stats: dict[str, Any] = {}
        if args.resume and checkpoint_path.exists() and structured_path.exists():
            checkpoint = read_json(checkpoint_path)
            if checkpoint.get("input_sha256") != input_digest:
                raise ValueError("检查点输入哈希与本次输入不一致，拒绝续跑。")
            resume_from = int(checkpoint.get("processed_rows") or 0)
            processed_count = resume_from
            streaming_counts.update(checkpoint.get("counts") or {})
            previous_local_stats = dict(checkpoint.get("local_batch_semantic") or {})
            # A crash can happen after a chunk is flushed but before the atomic
            # checkpoint replace.  Align the append-only output to the last
            # committed row so resume never duplicates that chunk.
            aligned_path = structured_path.with_suffix(".resume_aligned.tmp")
            copied_rows = 0
            had_uncommitted_rows = False
            with structured_path.open("r", encoding="utf-8") as source, aligned_path.open(
                "w", encoding="utf-8", newline="\n"
            ) as target:
                for line in source:
                    if copied_rows < resume_from:
                        target.write(line)
                        copied_rows += 1
                    elif line.strip():
                        had_uncommitted_rows = True
            if copied_rows != resume_from:
                aligned_path.unlink(missing_ok=True)
                raise ValueError(
                    f"结构化输出仅有{copied_rows}条，少于检查点{resume_from}条，拒绝续跑。"
                )
            if had_uncommitted_rows:
                aligned_path.replace(structured_path)
            else:
                aligned_path.unlink(missing_ok=True)

        def combined_local_report() -> dict[str, Any]:
            current = pipeline.enhance_local_batch([])
            if not previous_local_stats:
                return current
            merged = dict(current)
            merged["available"] = bool(current.get("available") or previous_local_stats.get("available"))
            for key in (
                "position_bge_published",
                "skill_bge_published",
                "skill_open_retained",
                "scenario_alias_removed",
                "scenario_bge_published",
            ):
                merged[key] = int(previous_local_stats.get(key) or 0) + int(current.get(key) or 0)
            return merged

        def save_checkpoint(last_jd_id: str, complete: bool = False) -> None:
            payload = {
                "status": "complete" if complete else "in_progress",
                "input": str(input_path),
                "input_sha256": input_digest,
                "processed_rows": processed_count,
                "last_jd_id": last_jd_id,
                "counts": dict(streaming_counts),
                "local_batch_semantic": combined_local_report(),
                "structured_output": str(structured_path),
                "external_api_called": False,
            }
            temporary = checkpoint_path.with_suffix(".json.tmp")
            temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
            temporary.replace(checkpoint_path)

        chunk: list[dict[str, Any]] = []
        mode = "a" if resume_from else "w"
        with structured_path.open(mode, encoding="utf-8", newline="\n") as structured_handle:
            for index, raw in enumerate(iter_input(input_path), start=1):
                if index <= resume_from:
                    continue
                if args.max_records and processed_count >= args.max_records:
                    break
                transformed = pipeline.transform(raw, index)
                finalize_source_row(transformed)
                chunk.append(transformed)
                processed_count += 1
                if len(chunk) < chunk_size:
                    continue
                pipeline.enhance_local_batch(chunk)
                for item in chunk:
                    structured_handle.write(json.dumps(item, ensure_ascii=False, separators=(",", ":")) + "\n")
                    streaming_counts.update({
                        "position_pending": int(bool(item["job_is_pending"])),
                        "skills": len(item["normalized_skills"]),
                        "skill_candidates": len(item["skill_candidate_only_matches"]),
                        "responsibilities": len(item["normalized_responsibilities"]),
                        "scenarios": len(item["normalized_scenarios"]),
                    })
                    if len(queue) < 10000 and bool(item["skill_extraction_route"].get("run_flash")):
                        queue.append({
                            "task_id": item["jd_id"],
                            "raw_job_title": item["raw_job_title"],
                            "jd_text": item["jd_text"],
                            "keyword_matches": item["normalized_skills"],
                            **item["skill_extraction_route"],
                        })
                structured_handle.flush()
                save_checkpoint(str(chunk[-1]["jd_id"]))
                chunk.clear()
            if chunk:
                pipeline.enhance_local_batch(chunk)
                for item in chunk:
                    structured_handle.write(json.dumps(item, ensure_ascii=False, separators=(",", ":")) + "\n")
                    streaming_counts.update({
                        "position_pending": int(bool(item["job_is_pending"])),
                        "skills": len(item["normalized_skills"]),
                        "skill_candidates": len(item["skill_candidate_only_matches"]),
                        "responsibilities": len(item["normalized_responsibilities"]),
                        "scenarios": len(item["normalized_scenarios"]),
                    })
                    if len(queue) < 10000 and bool(item["skill_extraction_route"].get("run_flash")):
                        queue.append({
                            "task_id": item["jd_id"],
                            "raw_job_title": item["raw_job_title"],
                            "jd_text": item["jd_text"],
                            "keyword_matches": item["normalized_skills"],
                            **item["skill_extraction_route"],
                        })
                structured_handle.flush()
                save_checkpoint(str(chunk[-1]["jd_id"]))
        save_checkpoint(str(chunk[-1]["jd_id"]) if chunk else str(read_json(checkpoint_path).get("last_jd_id") or ""), complete=True)
        local_batch_report = combined_local_report()
        queue = []
        eligible_queue_count = 0
        for item in iter_input(structured_path):
            if bool((item.get("skill_extraction_route") or {}).get("run_flash")):
                eligible_queue_count += 1
                if len(queue) < 10000:
                    queue.append({
                        "task_id": item["jd_id"],
                        "raw_job_title": item["raw_job_title"],
                        "jd_text": item["jd_text"],
                        "keyword_matches": item["normalized_skills"],
                        **item["skill_extraction_route"],
                    })
        selection = {
            "selected_task_ids": [item["task_id"] for item in queue],
            "selection_mode": "streaming_review_queue_capped",
            "queue_cap": 10000,
            "queue_truncated": eligible_queue_count > len(queue),
        }
    else:
        for index, raw in enumerate(iter_input(input_path), start=1):
            if args.max_records and len(rows) >= args.max_records:
                break
            transformed = pipeline.transform(raw, index)
            finalize_source_row(transformed)
            rows.append(transformed)
        processed_count = len(rows)
        local_batch_report = pipeline.enhance_local_batch(rows)
        write_jsonl(structured_path, rows)
        candidates = [
            {
                "task_id": row["jd_id"],
                "raw_job_title": row["raw_job_title"],
                "jd_text": row["jd_text"],
                "keyword_matches": row["normalized_skills"],
                **row["skill_extraction_route"],
                "flash_high_risk": bool(row["skill_extraction_route"]["run_flash"]),
                "flash_exploration_eligible": bool(row["skill_extraction_route"]["run_embedding"]),
                "exploration_stratum": row["standard_job_name"],
            }
            for row in rows
        ]
        selection = select_flash_task_ids(
            candidates,
            total_rows=len(rows),
            global_max_rate=float(pipeline.config["skill"]["flash_global_max_rate"]),
            high_risk_max_rate=float(pipeline.config["skill"]["flash_high_risk_max_rate"]),
        )
        selected_ids = set(selection["selected_task_ids"])
        queue = [row for row in candidates if row["task_id"] in selected_ids]

    write_jsonl(queue_path, queue)
    (output_dir / "queue_report.json").write_text(
        json.dumps({"input_rows": processed_count, **selection}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    restored_mode = False
    skill_stage_report = ""
    if args.execute_skill_api:
        budget = args.api_budget_cny
        if budget is None:
            budget = float(pipeline.config["skill"]["default_api_budget_cny"])
        restored_mode = pipeline.config["skill"].get("open_extraction") == (
            "keyword_bge_full_flash_selective_pro_threshold_0.85"
        )
        if restored_mode:
            if len(rows) > 3:
                raise ValueError("恢复版实时API入口当前只允许最多3条跑通测试；不得直接扩大运行。")
            restored_output = output_dir / "restored_skill_v33_stage"
            command = [
                sys.executable,
                str(ROOT / "src" / "pipeline" / "run_restored_skill_v33.py"),
                "--input", str(structured_path),
                "--output-dir", str(restored_output),
                "--dictionary-dir", str(pipeline.skill_dir),
                "--max-records", str(len(rows)),
                "--budget-cny", str(min(float(budget), 3.0)),
                "--execute-api",
            ]
            subprocess.run(command, cwd=ROOT, check=True)
            hybrid_path = restored_output / "skill_predictions.jsonl"
            skill_stage_report = str(restored_output / "run_report.json")
        else:
            command = [
                sys.executable,
                str(ROOT / "src" / "preprocessing" / "run_routed_open_skill_pipeline.py"),
                "--queue", str(queue_path),
                "--queue-report", str(output_dir / "queue_report.json"),
                "--output-dir", str(output_dir / "skill_open_stage"),
                "--dictionary-dir", str(pipeline.skill_dir),
                "--budget-cny", str(budget),
                "--pro-max-global-jd-rate", str(pipeline.config["skill"]["pro_global_max_rate"]),
                "--execute-extraction", "--execute-normalization",
            ]
            subprocess.run(command, cwd=ROOT, check=True)
            hybrid_path = output_dir / "skill_open_stage" / "hybrid_skill_outputs.jsonl"
        hybrid_by_id = {
            str(item.get("task_id") or ""): item
            for item in iter_input(hybrid_path)
        }
        for row in rows:
            hybrid = hybrid_by_id.get(row["jd_id"])
            if not hybrid:
                continue
            if restored_mode:
                row["normalized_skills"] = hybrid.get("normalized_skills") or []
                row["skill_open_entities"] = hybrid.get("skill_open_entities") or []
                row["skill_oov_or_unresolved"] = hybrid.get("skill_open_entities") or []
                row["unique_skill_ids"] = sorted({
                    str(item.get("skill_id"))
                    for item in row["normalized_skills"]
                    if item.get("skill_id")
                })
                row["unique_skill_names"] = list(dict.fromkeys(
                    str(item.get("standard_name"))
                    for item in row["normalized_skills"]
                    if item.get("standard_name")
                ))
                row["skill_extraction_route"] = {
                    **row["skill_extraction_route"],
                    "execution_mode": "restored_v3_2_v3_3_full_realtime",
                }
                continue
            row["skill_open_entities"] = hybrid.get("extracted_entities") or []
            row["skill_oov_or_unresolved"] = hybrid.get("oov_or_unresolved_entities") or []
            existing = {item["skill_id"] for item in row["normalized_skills"]}
            for item in hybrid.get("normalized_skills") or []:
                standard_name = str(item.get("standard_name") or "")
                standard_id = pipeline.skill.standard_id_by_name.get(standard_name, "")
                if not standard_id or standard_id in existing:
                    continue
                standard = pipeline.skill.standards[standard_id]
                row["normalized_skills"].append({
                    "skill_id": standard_id,
                    "standard_name": standard_name,
                    "raw_skill": str(item.get("raw_span") or ""),
                    "label_type": standard.get("label_type", ""),
                    "category": standard.get("category_name", ""),
                    "evidence": str(item.get("evidence") or ""),
                    "confidence": float(item.get("normalization_confidence") or 0),
                    "method": "v3_3_routed_flash_bge_pro",
                    "publication_status": "accepted",
                })
                existing.add(standard_id)
            row["unique_skill_ids"] = sorted(existing)
            row["unique_skill_names"] = [item["standard_name"] for item in row["normalized_skills"]]
        write_jsonl(structured_path, rows)

    downstream: dict[str, str] = {}
    if args.run_skill_trends:
        destination = output_dir / "skill_trends"
        command = [
            sys.executable,
            str(ROOT / "src" / "analytics" / "skill_trend_metrics.py"),
            "--normalized-file", str(structured_path),
            "--out-dir", str(destination),
        ]
        subprocess.run(command, cwd=ROOT, check=True)
        downstream["skill_trends"] = str(destination)
    if args.run_job_heat:
        destination = output_dir / "job_heat"
        command = [
            sys.executable,
            str(ROOT / "src" / "analytics" / "job_heat_metrics.py"),
            "--input", str(structured_path),
            "--output-dir", str(destination),
        ]
        if args.partial_years:
            command.extend(["--partial-years", *[str(year) for year in args.partial_years]])
        subprocess.run(command, cwd=ROOT, check=True)
        downstream["job_heat"] = str(destination)
    if args.run_discovery:
        destination = output_dir / "new_job_discovery"
        command = [sys.executable, str(ROOT / "src" / "discovery" / "new_job_discovery.py"), "--input", str(structured_path), "--output-dir", str(destination)]
        if args.target_year:
            command.extend(["--target-year", str(args.target_year)])
        subprocess.run(command, cwd=ROOT, check=True)
        downstream["new_job_discovery"] = str(destination)
        governance_dir = output_dir / "new_job_governance"
        governance_command = [
            sys.executable,
            str(ROOT / "src" / "discovery" / "job_governance_main.py"),
            "--structured-input", str(structured_path),
            "--discovery-dir", str(destination),
            "--output-dir", str(governance_dir),
            "--position-dictionary", str(ROOT / pipeline.config["position"]["dictionary"]),
        ]
        if args.target_year:
            governance_command.extend(["--target-year", str(args.target_year)])
        subprocess.run(governance_command, cwd=ROOT, check=True)
        downstream["new_job_governance_plan"] = str(governance_dir / "governance_plan.json")
    if args.run_evolution:
        destination = output_dir / "job_ability_evolution"
        command = [sys.executable, str(ROOT / "src" / "analytics" / "job_ability_evolution.py"), "--input", str(structured_path), "--output-dir", str(destination)]
        if args.target_year:
            command.extend(["--target-year", str(args.target_year)])
        if args.partial_years:
            command.extend(["--partial-years", *[str(year) for year in args.partial_years]])
        subprocess.run(command, cwd=ROOT, check=True)
        downstream["job_ability_evolution"] = str(destination)

    manifest = {
        "pipeline_version": pipeline.config["pipeline_version"],
        "status": pipeline.config["status"],
        "input": str(source_input_path),
        "processing_input": str(input_path),
        "input_sha256": input_digest,
        "rows_processed": processed_count,
        "api_called": any_external_api,
        "position_api": pipeline.position.api_report(),
        "scenario_api": pipeline.scenario_semantic.api_report() if pipeline.scenario_semantic else {"called": 0, "cache_hits": 0, "estimated_cost_cny": 0.0, "errors": []},
        "responsibility_api": pipeline.responsibility_semantic.api_report() if pipeline.responsibility_semantic else {"called": 0, "cache_hits": 0, "estimated_cost_cny": 0.0, "errors": []},
        "semantic_cache_used": {
            "position": bool(pipeline.position.semantic_seed),
            "skill": bool(pipeline.skill_seed_by_id) and not (args.execute_skill_api and restored_mode),
            "scenario": pipeline.scenario_semantic is not None,
            "responsibility": pipeline.responsibility_semantic is not None,
        },
        "skill_output_source": (
            "restored_v3_2_v3_3_realtime_api"
            if args.execute_skill_api and restored_mode
            else "routed_api" if args.execute_skill_api else "local_or_frozen_cache"
        ),
        "local_batch_semantic": local_batch_report,
        "streaming": {
            "enabled": streaming_mode,
            "chunk_size": chunk_size if streaming_mode else 0,
            "review_queue_cap": 10000 if streaming_mode else len(queue),
        },
        "gold_used": False,
        "large_run_authorized": bool(args.allow_large_run),
        "acquisition": acquisition_report or {
            "contract": "direct_raw_input",
            "external_requests_made": False,
        },
        "asset_sha256": pipeline.asset_hashes(),
        "counts": {
            "position_pending": streaming_counts["position_pending"] if streaming_mode else sum(row["job_is_pending"] for row in rows),
            "skills": streaming_counts["skills"] if streaming_mode else sum(len(row["normalized_skills"]) for row in rows),
            "skill_candidates": streaming_counts["skill_candidates"] if streaming_mode else sum(len(row["skill_candidate_only_matches"]) for row in rows),
            "responsibilities": streaming_counts["responsibilities"] if streaming_mode else sum(len(row["normalized_responsibilities"]) for row in rows),
            "scenarios": streaming_counts["scenarios"] if streaming_mode else sum(len(row["normalized_scenarios"]) for row in rows),
            "skill_open_queue": len(queue),
        },
        "outputs": {
            "structured_jds": str(structured_path),
            "skill_open_review_queue": str(queue_path),
            **({"skill_stage_report": skill_stage_report} if skill_stage_report else {}),
            **downstream,
        },
        "workflow": {
            "stages": pipeline.config.get("workflow", {}).get("stages", []),
            "audited_module_destinations": pipeline.config.get("workflow", {}).get("audited_module_destinations", []),
            "deferred_last": pipeline.config.get("workflow", {}).get("deferred_last", []),
            "new_job_governance_execution": "not_requested; discovery_only_generates_review_tasks",
        },
        "evaluation_warnings": {
            key: pipeline.config[key].get("evaluation_warning", "")
            for key in ("position", "skill", "responsibility", "scenario")
        },
    }
    manifest_path = output_dir / "run_manifest.json"
    manifest_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(manifest, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
