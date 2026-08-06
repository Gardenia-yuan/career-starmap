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
from typing import Any, Iterable, Iterator, Mapping, Sequence

import numpy as np


ROOT = Path(__file__).resolve().parents[2]
sys.path.append(str(ROOT / "src"))

from preprocessing.skill_extraction_router import (  # noqa: E402
    route_skill_extraction,
    select_flash_task_ids,
)
from common.deepseek_client import DeepSeekConfig, DeepSeekJsonClient, JsonlCache  # noqa: E402
from acquisition.career_source_adapter import adapt_file as adapt_career_source  # noqa: E402


DEFAULT_CONFIG = ROOT / "config" / "main_pipeline_candidate_v1.json"
FORBIDDEN_INPUT_PARTS = {"evaluation", "test", "gold", "raw-out"}
GENERIC_DIRECT_SKILL_SURFACES = {
    "人工智能", "算法", "常用算法", "计算", "计算机", "数学", "安全",
    "网络", "线程", "消息", "高性能", "并发", "研发", "工作流",
}

POSITION_FLASH_SYSTEM = """你是岗位解析器的闭集语义归一模块。根据JD标题、完整JD和候选标准岗位，输出唯一主要岗位。

本任务不是新岗位发现，只允许两种结论：
1. EXISTING：从candidate_details中选择一个已有标准岗位；
2. REVIEW：候选信息不足、职责混合或无法可靠区分时转人工复核。

判定要求：
1. BGE分数仅表示候选召回排序，不代表最终答案。
2. 依据JD中占比最高的实际职责、主要工作产出和稳定能力要求，比较候选岗位的定义、核心职责与核心技能。
3. 不因候选是专业岗位或宽泛岗位而预设优先级；选择能够最好覆盖JD主要职责的标准岗位。
4. 标题中的行业、技术方向、职级、地区、工具和项目代号不能单独决定岗位。
5. 禁止创造候选列表之外的岗位名称，禁止输出NEW_POSITION。

严格输出JSON：{"decision":"EXISTING|REVIEW","target_standard_position_id":"","confidence":0.0,"rationale":""}。
rationale需简要说明JD主要职责以及为何选择该候选；REVIEW时说明无法可靠判断的原因。"""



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
    """Closed-set position normalizer using pure BGE retrieval plus an LLM chooser.

    Candidate ordering uses only BGE cosine similarity. It intentionally does not
    use Dice scores, exact-alias bonuses, positive/negative keyword weights,
    BROAD_FALLBACK penalties, hard-alias direct output, or boundary post-rules.
    """

    MODEL_NAME = "BAAI/bge-small-zh-v1.5"
    TITLE_WEIGHT = 0.35
    DESCRIPTION_WEIGHT = 0.65
    DEFAULT_TOP_K = 12
    _bge_model: Any = None

    @classmethod
    def _get_bge_model(cls) -> Any:
        if cls._bge_model is not None:
            return cls._bge_model
        try:
            from fastembed import TextEmbedding
            cache_dir = Path(__file__).resolve().parents[2] / ".cache" / "fastembed"

            class _FastEmbedAdapter:
                def __init__(self) -> None:
                    self.model = TextEmbedding(
                        PositionV14Extractor.MODEL_NAME,
                        cache_dir=str(cache_dir),
                        lazy_load=True,
                    )

                def encode(self, texts: Sequence[str], **_: Any) -> np.ndarray:
                    matrix = np.asarray(list(self.model.embed(list(texts))), dtype=np.float32)
                    return matrix / np.maximum(
                        np.linalg.norm(matrix, axis=1, keepdims=True),
                        1e-12,
                    )

            cls._bge_model = _FastEmbedAdapter()
        except ImportError:
            from sentence_transformers import SentenceTransformer

            cls._bge_model = SentenceTransformer(cls.MODEL_NAME)
        return cls._bge_model

    @classmethod
    def _encode(cls, texts: Sequence[str]) -> np.ndarray:
        if not texts:
            return np.empty((0, 0), dtype=np.float32)
        matrix = cls._get_bge_model().encode(list(texts), normalize_embeddings=True)
        if hasattr(matrix, "cpu"):
            matrix = matrix.cpu().numpy()
        matrix = np.asarray(matrix, dtype=np.float32)
        return matrix / np.maximum(np.linalg.norm(matrix, axis=1, keepdims=True), 1e-12)

    @staticmethod
    def _title_variant(title: str) -> str:
        value = re.sub(r"\b(?:j|mj)\d+\b", " ", clean(title), flags=re.I)
        value = re.sub(
            r"[（(][^（）()]*(?:招聘|急招|五险|薪资)[^（）()]*[）)]",
            " ",
            value,
            flags=re.I,
        )
        return clean(value)

    @staticmethod
    def _description_variant(description: str, limit: int = 2600) -> str:
        value = clean(description)
        if len(value) <= limit:
            return value
        # Preserve both the beginning and the end because JD requirements often
        # appear after the responsibility section.
        head = int(limit * 0.62)
        return clean(value[:head] + " …… " + value[-(limit - head):])

    @staticmethod
    def _normalize_alias_rows(data: Mapping[str, Any]) -> dict[str, list[dict[str, Any]]]:
        """Support both legacy top-level aliases and v1.6 nested aliases."""
        aliases_by_id: dict[str, list[dict[str, Any]]] = defaultdict(list)
        top_level = data.get("aliases")
        if isinstance(top_level, list):
            for row in top_level:
                if not isinstance(row, Mapping):
                    continue
                if row.get("audit_decision") == "REMOVE_NOISE":
                    continue
                standard_id = clean(row.get("standard_position_id"))
                alias_name = clean(row.get("alias_name"))
                if standard_id and alias_name:
                    aliases_by_id[standard_id].append(dict(row))
            return aliases_by_id

        for standard in data.get("standards", []):
            if not isinstance(standard, Mapping):
                continue
            standard_id = clean(standard.get("standard_position_id"))
            for alias in standard.get("aliases") or []:
                if isinstance(alias, Mapping):
                    alias_name = clean(alias.get("alias_name") or alias.get("name"))
                    row = dict(alias)
                else:
                    alias_name = clean(alias)
                    row = {}
                if not standard_id or not alias_name:
                    continue
                row.update({
                    "standard_position_id": standard_id,
                    "alias_name": alias_name,
                    "match_level": clean(row.get("match_level")) or "CANDIDATE_ALIAS",
                })
                aliases_by_id[standard_id].append(row)
        return aliases_by_id

    def __init__(
        self,
        path: Path,
        semantic_seed_path: Path | None = None,
        semantic_client: DeepSeekJsonClient | None = None,
        api_cache_path: Path | None = None,
        api_budget_cny: float = 0.5,
        api_max_calls: int = 3,
        candidate_top_k: int = DEFAULT_TOP_K,
    ) -> None:
        data = read_json(path)
        standards = [
            row for row in data.get("standards", [])
            if isinstance(row, Mapping)
            and clean(row.get("standard_position_id"))
            and clean(row.get("standard_position_name"))
            and clean(row.get("status")).casefold() not in {"inactive", "excluded", "removed"}
        ]
        if not standards:
            raise ValueError("岗位字典中没有可用的standards。")

        self.dictionary_path = path
        self.dictionary_version = clean((data.get("metadata") or {}).get("dictionary_version"))
        self.standards = standards
        self.by_name = {clean(row["standard_position_name"]): row for row in standards}
        self.by_id = {clean(row["standard_position_id"]): row for row in standards}
        self.aliases_by_id = self._normalize_alias_rows(data)
        hard_alias_targets: dict[str, set[str]] = defaultdict(set)
        for standard_id, rows in self.aliases_by_id.items():
            for row in rows:
                if clean(row.get("match_level")).upper() != "HARD_ALIAS":
                    continue
                alias_key = norm(row.get("alias_name"))
                if alias_key:
                    hard_alias_targets[alias_key].add(standard_id)
        self.hard_aliases = {
            alias: next(iter(targets))
            for alias, targets in hard_alias_targets.items()
            if len(targets) == 1
        }
        self.candidate_top_k = max(1, int(candidate_top_k))

        self.semantic_client = semantic_client
        self.api_cache = JsonlCache(api_cache_path) if api_cache_path else None
        self.api_budget_cny = max(0.0, float(api_budget_cny))
        self.api_max_calls = max(0, int(api_max_calls))
        self.api_called = 0
        self.api_cached = 0
        self.api_spent_cny = 0.0
        self.api_errors: list[str] = []

        # Historical position seeds are disabled by default by the CLI. When they
        # are explicitly enabled, only prior EXISTING decisions are replayed;
        # NEW_POSITION is never accepted in this closed-set version.
        self.semantic_seed: dict[str, dict[str, Any]] = {}
        if semantic_seed_path and semantic_seed_path.exists():
            payload = read_json(semantic_seed_path)
            for row in payload.get("rows", []):
                test_id = clean(row.get("test_id"))
                if test_id and clean(row.get("decision")).upper() == "EXISTING":
                    self.semantic_seed[test_id] = row

        self._bge_matrix: np.ndarray | None = None
        self._bge_ids: list[str] = []
        self._standard_texts: list[str] = []
        self._init_bge()

    def _standard_retrieval_text(self, standard: Mapping[str, Any]) -> str:
        standard_id = clean(standard.get("standard_position_id"))
        aliases = [
            clean(row.get("alias_name"))
            for row in self.aliases_by_id.get(standard_id, [])
            if clean(row.get("alias_name"))
        ]
        # Limit alias text so standards with large historical alias pools do not
        # dominate merely because they contain many surface forms.
        alias_text = "；".join(dict.fromkeys(aliases[:20]))[:520]
        fields = [
            f"标准岗位：{clean(standard.get('standard_position_name'))}",
            f"岗位族：{clean(standard.get('position_family_name'))}",
            f"定义：{clean(standard.get('core_definition') or standard.get('definition'))}",
            f"核心职责：{clean(standard.get('core_responsibility_profile'))}",
            f"核心技能：{clean(standard.get('core_skill_profile'))}",
        ]
        if alias_text:
            fields.append(f"常见名称：{alias_text}")
        return "。".join(part for part in fields if part.split("：", 1)[-1])

    def _init_bge(self) -> None:
        cache_dir = Path(__file__).resolve().parents[2] / ".cache" / "bge_position_closed_set"
        cache_dir.mkdir(parents=True, exist_ok=True)
        self._bge_ids = [clean(row["standard_position_id"]) for row in self.standards]
        self._standard_texts = [self._standard_retrieval_text(row) for row in self.standards]
        cache_payload = {
            "model": self.MODEL_NAME,
            "dictionary_version": self.dictionary_version,
            "title_weight": self.TITLE_WEIGHT,
            "description_weight": self.DESCRIPTION_WEIGHT,
            "standards": list(zip(self._bge_ids, self._standard_texts)),
        }
        cache_hash = hashlib.sha256(
            json.dumps(cache_payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()[:20]
        matrix_path = cache_dir / f"emb_{cache_hash}.npy"
        order_path = cache_dir / f"ord_{cache_hash}.json"
        if matrix_path.exists() and order_path.exists():
            cached_ids = json.loads(order_path.read_text(encoding="utf-8"))
            matrix = np.load(matrix_path)
            if cached_ids == self._bge_ids and matrix.shape[0] == len(self._bge_ids):
                self._bge_matrix = np.asarray(matrix, dtype=np.float32)
                return

        self._bge_matrix = self._encode(self._standard_texts)
        np.save(matrix_path, self._bge_matrix)
        order_path.write_text(
            json.dumps(self._bge_ids, ensure_ascii=False),
            encoding="utf-8",
        )

    def _ranked_candidates(self, title: str, description: str) -> list[dict[str, Any]]:
        if self._bge_matrix is None or not self._bge_ids:
            return []

        title_text = self._title_variant(title) or clean(title)
        description_text = self._description_variant(description)
        query_texts = [
            f"职位标题：{title_text}",
            f"职位描述：{description_text}" if description_text else f"职位标题：{title_text}",
        ]
        query_matrix = self._encode(query_texts)
        title_sims = query_matrix[0] @ self._bge_matrix.T
        description_sims = query_matrix[1] @ self._bge_matrix.T
        combined = self.TITLE_WEIGHT * title_sims + self.DESCRIPTION_WEIGHT * description_sims

        ranked: list[dict[str, Any]] = []
        for index, standard_id in enumerate(self._bge_ids):
            standard = self.by_id[standard_id]
            aliases = [
                clean(row.get("alias_name"))
                for row in self.aliases_by_id.get(standard_id, [])
                if clean(row.get("alias_name"))
            ][:20]
            ranked.append({
                "id": standard_id,
                "name": clean(standard.get("standard_position_name")),
                "family": clean(standard.get("position_family_name")),
                "score": round(float(combined[index]), 6),
                "bge_score": round(float(combined[index]), 6),
                "title_bge_score": round(float(title_sims[index]), 6),
                "description_bge_score": round(float(description_sims[index]), 6),
                "core_definition": clean(standard.get("core_definition") or standard.get("definition")),
                "core_responsibility_profile": clean(standard.get("core_responsibility_profile")),
                "core_skill_profile": clean(standard.get("core_skill_profile")),
                "aliases": aliases,
            })
        return sorted(ranked, key=lambda row: row["bge_score"], reverse=True)

    def _position(
        self,
        name: str,
        method: str,
        reason: str,
        confidence: float,
        candidates: Sequence[Mapping[str, Any]],
        rule: str = "CLOSED_SET_EXISTING",
    ) -> dict[str, Any]:
        row = self.by_name[name]
        return {
            "standard_job_id": clean(row["standard_position_id"]),
            "standard_job_name": name,
            "job_normalization_confidence": max(0.0, min(1.0, float(confidence))),
            "job_normalization_method": method,
            "job_normalization_rule": rule,
            "job_normalization_reason": clean(reason),
            "job_is_pending": False,
            "job_candidate_details": list(candidates),
        }

    @staticmethod
    def _pending(
        reason: str,
        candidates: Sequence[Mapping[str, Any]],
        method: str = "BGE_CLOSED_SET_PENDING",
        confidence: float = 0.0,
    ) -> dict[str, Any]:
        return {
            "standard_job_id": "",
            "standard_job_name": "未输出/无法判断",
            "job_normalization_confidence": max(0.0, min(1.0, float(confidence))),
            "job_normalization_method": method,
            "job_normalization_rule": "PENDING_REVIEW",
            "job_normalization_reason": clean(reason),
            "job_is_pending": True,
            "job_candidate_details": list(candidates),
        }

    def _api_result(
        self,
        record_id: str,
        title: str,
        description: str,
        candidates: Sequence[Mapping[str, Any]],
    ) -> dict[str, Any] | None:
        if self.semantic_client is None or self.api_cache is None:
            return None
        task = {
            "task_id": record_id,
            "title": clean(title),
            "description": self._description_variant(description),
            "candidate_details": list(candidates),
        }
        task_hash = self.semantic_client.task_hash(POSITION_FLASH_SYSTEM, task)
        cached = self.api_cache.get(task_hash)
        result: Mapping[str, Any] | None = None
        method = "V16_BGE_LLM_RUNTIME_CACHE"
        if cached and not cached.get("error"):
            result = cached.get("result") or {}
            self.api_cached += 1
        elif self.api_called < self.api_max_calls:
            estimate = self.semantic_client.estimate_request_cost_cny(POSITION_FLASH_SYSTEM, task, 700)
            if self.api_spent_cny + estimate > self.api_budget_cny:
                self.api_errors.append(f"{record_id}:预算不足")
                return self._pending("岗位API预算不足，已保留BGE候选供人工复核。", candidates)
            try:
                result, usage = self.semantic_client.call_json(
                    POSITION_FLASH_SYSTEM,
                    task,
                    max_tokens=700,
                )
                cost = float(usage.get("estimated_cost_cny") or estimate)
                self.api_spent_cny += cost
                self.api_called += 1
                self.api_cache.append({
                    "task_hash": task_hash,
                    "task_id": record_id,
                    "result": result,
                    "usage": usage,
                    "position_mode": "closed_set_bge_llm",
                })
                method = "V16_BGE_LLM_FLASH"
            except Exception as exc:
                self.api_spent_cny += estimate
                self.api_errors.append(f"{record_id}:{type(exc).__name__}:{exc}")
                self.api_cache.append({
                    "task_hash": task_hash,
                    "task_id": record_id,
                    "error": str(exc),
                    "estimated_cost_cny": estimate,
                    "position_mode": "closed_set_bge_llm",
                })
                return self._pending("岗位语义API调用失败，已保留BGE候选供人工复核。", candidates)

        if not result:
            return None
        if isinstance(result.get("results"), list):
            result = next(
                (
                    row for row in result["results"]
                    if clean(row.get("test_id") or row.get("task_id")) == record_id
                ),
                result["results"][0] if result["results"] else {},
            )

        decision = clean(result.get("decision")).upper()
        target_id = clean(
            result.get("target_standard_position_id")
            or result.get("standard_position_id")
            or result.get("target_id")
        )
        confidence = max(0.0, min(1.0, float(result.get("confidence") or 0)))
        reason = clean(result.get("rationale") or result.get("reason"))
        candidate_ids = {clean(row.get("id")) for row in candidates}

        if decision == "EXISTING" and target_id in candidate_ids and target_id in self.by_id:
            name = clean(self.by_id[target_id]["standard_position_name"])
            return self._position(name, method, reason, confidence, candidates)
        if decision == "REVIEW":
            return self._pending(
                reason or "LLM认为候选间无法可靠区分。",
                candidates,
                method=method,
                confidence=confidence,
            )

        # Includes NEW_POSITION, an out-of-candidate target, malformed JSON, etc.
        return self._pending(
            "闭集岗位归一禁止NEW_POSITION或候选集外岗位；该结果已转人工复核。"
            + (f" 原因：{reason}" if reason else ""),
            candidates,
            method=method,
            confidence=confidence,
        )

    def _seed_result(
        self,
        record_id: str,
        title: str,
        candidates: Sequence[Mapping[str, Any]],
    ) -> dict[str, Any] | None:
        row = self.semantic_seed.get(clean(record_id))
        if not row or clean(row.get("title")) != clean(title):
            return None
        target_name = clean(row.get("target_standard_position_name"))
        if target_name not in self.by_name:
            return None
        return self._position(
            target_name,
            "V16_EXISTING_SEMANTIC_SEED",
            "显式启用后复用同一标题的历史EXISTING语义结果；闭集模式不复用NEW_POSITION。",
            float(row.get("confidence") or 0),
            candidates,
        )

    def extract(self, title: str, description: str, record_id: str = "") -> dict[str, Any]:
        hard_target_id = self.hard_aliases.get(norm(title))
        if hard_target_id in self.by_id:
            name = clean(self.by_id[hard_target_id]["standard_position_name"])
            return self._position(
                name,
                "V13_HARD_ALIAS_LOCAL",
                "岗位标题唯一命中已审核强别名。",
                1.0,
                [],
                rule="V13_HARD_EXACT",
            )
        candidates = self._ranked_candidates(title, description)[: self.candidate_top_k]
        seeded = self._seed_result(record_id, title, candidates)
        if seeded is not None:
            return seeded
        result = self._api_result(record_id, title, description, candidates)
        if result is not None:
            return result
        return self._pending(
            "已完成纯BGE候选排序，但未取得闭集LLM判定结果。",
            candidates,
            method="NO_SEMANTIC_POSITION_RESULT",
        )

    def api_report(self) -> dict[str, Any]:
        return {
            "mode": "closed_set_bge_llm",
            "candidate_top_k": self.candidate_top_k,
            "title_weight": self.TITLE_WEIGHT,
            "description_weight": self.DESCRIPTION_WEIGHT,
            "called": self.api_called,
            "cache_hits": self.api_cached,
            "estimated_cost_cny": round(self.api_spent_cny, 6),
            "errors": self.api_errors,
        }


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
            candidate_top_k=int(self.config["position"].get("candidate_top_k", 12)),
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
        responsibilities = read_json(self.responsibility_path)["responsibility_taxonomy"]
        scenarios = read_json(self.scenario_path)["scenario_dictionary"]
        self.responsibility = TaxonomyExtractor(responsibilities, "responsibility_id")
        self.scenario = TaxonomyExtractor(scenarios, "scenario_id")

    def transform(self, row: Mapping[str, Any], index: int) -> dict[str, Any]:
        title = clean(first(row, ["招聘岗位", "岗位名称", "职位名称", "title", "raw_job_title", "job_title"]))
        description = clean(first(row, ["职位描述", "岗位描述", "JD文本", "description", "jd_text", "job_description"]))
        company = clean(first(row, ["公司名称", "企业名称", "company", "company_name"]))
        raw_id = clean(first(row, ["jd_id", "JD_ID", "记录ID", "id", "测试ID"]))
        year_value = first(row, ["year", "年份", "数据年份"])
        try:
            year = int(float(year_value)) if str(year_value).strip() else 0
        except ValueError:
            year = 0
        jd_id = raw_id or "JD_" + hashlib.sha256(f"{year}\x1f{company}\x1f{title}\x1f{description}".encode()).hexdigest()[:16].upper()
        position = self.position.extract(title, description, raw_id)
        skills, skill_candidates = self.skill.extract(description)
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
        responsibilities = self.responsibility.extract(description, "responsibility", 15)
        scenarios = self.scenario.extract(f"{title}\n{description}", "scenario", 8)
        route = route_skill_extraction(
            raw_title=title,
            jd_text=description,
            keyword_count=len(skills),
            candidate_only_count=len(skill_candidates),
        )
        return {
            "jd_id": jd_id,
            "source_row_number": index,
            "year": year,
            "company": company,
            "company_name": company,
            "raw_job_title": title,
            "jd_text": description,
            **position,
            "normalized_skills": skills,
            "unique_skill_ids": sorted({item["skill_id"] for item in skills}),
            "unique_skill_names": [item["standard_name"] for item in skills],
            "skill_candidate_only_matches": skill_candidates,
            "skill_open_entities": skill_open_entities,
            "skill_oov_or_unresolved": [],
            "skill_extraction_route": route,
            "normalized_responsibilities": responsibilities,
            "unique_responsibility_ids": sorted({item["responsibility_id"] for item in responsibilities}),
            "unique_responsibility_names": [item["standard_name"] for item in responsibilities],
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
        return {str(path.relative_to(ROOT)).replace("\\", "/"): sha256(path) for path in files}


def write_jsonl(path: Path, rows: Iterable[Mapping[str, Any]]) -> None:
    with path.open("w", encoding="utf-8", newline="\n") as handle:
        for row in rows:
            handle.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")


def assert_safe_input(path: Path, allow_restricted_input: bool) -> None:
    lowered = {part.casefold() for part in path.resolve().parts}
    if not allow_restricted_input and lowered & FORBIDDEN_INPUT_PARTS:
        raise ValueError("默认禁止使用evaluation/test/gold/raw-out路径；如确为非金标输入需显式传入--allow-restricted-input。")


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="挑战杯JD结构化候选主流程V1")
    parser.add_argument("--input", required=True, help="CSV、JSON或JSONL原始JD")
    parser.add_argument("--output-dir", required=True)
    parser.add_argument("--config", default=str(DEFAULT_CONFIG))
    parser.add_argument("--max-records", type=int, default=3)
    parser.add_argument("--allow-large-run", action="store_true")
    parser.add_argument("--allow-restricted-input", action="store_true")
    parser.add_argument(
        "--career-source-export", action="store_true",
        help="输入为 jd-source-hub normalization-record 的离线 JSON/JSONL 导出",
    )
    parser.add_argument("--execute-skill-api", action="store_true")
    parser.add_argument("--execute-position-api", action="store_true")
    position_seed_group = parser.add_mutually_exclusive_group()
    position_seed_group.add_argument(
        "--enable-position-seed",
        action="store_true",
        help="显式启用历史EXISTING岗位语义缓存；默认关闭以保证纯BGE+LLM评测。",
    )
    position_seed_group.add_argument(
        "--disable-position-seed",
        action="store_true",
        help=argparse.SUPPRESS,
    )
    parser.add_argument("--position-api-budget-cny", type=float, default=0.5)
    parser.add_argument(
        "--position-api-max-calls",
        type=int,
        default=3,
        help="岗位LLM最大调用数；超过3次需同时传入--allow-large-run。",
    )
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
    if args.position_api_max_calls < 0:
        raise ValueError("--position-api-max-calls不能为负数")
    if args.execute_position_api and args.position_api_max_calls > 3 and not args.allow_large_run:
        raise ValueError("岗位API调用超过3次必须显式传入--allow-large-run。")
    pipeline = MainPipeline(
        config_path,
        input_digest,
        execute_position_api=args.execute_position_api,
        position_api_cache=output_dir / "position_semantic_cache.jsonl",
        position_api_budget_cny=args.position_api_budget_cny,
        disable_position_seed=(not args.enable_position_seed) or args.disable_position_seed,
        position_api_max_calls=(
            min(args.max_records, args.position_api_max_calls)
            if args.max_records
            else args.position_api_max_calls
        ),
    )
    rows = []
    year_match = re.search(r"20(?:2[0-6])", input_path.name)
    inferred_year = int(year_match.group()) if year_match else 0
    for index, raw in enumerate(iter_input(input_path), start=1):
        if args.max_records and len(rows) >= args.max_records:
            break
        transformed = pipeline.transform(raw, index)
        if not transformed["year"] and inferred_year:
            transformed["year"] = inferred_year
            transformed["year_source"] = "input_filename"
        else:
            transformed["year_source"] = "record_field"
        rows.append(transformed)
    structured_path = output_dir / "structured_jds.jsonl"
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
    queue_path = output_dir / "skill_open_review_queue.jsonl"
    write_jsonl(queue_path, queue)
    (output_dir / "queue_report.json").write_text(
        json.dumps({"input_rows": len(rows), **selection}, ensure_ascii=False, indent=2) + "\n",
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
        "rows_processed": len(rows),
        "api_called": bool(args.execute_skill_api or args.execute_position_api),
        "position_api": pipeline.position.api_report(),
        "semantic_cache_used": {
            "position": bool(pipeline.position.semantic_seed),
            "skill": bool(pipeline.skill_seed_by_id) and not (args.execute_skill_api and restored_mode),
        },
        "skill_output_source": (
            "restored_v3_2_v3_3_realtime_api"
            if args.execute_skill_api and restored_mode
            else "routed_api" if args.execute_skill_api else "local_or_frozen_cache"
        ),
        "gold_used": False,
        "large_run_authorized": bool(args.allow_large_run),
        "acquisition": acquisition_report or {
            "contract": "direct_raw_input",
            "external_requests_made": False,
        },
        "asset_sha256": pipeline.asset_hashes(),
        "counts": {
            "position_pending": sum(row["job_is_pending"] for row in rows),
            "skills": sum(len(row["normalized_skills"]) for row in rows),
            "skill_candidates": sum(len(row["skill_candidate_only_matches"]) for row in rows),
            "responsibilities": sum(len(row["normalized_responsibilities"]) for row in rows),
            "scenarios": sum(len(row["normalized_scenarios"]) for row in rows),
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
