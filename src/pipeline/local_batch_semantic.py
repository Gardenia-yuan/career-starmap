#!/usr/bin/env python3
"""Zero-LLM semantic enhancement for large JD batches.

BGE is used only for local candidate retrieval.  A candidate is published only
when it clears both an absolute similarity threshold and a top-1/top-2 margin;
otherwise it remains pending or review-only.  No network/API client is used.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any, Mapping, Sequence

import numpy as np


ROOT = Path(__file__).resolve().parents[2]
MODEL_NAME = "BAAI/bge-small-zh-v1.5"

GENERIC_SCENARIO_EVIDENCE: dict[str, tuple[str, ...]] = {
    "SCENE_V53_F5B4683F": ("推荐系统", "推荐算法", "个性化推荐", "召回", "排序模型", "ctr", "推荐模型"),
    "SCENE_003": ("智能制造", "工业互联网", "工业视觉", "生产", "工艺", "设备", "产线", "工厂", "制造业"),
    "SCENE_008": ("教育", "教学", "课程", "学生", "教师", "培训", "学校", "学习平台"),
    "SCENE_009": ("医疗", "医学", "临床", "患者", "疾病", "医院", "医学影像", "健康管理"),
    "SCENE_006": ("金融", "银行", "保险", "信贷", "风控", "量化交易", "证券", "支付"),
    "SCENE_016": ("机器人", "机械臂", "ros", "具身", "智能装备"),
    "SCENE_015": ("网络安全", "信息安全", "通信网络", "威胁检测", "安全运营", "5g", "基站", "通信协议"),
    "SCENE_007": ("电商", "广告投放", "精准营销", "新零售", "营销自动化", "零售平台"),
    "SCENE_V54_F6D98479": ("搜索引擎", "智能搜索", "站内搜索", "互联网搜索", "检索排序"),
}

SHORT_ASCII = re.compile(r"^[A-Za-z][A-Za-z0-9+.#_-]{0,7}$")
TECHNICAL_OPEN = re.compile(
    r"[A-Za-z][A-Za-z0-9+.#_-]{1,}|算法|模型|框架|数据库|协议|芯片|雷达|视觉|学习|推理|训练|部署|仿真|控制|优化"
)


def _norm_matrix(matrix: np.ndarray) -> np.ndarray:
    lengths = np.linalg.norm(matrix, axis=1, keepdims=True)
    lengths[lengths == 0] = 1.0
    return matrix / lengths


def _clean(value: Any) -> str:
    return re.sub(r"\s+", " ", str(value or "")).strip()


def _key(value: Any) -> str:
    return re.sub(r"[^0-9a-z\u4e00-\u9fff+#.]", "", _clean(value).casefold())


def _phrases(text: str, limit: int = 60) -> list[str]:
    triggers = re.compile(r"熟悉|掌握|精通|了解|使用|具备|拥有|经验|能力|包括|例如|如|优先|要求|负责")
    leading = re.compile(r"^(?:至少|能够|能|可|有|对|在|基于|使用|熟悉|掌握|精通|了解|具备|拥有|负责|完成|进行|从事|相关|一种|一类|常用|主流)+")
    trailing = re.compile(r"(?:等|相关|经验|能力|者优先|优先|开发者|工程师|进行开发|进行调试)$")
    result: list[str] = []
    for sentence in re.split(r"[\n。；;！？!?]", text):
        sentence = _clean(sentence)
        if not sentence or not triggers.search(sentence):
            continue
        for piece in re.split(r"[、，,]|(?:\s+或\s+)|(?:\s+和\s+)|(?:\s+以及\s+)", sentence):
            piece = re.sub(r"^\s*\d+[.、）)]\s*", "", piece)
            piece = trailing.sub("", leading.sub("", piece).strip(" ：:")).strip(" ：:")
            if 2 <= len(_key(piece)) <= 36 and piece not in {"相关技术", "相关知识", "工作"}:
                result.append(piece)
    return list(dict.fromkeys(result))[:limit]


class LocalBatchSemanticEnhancer:
    def __init__(
        self,
        *,
        position_standards: Sequence[Mapping[str, Any]],
        position_aliases: Mapping[str, Sequence[Mapping[str, Any]]],
        skill_standards: Mapping[str, Mapping[str, Any]],
        scenarios: Sequence[Mapping[str, Any]],
        config: Mapping[str, Any],
    ) -> None:
        self.config = dict(config)
        self.enabled = bool(self.config.get("enabled", True))
        self.available = False
        self.error = ""
        self.model: Any = None
        self.position_standards = [dict(row) for row in position_standards]
        self.position_by_id = {str(row["standard_position_id"]): row for row in self.position_standards}
        self.skill_standards = {str(key): dict(value) for key, value in skill_standards.items()}
        self.scenarios = [dict(row) for row in scenarios]
        self.scenario_by_id = {str(row["scenario_id"]): row for row in self.scenarios}
        self.cache_dir = ROOT / str(self.config.get("cache_dir", ".cache/local_batch_semantic"))

        self.position_prototype_names: list[str] = []
        self.position_prototype_ids: list[str] = []
        for standard in self.position_standards:
            sid = str(standard["standard_position_id"])
            values = [str(standard["standard_position_name"])]
            values.extend(
                str(item.get("alias_name") or "")
                for item in position_aliases.get(sid, [])
                if str(item.get("alias_name") or "")
            )
            for value in list(dict.fromkeys(values))[:20]:
                self.position_prototype_names.append(value)
                self.position_prototype_ids.append(sid)

        self.skill_ids = sorted(self.skill_standards)
        self.skill_names = [str(self.skill_standards[sid].get("standard_name") or "") for sid in self.skill_ids]
        self.scenario_ids = [str(row["scenario_id"]) for row in self.scenarios]
        self.scenario_documents = [
            "；".join(
                value for value in (
                    str(row.get("standard_name") or ""),
                    str(row.get("definition") or ""),
                    "、".join(str(x) for x in (row.get("aliases") or [])[:12]),
                ) if value
            )
            for row in self.scenarios
        ]
        self.position_matrix: np.ndarray | None = None
        self.skill_matrix: np.ndarray | None = None
        self.scenario_matrix: np.ndarray | None = None
        self.position_decision_cache: dict[str, list[tuple[str, float]]] = {}
        self.skill_decision_cache: dict[str, tuple[str, float, float] | None] = {}
        self.stats = {
            "position_bge_published": 0,
            "skill_bge_published": 0,
            "skill_open_retained": 0,
            "scenario_alias_removed": 0,
            "scenario_bge_published": 0,
        }

    def _load_model(self) -> bool:
        if self.available:
            return True
        if self.error or not self.enabled:
            return False
        try:
            from fastembed import TextEmbedding

            self.cache_dir.mkdir(parents=True, exist_ok=True)
            self.model = TextEmbedding(
                model_name=str(self.config.get("embedding_model", MODEL_NAME)),
                cache_dir=str(ROOT / ".cache" / "fastembed"),
                lazy_load=True,
            )
            self.position_matrix = self._cached_matrix("position_prototypes", self.position_prototype_names)
            self.skill_matrix = self._cached_matrix("skill_names", self.skill_names)
            self.scenario_matrix = self._cached_matrix("scenario_documents", self.scenario_documents)
            self.available = True
        except Exception as exc:
            self.error = f"{type(exc).__name__}: {exc}"
            self.available = False
        return self.available

    def _cached_matrix(self, name: str, values: Sequence[str]) -> np.ndarray:
        fingerprint = hashlib.sha256(
            json.dumps(list(values), ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        ).hexdigest()
        matrix_path = self.cache_dir / f"{name}.npy"
        meta_path = self.cache_dir / f"{name}.json"
        if matrix_path.exists() and meta_path.exists():
            meta = json.loads(meta_path.read_text(encoding="utf-8"))
            if meta.get("sha256") == fingerprint and int(meta.get("count") or 0) == len(values):
                return np.load(matrix_path)
        matrix = _norm_matrix(np.asarray(list(self.model.embed(list(values))), dtype=np.float32))
        np.save(matrix_path, matrix)
        meta_path.write_text(
            json.dumps({"sha256": fingerprint, "count": len(values), "model": MODEL_NAME}, indent=2) + "\n",
            encoding="utf-8",
        )
        return matrix

    def _encode(self, values: Sequence[str]) -> np.ndarray:
        return _norm_matrix(np.asarray(list(self.model.embed(list(values))), dtype=np.float32))

    @staticmethod
    def _top_two(scores: np.ndarray) -> tuple[int, float, float]:
        if scores.size == 1:
            return 0, float(scores[0]), 0.0
        indexes = np.argpartition(-scores, 1)[:2]
        indexes = indexes[np.argsort(-scores[indexes])]
        return int(indexes[0]), float(scores[indexes[0]]), float(scores[indexes[1]])

    def _enhance_positions(self, rows: list[dict[str, Any]]) -> None:
        targets = [row for row in rows if bool(row.get("job_is_pending"))]
        if not targets:
            return
        queries = [_clean(row.get("raw_job_title")) for row in targets]
        unseen_queries = list(dict.fromkeys(query for query in queries if query not in self.position_decision_cache))
        if unseen_queries:
            matrix = self._encode(unseen_queries) @ self.position_matrix.T
            for query, scores in zip(unseen_queries, matrix):
                best_by_id: dict[str, float] = {}
                for index, score in enumerate(scores):
                    sid = self.position_prototype_ids[index]
                    best_by_id[sid] = max(best_by_id.get(sid, -1.0), float(score))
                self.position_decision_cache[query] = sorted(
                    best_by_id.items(), key=lambda item: (-item[1], item[0])
                )
        min_score = float(self.config.get("position_min_similarity", 0.84))
        min_margin = float(self.config.get("position_min_margin", 0.035))
        for row, query in zip(targets, queries):
            ranked = self.position_decision_cache[query]
            if not ranked:
                continue
            sid, score = ranked[0]
            second = ranked[1][1] if len(ranked) > 1 else 0.0
            if score < min_score or score - second < min_margin:
                row["position_local_candidates"] = [
                    {"standard_job_id": rid, "standard_job_name": self.position_by_id[rid]["standard_position_name"], "similarity": round(value, 4)}
                    for rid, value in ranked[:5]
                ]
                continue
            target = self.position_by_id[sid]
            row.update({
                "standard_job_id": sid,
                "standard_job_name": target["standard_position_name"],
                "job_normalization_confidence": round(score, 4),
                "job_normalization_method": "LOCAL_BGE_HIGH_CONFIDENCE",
                "job_normalization_rule": "LOCAL_BGE_ABSOLUTE_AND_MARGIN_GATE",
                "job_normalization_reason": f"本地BGE岗位候选通过阈值：top1={score:.4f}, margin={score-second:.4f}",
                "job_is_pending": False,
            })
            self.stats["position_bge_published"] += 1

    def _enhance_skills(self, rows: list[dict[str, Any]]) -> None:
        phrases_by_row: list[list[str]] = []
        all_phrases: list[str] = []
        for row in rows:
            existing_surfaces = {_key(item.get("raw_skill")) for item in row.get("normalized_skills") or []}
            phrases = [p for p in _phrases(_clean(row.get("jd_text"))) if _key(p) not in existing_surfaces]
            phrases_by_row.append(phrases)
            all_phrases.extend(phrases)
        unique = list(dict.fromkeys(all_phrases))
        if not unique:
            return
        min_score = float(self.config.get("skill_min_similarity", 0.90))
        min_margin = float(self.config.get("skill_min_margin", 0.07))
        unseen_phrases = [phrase for phrase in unique if phrase not in self.skill_decision_cache]
        if unseen_phrases:
            scores = self._encode(unseen_phrases) @ self.skill_matrix.T
            for phrase, row_scores in zip(unseen_phrases, scores):
                index, score, second = self._top_two(row_scores)
                sid = self.skill_ids[index]
                standard_name = self.skill_names[index]
                unsafe_short = bool(SHORT_ASCII.fullmatch(_clean(phrase))) and _key(phrase) != _key(standard_name)
                self.skill_decision_cache[phrase] = (
                    None
                    if unsafe_short or score < min_score or score - second < min_margin
                    else (sid, score, second)
                )

        for row, phrases in zip(rows, phrases_by_row):
            existing = {str(item.get("skill_id")) for item in row.get("normalized_skills") or [] if item.get("skill_id")}
            open_keys = {_key(item.get("raw_span")) for item in row.get("skill_open_entities") or []}
            retained_open_for_row = 0
            for phrase in phrases:
                decision = self.skill_decision_cache.get(phrase)
                if decision:
                    sid, score, second = decision
                    if sid in existing:
                        continue
                    standard = self.skill_standards[sid]
                    row.setdefault("normalized_skills", []).append({
                        "skill_id": sid,
                        "standard_name": standard.get("standard_name", ""),
                        "raw_skill": phrase,
                        "label_type": standard.get("label_type", ""),
                        "category": standard.get("category_name", ""),
                        "evidence": phrase,
                        "confidence": round(score, 4),
                        "method": "local_bge_high_confidence",
                        "normalization_method": "bge_vector_local_batch",
                        "normalization_similarity": round(score, 4),
                        "publication_status": "accepted",
                    })
                    existing.add(sid)
                    self.stats["skill_bge_published"] += 1
                elif (
                    retained_open_for_row < 12
                    and len(_key(phrase)) <= 24
                    and TECHNICAL_OPEN.search(phrase)
                    and _key(phrase) not in open_keys
                ):
                    row.setdefault("skill_open_entities", []).append({
                        "raw_span": phrase,
                        "normalized_key": _key(phrase),
                        "label_type": "open_skill_candidate",
                        "confidence": 0.0,
                        "source": "local_phrase_candidate",
                        "reason": "local_bge_below_publication_threshold",
                    })
                    open_keys.add(_key(phrase))
                    retained_open_for_row += 1
                    self.stats["skill_open_retained"] += 1
            row["unique_skill_ids"] = sorted(existing)
            row["unique_skill_names"] = list(dict.fromkeys(
                str(item.get("standard_name")) for item in row.get("normalized_skills") or [] if item.get("standard_name")
            ))
            row["skill_oov_or_unresolved"] = list(row.get("skill_open_entities") or [])

    def _scenario_has_evidence(self, sid: str, text: str, raw_alias: str = "") -> bool:
        lowered = text.casefold()
        required = GENERIC_SCENARIO_EVIDENCE.get(sid)
        if required:
            return any(term.casefold() in lowered for term in required)
        alias = _clean(raw_alias)
        return len(_key(alias)) >= 3

    def _enhance_scenarios(self, rows: list[dict[str, Any]]) -> None:
        unresolved: list[dict[str, Any]] = []
        for row in rows:
            text = f"{row.get('raw_job_title', '')}\n{row.get('jd_text', '')}"
            kept = []
            for item in row.get("normalized_scenarios") or []:
                sid = str(item.get("scenario_id") or "")
                if self._scenario_has_evidence(sid, text, str(item.get("raw_scenario") or "")):
                    kept.append(item)
                else:
                    self.stats["scenario_alias_removed"] += 1
            row["normalized_scenarios"] = kept
            if not kept:
                unresolved.append(row)
            row["unique_scenario_ids"] = sorted({str(item.get("scenario_id")) for item in kept if item.get("scenario_id")})
            row["unique_scenario_names"] = [str(item.get("standard_name")) for item in kept if item.get("standard_name")]

        if not unresolved or not bool(self.config.get("scenario_bge_fallback", True)):
            return
        queries = [f"{row.get('raw_job_title', '')}；{str(row.get('jd_text') or '')[:900]}" for row in unresolved]
        matrix = self._encode(queries) @ self.scenario_matrix.T
        min_score = float(self.config.get("scenario_min_similarity", 0.88))
        min_margin = float(self.config.get("scenario_min_margin", 0.06))
        for row, row_scores in zip(unresolved, matrix):
            index, score, second = self._top_two(row_scores)
            sid = self.scenario_ids[index]
            text = f"{row.get('raw_job_title', '')}\n{row.get('jd_text', '')}"
            if score < min_score or score - second < min_margin or not self._scenario_has_evidence(sid, text, self.scenario_by_id[sid].get("standard_name", "")):
                continue
            scenario = self.scenario_by_id[sid]
            item = {
                "scenario_id": sid,
                "standard_name": scenario.get("standard_name", ""),
                "raw_scenario": scenario.get("standard_name", ""),
                "evidence": "",
                "confidence": round(score, 4),
                "method": "local_bge_high_confidence_with_evidence_gate",
            }
            row["normalized_scenarios"] = [item]
            row["unique_scenario_ids"] = [sid]
            row["unique_scenario_names"] = [str(scenario.get("standard_name") or "")]
            self.stats["scenario_bge_published"] += 1

    def enhance_rows(self, rows: list[dict[str, Any]]) -> dict[str, Any]:
        if not rows or not self._load_model():
            return self.report()
        self._enhance_positions(rows)
        self._enhance_skills(rows)
        self._enhance_scenarios(rows)
        for row in rows:
            row["local_batch_semantic"] = {
                "enabled": True,
                "model": str(self.config.get("embedding_model", MODEL_NAME)),
                "external_api_called": False,
            }
        return self.report()

    def report(self) -> dict[str, Any]:
        return {
            "enabled": self.enabled,
            "available": self.available,
            "model": str(self.config.get("embedding_model", MODEL_NAME)),
            "external_api_called": False,
            "error": self.error,
            **self.stats,
        }
