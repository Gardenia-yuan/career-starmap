"""Keyword -> vector candidates -> DeepSeek Flash/Pro skill extraction evaluation.

Prediction input is restricted to job title and job description. Gold columns are
read only in the final evaluation phase.
"""

from __future__ import annotations

import argparse
import asyncio
import csv
import hashlib
import json
import os
import re
import unicodedata
import urllib.error
import urllib.request
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable

import numpy as np


ROOT = Path(__file__).resolve().parent
DICT = Path(
    os.getenv(
        "SKILL_DICTIONARY_DIR",
        str(ROOT / "skill_dictionary_evolution_v3_2_contextual_match_policy"),
    )
)
TEST = Path(
    os.getenv(
        "SKILL_TEST_CSV",
        str(
            ROOT
            / "outputs"
            / "semantic_normalization_v3_0"
            / "NEWTEST_skill_entity_gold_v5_repaired.csv"
        ),
    )
)
OUT = Path(
    os.getenv(
        "SKILL_EVAL_OUTPUT_DIR",
        str(ROOT / "outputs" / "tiered_skill_extraction_v3_2_contextual_policy"),
    )
)
CACHE = OUT / "cache"
FLASH_CACHE = CACHE / "flash"
PRO_CACHE = CACHE / "pro"
RESCUE_CACHE = CACHE / "low_confidence_review"
PREPARED = OUT / "prepared_candidates.json"
FLASH_OUTPUT = OUT / "flash_predictions.json"
PRO_OUTPUT = OUT / "pro_predictions.json"
FINAL_OUTPUT = OUT / "tiered_predictions.json"
ATOMIC_OUTPUT = OUT / "tiered_predictions_atomic_boundary.json"
FLASH_ONLY_OUTPUT = OUT / "tiered_predictions_flash_atomic_prompt.json"
RESCUE_OUTPUT = OUT / "low_confidence_review_predictions.json"
RESCUED_FINAL_OUTPUT = OUT / "tiered_predictions_generalized_review.json"
EVAL_OUTPUT = OUT / "evaluation_summary.json"
MODEL_NAME = "BAAI/bge-small-zh-v1.5"
FLASH_MODEL = os.getenv("DEEPSEEK_FLASH_MODEL", "deepseek-v4-flash")
PRO_MODEL = os.getenv("DEEPSEEK_PRO_MODEL", "deepseek-v4-pro")
BASE_URL = os.getenv("DEEPSEEK_BASE_URL", "https://api.deepseek.com")
DEFAULT_CONFIDENCE = 0.85
LOW_CONFIDENCE_REVIEW_MIN = 0.70
PRO_REVIEW_LIMIT = 50
LIST_SEPARATOR = re.compile(r"(?:[/、，,;；]|\s+(?:或|和|及|以及)\s+)")
AMBIGUOUS_SHORT_LATIN = {
    "ai",
    "bi",
    "cv",
    "dl",
    "it",
    "ml",
    "tf",
}
ENUMERABLE_ATOMIC_CATEGORIES = {
    "AI框架与计算库",
    "云计算、容器与虚拟化",
    "开发运维工具",
    "操作系统与系统软件",
    "编程语言",
    "机器人与自动驾驶",
    "数据库与数据存储",
}
INACTIVE_SURFACE_STATUSES = {"inactive", "deprecated", "rejected", "noise", "disabled"}


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open("r", encoding="utf-8-sig", newline="") as handle:
        return list(csv.DictReader(handle))


def write_csv(path: Path, rows: list[dict[str, Any]], fields: list[str]) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(rows)


def clean(value: Any) -> str:
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", str(value or ""))).strip()


def norm(value: Any) -> str:
    text = clean(value).casefold()
    kept = []
    for char in text:
        category = unicodedata.category(char)
        if char in "+#./-":
            kept.append(char)
        elif char == "_" or char.isspace():
            continue
        elif category.startswith("L") or category.startswith("N"):
            kept.append(char)
    return "".join(kept)


def normalize_matrix(matrix: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    norms[norms == 0] = 1
    return matrix / norms


def load_dictionary() -> dict[str, Any]:
    all_standards = read_csv(DICT / "standard_skills.csv")
    aliases = read_csv(DICT / "skill_aliases.csv")
    mappings = read_csv(DICT / "skill_mappings.csv")
    standards = [
        row
        for row in all_standards
        if clean(row.get("status")).lower() not in INACTIVE_SURFACE_STATUSES
    ]
    standard_by_id = {row["standard_id"]: row for row in all_standards}
    policy_path = DICT / "surface_match_policies.csv"
    surface_match_policies = {}
    if policy_path.exists():
        for row in read_csv(policy_path):
            if clean(row.get("status") or "active").lower() != "active":
                continue
            key = norm(row.get("surface") or row.get("normalized_key"))
            if key:
                surface_match_policies[key] = row
    redirect_path = DICT / "standard_redirects.csv"
    redirect_map = {
        row["old_standard_id"]: row["new_standard_id"]
        for row in read_csv(redirect_path)
        if row.get("status", "active") == "active"
    } if redirect_path.exists() else {}

    def resolve_standard_id(standard_id: str) -> str:
        seen = set()
        current = standard_id
        while current in redirect_map and current not in seen:
            seen.add(current)
            current = redirect_map[current]
        return current

    surface_index: dict[str, dict[str, Any]] = {}

    def add_surface(name: str, standard_id: str, source: str, label_type: str = "") -> None:
        standard_id = resolve_standard_id(standard_id)
        key = norm(name)
        if not key:
            return
        entry = surface_index.setdefault(
            key, {"surfaces": set(), "standard_ids": set(), "sources": set(), "types": set()}
        )
        entry["surfaces"].add(clean(name))
        entry["standard_ids"].add(standard_id)
        entry["sources"].add(source)
        if label_type:
            entry["types"].add(label_type)
        if standard_id in standard_by_id:
            entry["types"].update(
                part
                for part in standard_by_id[standard_id]["label_types"].split("|")
                if part
            )

    for row in standards:
        add_surface(row["standard_name"], row["standard_id"], "standard")
    for row in aliases:
        if clean(row.get("status")).lower() in INACTIVE_SURFACE_STATUSES:
            continue
        add_surface(row["alias_name"], row["standard_id"], "alias")
    for row in mappings:
        add_surface(
            row["raw_skill_name"], row["standard_id"], "mapping", row["label_type"]
        )

    serial_surface = {}
    for key, entry in surface_index.items():
        serial_surface[key] = {
            "surfaces": sorted(entry["surfaces"], key=lambda x: (-len(x), x)),
            "standard_ids": sorted(entry["standard_ids"]),
            "sources": sorted(entry["sources"]),
            "types": sorted(entry["types"]),
            "match_policy": clean(
                surface_match_policies.get(key, {}).get("match_policy") or "direct"
            ),
        }
    dictionary = {
        "standards": standards,
        "standard_by_id": standard_by_id,
        "surface_index": serial_surface,
        "redirect_map": redirect_map,
        "resolve_standard_id": resolve_standard_id,
        "surface_match_policies": surface_match_policies,
    }
    expression_decompositions: dict[str, list[str]] = {}
    for entry in serial_surface.values():
        for surface in entry["surfaces"]:
            component_ids = decompose_expression_to_standard_ids(
                surface, dictionary
            )
            if len(component_ids) >= 2:
                expression_decompositions[norm(surface)] = component_ids
    explicit_rules_path = DICT / "expression_decomposition_rules.csv"
    if explicit_rules_path.exists():
        for row in read_csv(explicit_rules_path):
            if row.get("status", "active") != "active":
                continue
            component_ids = [
                resolve_standard_id(sid.strip())
                for sid in row.get("component_standard_ids", "").split("|")
                if resolve_standard_id(sid.strip()) in standard_by_id
            ]
            if len(component_ids) >= 2:
                expression_decompositions[
                    norm(row.get("surface") or row.get("expression_key"))
                ] = list(dict.fromkeys(component_ids))
    dictionary["expression_decompositions"] = expression_decompositions
    return dictionary


def decompose_expression_to_standard_ids(
    surface: str, dictionary: dict[str, Any]
) -> list[str]:
    """Map an enumerable expression to multiple existing atomic standard IDs."""
    surface = clean(surface)
    if not surface or not LIST_SEPARATOR.search(surface):
        return []
    parts = [
        clean(part)
        for part in re.split(
            r"(?:[/、，,;；]|\s*(?:或|和|及|以及)\s*)", surface
        )
        if clean(part)
    ]
    if len(parts) < 2:
        return []
    component_ids: list[str] = []
    for part in parts:
        part_key = norm(part)
        candidates = []
        exact = dictionary["surface_index"].get(part_key)
        if exact:
            candidates.extend(exact["standard_ids"])
        atomic = [
            sid
            for sid in candidates
            if sid in dictionary["standard_by_id"]
            and dictionary["standard_by_id"][sid]["category_name"]
            in ENUMERABLE_ATOMIC_CATEGORIES
            and not LIST_SEPARATOR.search(
                dictionary["standard_by_id"][sid]["standard_name"]
            )
        ]
        if not atomic:
            return []
        component_ids.append(atomic[0])
    return list(dict.fromkeys(component_ids))


def valid_boundary(text: str, start: int, end: int, surface: str) -> bool:
    # Latin/digit skills need token boundaries; Chinese skills can occur in compounds.
    if re.fullmatch(r"[A-Za-z0-9_+#./-]+", surface):
        before = text[start - 1] if start > 0 else ""
        after = text[end] if end < len(text) else ""
        if before and (before.isascii() and (before.isalnum() or before == "_")):
            return False
        if after and (after.isascii() and (after.isalnum() or after == "_")):
            return False
    if len(norm(surface)) == 1:
        return surface in {"C", "R"} and surface == text[start:end]
    return True


def keyword_candidates(text: str, dictionary: dict[str, Any]) -> list[dict[str, Any]]:
    lowered = text.casefold()
    found: list[dict[str, Any]] = []
    for key, entry in dictionary["surface_index"].items():
        # Use the longest display surface as the search spelling. Alternate spellings
        # sharing the same normalized key are still found case-insensitively.
        for surface in entry["surfaces"]:
            needle = surface.casefold()
            start = 0
            while True:
                index = lowered.find(needle, start)
                if index < 0:
                    break
                end = index + len(needle)
                if valid_boundary(text, index, end, surface):
                    found.append(
                        {
                            "span": text[index:end],
                            "start": index,
                            "end": end,
                            "standard_ids": entry["standard_ids"][:5],
                            "standard_names": [
                                dictionary["standard_by_id"][sid]["standard_name"]
                                for sid in entry["standard_ids"][:5]
                            ],
                            "types": entry["types"],
                            "match_source": "|".join(entry["sources"]),
                            "match_policy": entry.get("match_policy", "direct"),
                            "categories": sorted(
                                {
                                    dictionary["standard_by_id"][sid][
                                        "category_name"
                                    ]
                                    for sid in entry["standard_ids"][:5]
                                    if sid in dictionary["standard_by_id"]
                                }
                            ),
                            "canonical_standard_ids": [
                                sid
                                for sid in entry["standard_ids"][:5]
                                if norm(
                                    dictionary["standard_by_id"][sid][
                                        "standard_name"
                                    ]
                                )
                                == norm(text[index:end])
                            ],
                        }
                    )
                start = index + max(1, len(needle))
            # A normalized group only needs one spelling that occurs.
            if any(norm(row["span"]) == key for row in found[-3:]):
                break

    # Prefer long matches, but retain canonical atoms inside list expressions
    # (C/C++, PyTorch/TensorFlow) and canonical forms inside aliases that map to
    # the same standard (Linux inside Linux系统). Those atoms are needed for
    # strict entity-boundary output and must not be hidden from the LLM.
    found.sort(key=lambda r: (r["start"], -(r["end"] - r["start"])))
    selected: list[dict[str, Any]] = []
    seen = set()
    for row in found:
        key = norm(row["span"])
        if key in seen:
            continue
        containers = [
            parent
            for parent in selected
            if row["start"] >= parent["start"] and row["end"] <= parent["end"]
        ]
        if containers:
            canonical = bool(row["canonical_standard_ids"])
            same_standard = any(
                set(row["standard_ids"]) & set(parent["standard_ids"])
                for parent in containers
            )
            inside_list = any(LIST_SEPARATOR.search(parent["span"]) for parent in containers)
            if not canonical or not (same_standard or inside_list):
                continue
        selected.append(row)
        seen.add(key)
    for row in selected:
        row["force_direct"] = is_force_direct_candidate(row)
    return selected[:120]


def is_force_direct_candidate(candidate: dict[str, Any]) -> bool:
    """Conservatively identify explicit atomic hard skills safe to retain."""
    if candidate.get("match_policy", "direct") != "direct":
        return False
    if "hard_skill" not in candidate.get("types", []):
        return False
    if not candidate.get("canonical_standard_ids"):
        return False
    span = clean(candidate.get("span"))
    if not span or LIST_SEPARATOR.search(span):
        return False
    # Automatic retention is intentionally limited to technical names containing
    # Latin letters. Broad Chinese concepts still require contextual review.
    if not re.search(r"[A-Za-z]", span):
        return False
    key = norm(span)
    if key in AMBIGUOUS_SHORT_LATIN:
        return False
    if len(key) == 1:
        return span in {"C", "R"}
    return len(key) >= 2


TRIGGERS = re.compile(
    r"(?:熟悉|掌握|精通|了解|使用|具备|拥有|经验|能力|包括|例如|如|优先|要求|负责)"
)
LEADING = re.compile(
    r"^(?:至少|能够|能|可|有|对|在|基于|使用|熟悉|掌握|精通|了解|具备|拥有|负责|完成|进行|从事|相关|一种|一类|常用|主流)+"
)
TRAILING = re.compile(
    r"(?:等|相关|经验|能力|者优先|优先|开发者|工程师|进行开发|进行调试)$"
)


def phrase_candidates(text: str) -> list[str]:
    candidates: list[str] = []
    for sentence in re.split(r"[\n。；;！？!?]", text):
        sentence = clean(sentence)
        if not sentence or not TRIGGERS.search(sentence):
            continue
        pieces = re.split(r"[、，,]|(?:\s+或\s+)|(?:\s+和\s+)|(?:\s+以及\s+)", sentence)
        for piece in pieces:
            piece = re.sub(r"^\s*\d+[.、）)]\s*", "", piece)
            piece = LEADING.sub("", piece).strip(" ：:")
            piece = TRAILING.sub("", piece).strip(" ：:")
            if 2 <= len(norm(piece)) <= 45 and piece not in {"相关技术", "相关知识", "工作"}:
                candidates.append(piece)
        # Text after “如/例如” often contains a slash- or comma-separated skill list.
        for example in re.findall(r"(?:如|例如)([^。；;]{2,100})", sentence):
            for piece in re.split(r"[、，,]", example):
                piece = clean(piece).strip("()（） ")
                if 2 <= len(norm(piece)) <= 35:
                    candidates.append(piece)
    return list(dict.fromkeys(candidates))[:80]


def load_model():
    try:
        from sentence_transformers import SentenceTransformer

        return SentenceTransformer(MODEL_NAME, local_files_only=True, device="cpu")
    except ImportError:
        # The maintained project runtime uses the much smaller ONNX-backed
        # fastembed package.  The cached model is the same BGE-small-zh-v1.5
        # family and keeps the restored pipeline runnable without PyTorch.
        from fastembed import TextEmbedding

        class FastEmbedAdapter:
            def __init__(self) -> None:
                cache_dir = Path(__file__).resolve().parents[3] / ".cache" / "fastembed"
                self.model = TextEmbedding(
                    model_name="BAAI/bge-small-zh-v1.5",
                    cache_dir=str(cache_dir),
                    lazy_load=True,
                )

            def encode(self, texts, **_: Any) -> np.ndarray:
                matrix = np.asarray(list(self.model.embed(list(texts))), dtype=np.float32)
                lengths = np.linalg.norm(matrix, axis=1, keepdims=True)
                return matrix / np.maximum(lengths, 1e-12)

        return FastEmbedAdapter()


def standard_embeddings(dictionary: dict[str, Any], model) -> tuple[np.ndarray, list[str]]:
    matrix_path = CACHE / "standard_name_embeddings_bge_small_zh_v1_5.npy"
    order_path = CACHE / "standard_name_embedding_order.json"
    ids = [row["standard_id"] for row in dictionary["standards"]]
    names = [row["standard_name"] for row in dictionary["standards"]]
    expected_hash = hashlib.sha256(
        json.dumps(list(zip(ids, names)), ensure_ascii=False).encode("utf-8")
    ).hexdigest()
    if matrix_path.exists() and order_path.exists():
        meta = json.loads(order_path.read_text(encoding="utf-8"))
        if meta.get("hash") == expected_hash and meta.get("standard_ids") == ids:
            return np.load(matrix_path), ids
    matrix = model.encode(
        names,
        batch_size=128,
        show_progress_bar=True,
        normalize_embeddings=True,
        convert_to_numpy=True,
    ).astype(np.float32)
    np.save(matrix_path, matrix)
    order_path.write_text(
        json.dumps(
            {"hash": expected_hash, "model": MODEL_NAME, "standard_ids": ids},
            ensure_ascii=False,
            indent=2,
        ),
        encoding="utf-8",
    )
    return matrix, ids


def nearest_standards(
    phrases: list[str],
    model,
    standard_matrix: np.ndarray,
    standard_ids: list[str],
    dictionary: dict[str, Any],
    top_k: int = 3,
) -> dict[str, list[dict[str, Any]]]:
    if not phrases:
        return {}
    query = model.encode(
        phrases,
        batch_size=128,
        show_progress_bar=False,
        normalize_embeddings=True,
        convert_to_numpy=True,
    ).astype(np.float32)
    scores = query @ standard_matrix.T
    output: dict[str, list[dict[str, Any]]] = {}
    for i, phrase in enumerate(phrases):
        k = min(max(top_k * 3, top_k), scores.shape[1])
        idx = np.argpartition(-scores[i], k - 1)[:k]
        idx = idx[np.argsort(-scores[i, idx])]
        neighbors = []
        seen_ids = set()
        for j in idx:
            standard_id = dictionary["resolve_standard_id"](standard_ids[j])
            if standard_id in seen_ids or standard_id not in dictionary["standard_by_id"]:
                continue
            seen_ids.add(standard_id)
            neighbors.append(
                {
                    "standard_id": standard_id,
                    "standard_name": dictionary["standard_by_id"][standard_id][
                        "standard_name"
                    ],
                    "label_types": dictionary["standard_by_id"][standard_id][
                        "label_types"
                    ],
                    "similarity": round(float(scores[i, j]), 4),
                }
            )
            if len(neighbors) >= top_k:
                break
        output[phrase] = neighbors
    return output


def prepare() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    CACHE.mkdir(parents=True, exist_ok=True)
    dictionary = load_dictionary()
    expression_rows = []
    for expression_key, standard_ids in sorted(
        dictionary["expression_decompositions"].items()
    ):
        entry = dictionary["surface_index"].get(expression_key, {})
        expression_rows.append(
            {
                "expression_key": expression_key,
                "surface_examples": "|".join(entry.get("surfaces", [])),
                "component_standard_ids": "|".join(standard_ids),
                "component_standard_names": "|".join(
                    dictionary["standard_by_id"][sid]["standard_name"]
                    for sid in standard_ids
                ),
                "normalization_action": "EXPAND_TO_COMPONENT_IDS",
                "status": "auto_applied",
                "note": "固定复合术语不自动拆分；仅可枚举原子类别且各分项均精确命中字典时应用",
            }
        )
    write_csv(
        OUT / "expression_decomposition_rules.csv",
        expression_rows,
        [
            "expression_key",
            "surface_examples",
            "component_standard_ids",
            "component_standard_names",
            "normalization_action",
            "status",
            "note",
        ],
    )
    rows = read_csv(TEST)
    prepared = []
    all_phrases: list[str] = []
    for row in rows:
        title = clean(row["招聘岗位"])
        description = clean(row["职位描述"])
        text = f"{title}\n{description}"
        phrases = phrase_candidates(text)
        all_phrases.extend(phrases)
        prepared.append(
            {
                "test_id": row["测试ID"],
                "title": title,
                "description": description,
                "text": text,
                "keyword_candidates": keyword_candidates(text, dictionary),
                "surface_match_policies": {
                    key: {
                        "surface": clean(policy.get("surface")),
                        "match_policy": clean(policy.get("match_policy")),
                        "reason": clean(policy.get("reason")),
                    }
                    for key, policy in dictionary["surface_match_policies"].items()
                    if clean(policy.get("surface"))
                    and clean(policy.get("surface")).casefold() in text.casefold()
                },
                "phrases": phrases,
            }
        )

    model = load_model()
    std_matrix, std_ids = standard_embeddings(dictionary, model)
    unique_phrases = list(dict.fromkeys(all_phrases))
    nearest = nearest_standards(
        unique_phrases, model, std_matrix, std_ids, dictionary, top_k=3
    )
    for item in prepared:
        vector_candidates = []
        for phrase in item.pop("phrases"):
            neighbors = nearest.get(phrase, [])
            if neighbors and neighbors[0]["similarity"] >= 0.68:
                vector_candidates.append(
                    {"phrase": phrase, "neighbors": neighbors}
                )
        item["vector_candidates"] = vector_candidates[:50]
    payload = {
        "test_path": str(TEST),
        "dictionary_path": str(DICT),
        "test_count": len(prepared),
        "model": MODEL_NAME,
        "prediction_input_fields": ["招聘岗位", "职位描述"],
        "items": prepared,
    }
    PREPARED.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "test_count": len(prepared),
                "keyword_candidates": sum(
                    len(item["keyword_candidates"]) for item in prepared
                ),
                "vector_candidates": sum(
                    len(item["vector_candidates"]) for item in prepared
                ),
                "output": str(PREPARED),
            },
            ensure_ascii=False,
        )
    )


FLASH_SYSTEM = """你是招聘JD的专业技能实体抽取器。输入只有岗位名、职位描述、字典关键词候选和向量候选。
任务：返回JD中明确出现的独立技能实体，同时审核候选并开放补抽遗漏项。必须按岗位名、职责、任职要求的原文顺序逐句扫描完成后再输出，不能因为已经抽到若干技能就提前停止。

抽取范围：
1. hard_skill：技术、工具、语言、框架、算法/模型名、协议、硬件、平台、理论知识。
2. method_capability：必须是带明确技术对象、可独立统计的专业方法，例如“模型部署”“性能测试”“数据清洗”。孤立的“部署、测试、优化、训练、验证、调试、分析、开发、设计”不是实体。
3. required和preferred都要抽取。

边界规则：
1. raw_span必须逐字来自岗位名或职位描述，不得改写、翻译或补充原文没有的词。
2. 列举项必须分别抽取：C/C++输出C和C++；PyTorch/TensorFlow/Caffe分别输出三个框架；ROS/ROS2分别输出ROS和ROS2。不得把斜杠、顿号或逗号连接的多个技能作为一个实体。
3. 技术专名带通用后缀时优先原子边界：Linux系统输出Linux，Python编程/编程语言输出Python；但不可拆分的固定名称保持完整。
4. atomic_components只是父候选的边界提示，不代表必须全部输出。
5. 不抽岗位名称、公司名、行业场景、职责结果、学历年限、软技能以及“负责/经验/能力”等空泛词。
6. “算法、数学、计算机、人工智能、编程、模型、平台、系统”等上位概念，除非原文把它作为明确且独立的任职技能要求，否则不要输出；命中具体子技能时不重复输出宽泛父项。
7. 关键词和向量候选只是线索，绝不能因出现在候选中就接受；候选没有覆盖的显式技能才开放补抽。
8. 已输出宽泛技能或相关技能时，仍须保留原文中另行明确出现、含具体技术对象的独立方法技能，不能互相替代。保留能改变技能身份的对象或领域限定词；只去除不改变身份的“相关经验、能力、原理、理论基础”等包装词。
9. confidence按统一口径给出：原文明示、边界准确且语义无歧义的字典名/别名通常不低于0.90；原文明示、边界准确的开放技能通常不低于0.85；需要推断、边界或类别存疑时低于0.85。不要仅因来源是open而降低置信度。
10. surface_match_policies必须执行：reject_standalone词不得以该孤立边界输出，但可以输出包含明确技术对象的完整方法短语；context_required词只有在原句把它明确作为任职技能要求时才可输出，单纯职责动作、经历描述、研究方向或产出结果不得输出。
11. 每个输出必须填写context_role：skill_requirement表示明确任职技能，duty_action表示职责动作，background表示学科/经历背景，scenario表示行业场景，result表示产出结果。最终只输出context_role=skill_requirement的技能；technical_object填写与方法动作绑定的技术对象，没有则为空字符串。
12. 去重后最多返回60个技能实体。完整扫描优先，同时严格排除职责动作、产出结果和空泛能力。
严格输出JSON：{"skills":[{"raw_span":"原文","label_type":"hard_skill或method_capability","confidence":0到1,"source":"keyword或vector或open","context_role":"skill_requirement","technical_object":"技术对象或空字符串","reason":"不超过20字"}]}。"""

LOW_CONFIDENCE_REVIEW_SYSTEM = """你是招聘JD技能候选复核员。输入含原始JD、字典/向量线索，以及flash_draft中的低置信度候选。
你只能审核flash_draft，不能新增候选、不能改写raw_span、不能扩展或缩短边界。逐项判断它是否是原文明确表达、可复用、可独立统计的专业技能。

接受标准：
1. 工具、技术、语言、框架、算法/模型、协议、硬件、平台或理论知识可作为hard_skill。
2. 带明确技术对象的专业方法或操作可作为method_capability；孤立的“分析、开发、设计、优化、测试、部署、训练、调试”等动作不接受。
3. raw_span必须逐字出现在原文，且边界本身就是完整技能；职责句、业务目标、产出结果、岗位名称、行业场景、学历年限、软技能和空泛能力不接受。
4. 字典或向量候选只是证据，不能据此机械接受；也不能因为候选来自open就机械拒绝。

仅返回确认接受的候选，raw_span必须与flash_draft中的某一项完全相同；确认接受时confidence必须不低于0.85，context_role必须为skill_requirement。未返回即表示拒绝。
严格输出JSON：{"skills":[{"raw_span":"与flash_draft完全相同","label_type":"hard_skill或method_capability","confidence":0.85到1,"source":"keyword或vector或open","context_role":"skill_requirement","technical_object":"技术对象或空字符串","reason":"不超过20字"}]}。"""

PRO_SYSTEM = """你是招聘技能实体终审员。请根据原始JD、关键词/向量候选和Flash初稿，给出最终技能实体。
严格遵守：
1. raw_span逐字来自原文；不得把职责句、业务目标、软技能、学历年限当成技能。
2. 工具/技术/语言/框架/算法/硬件/理论为hard_skill；明确专业方法或操作为method_capability。
3. 修正Flash的漏抽、误抽和过长/过短边界；斜杠、顿号、逗号连接的列举项必须拆成原子技能，例如C/C++→C、C++，ROS/ROS2→ROS、ROS2。
4. 技术专名带通用后缀时优先输出专名本身，例如Linux系统→Linux、Python编程语言→Python。
5. 候选只是证据，不得机械接受。
输出JSON：{"skills":[{"raw_span":"原文","label_type":"hard_skill或method_capability","confidence":0到1,"source":"keyword或vector或open","context_role":"skill_requirement或duty_action或background或scenario或result","technical_object":"技术对象或空字符串","reason":"不超过20字"}]}。"""


def post_json(url: str, body: dict[str, Any], api_key: str, timeout: int = 180) -> dict[str, Any]:
    request = urllib.request.Request(
        url,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {exc.code}: {detail[:1000]}") from exc


def parse_response(response: dict[str, Any]) -> tuple[list[dict[str, Any]], dict[str, int]]:
    content = response["choices"][0]["message"].get("content") or ""
    content = content.strip()
    if content.startswith("```"):
        content = re.sub(r"^```(?:json)?\s*", "", content)
        content = re.sub(r"\s*```$", "", content)
    start, end = content.find("{"), content.rfind("}")
    if start < 0 or end < start:
        raise ValueError("模型没有返回JSON对象")
    parsed = json.loads(content[start : end + 1])
    skills = parsed.get("skills")
    if not isinstance(skills, list):
        raise ValueError("skills不是数组")
    usage = response.get("usage") or {}
    return skills, {
        "prompt_tokens": int(usage.get("prompt_tokens") or 0),
        "completion_tokens": int(usage.get("completion_tokens") or 0),
        "prompt_cache_hit_tokens": int(usage.get("prompt_cache_hit_tokens") or 0),
        "prompt_cache_miss_tokens": int(usage.get("prompt_cache_miss_tokens") or 0),
    }


def canonical_source_span(raw_span: str, text: str) -> str:
    raw_span = clean(raw_span)
    if not raw_span:
        return ""
    index = text.casefold().find(raw_span.casefold())
    if index < 0:
        return ""
    return text[index : index + len(raw_span)]


def validate_skills(
    skills: Iterable[dict[str, Any]], item: dict[str, Any]
) -> list[dict[str, Any]]:
    keyword_keys = {norm(row["span"]) for row in item["keyword_candidates"]}
    vector_keys = {norm(row["phrase"]) for row in item["vector_candidates"]}
    surface_policies = item.get("surface_match_policies", {})
    best: dict[str, dict[str, Any]] = {}
    for skill in skills:
        span = canonical_source_span(skill.get("raw_span", ""), item["text"])
        key = norm(span)
        label_type = clean(skill.get("label_type"))
        if not key or label_type not in {"hard_skill", "method_capability"}:
            continue
        policy = surface_policies.get(key, {})
        match_policy = clean(policy.get("match_policy") or "direct")
        context_role = clean(skill.get("context_role")).lower()
        if match_policy == "reject_standalone":
            continue
        if match_policy == "context_required" and context_role != "skill_requirement":
            continue
        confidence = max(0.0, min(1.0, float(skill.get("confidence") or 0)))
        source = clean(skill.get("source")).lower()
        if key in keyword_keys:
            source = "keyword"
        elif key in vector_keys:
            source = "vector"
        elif source not in {"keyword", "vector", "open"}:
            source = "open"
        row = {
            "raw_span": span,
            "normalized_key": key,
            "label_type": label_type,
            "confidence": confidence,
            "source": source,
            "context_role": context_role or "skill_requirement",
            "technical_object": clean(skill.get("technical_object"))[:80],
            "match_policy": match_policy,
            "reason": clean(skill.get("reason"))[:80],
        }
        if key not in best or confidence > best[key]["confidence"]:
            best[key] = row
    validated = sorted(
        best.values(),
        key=lambda r: item["text"].casefold().find(r["raw_span"].casefold()),
    )
    return validated


def reconcile_atomic_boundaries(
    skills: Iterable[dict[str, Any]], item: dict[str, Any]
) -> list[dict[str, Any]]:
    """Split model-approved list expressions into safe atomic dictionary skills.

    This is deterministic and uses only the JD plus dictionary candidates. Gold
    labels are never consulted.
    """
    text = item["text"]
    atoms = [
        row
        for row in item.get("keyword_candidates", [])
        if row.get("force_direct")
    ]
    output: list[dict[str, Any]] = []
    replacement_atoms: dict[str, dict[str, Any]] = {}
    for skill in skills:
        span = clean(skill.get("raw_span"))
        key = norm(span)
        if not key:
            continue
        start = text.casefold().find(span.casefold())
        end = start + len(span) if start >= 0 else -1
        contained = [
            atom
            for atom in atoms
            if start >= 0
            and atom["start"] >= start
            and atom["end"] <= end
            and norm(atom["span"]) != key
        ]
        # Split enumerations only for categories whose members are naturally
        # atomic (languages, frameworks, tools, operating systems, etc.). Fixed
        # protocol/architecture names such as TCP/IP remain intact.
        composite_list = (
            bool(LIST_SEPARATOR.search(span))
            and len({norm(atom["span"]) for atom in contained}) >= 2
            and all(
                set(atom.get("categories", []))
                & ENUMERABLE_ATOMIC_CATEGORIES
                for atom in contained
            )
        )
        # Same-standard aliases such as Linux系统 are left to the boundary-aware
        # LLM prompt because gold conventions may legitimately preserve either
        # the canonical atom or the full phrase.
        same_standard_alias = False
        if composite_list or same_standard_alias:
            for atom in contained:
                replacement_atoms[norm(atom["span"])] = atom
            continue
        output.append(dict(skill))

    # Only replace a model-approved long/composite span. Do not globally force
    # every dictionary keyword into the output: that would undo LLM validation
    # and sharply increase false positives.
    by_key = {norm(row.get("raw_span")): row for row in output}
    for atom in replacement_atoms.values():
        key = norm(atom["span"])
        row = {
            "raw_span": atom["span"],
            "normalized_key": key,
            "label_type": "hard_skill",
            "confidence": 1.0,
            "source": "keyword",
            "reason": "明确原子字典技能",
        }
        if key not in by_key or float(by_key[key].get("confidence") or 0) < 1.0:
            by_key[key] = row
    return sorted(
        by_key.values(),
        key=lambda r: text.casefold().find(clean(r["raw_span"]).casefold()),
    )


def compact_candidates(item: dict[str, Any]) -> dict[str, Any]:
    keyword_candidates = item["keyword_candidates"]
    nested_by_parent: defaultdict[int, list[str]] = defaultdict(list)
    hidden_nested: set[int] = set()
    for child_index, child in enumerate(keyword_candidates):
        if not child.get("force_direct"):
            continue
        containers = [
            (parent_index, parent)
            for parent_index, parent in enumerate(keyword_candidates)
            if parent_index != child_index
            and child["start"] >= parent["start"]
            and child["end"] <= parent["end"]
            and (child["start"], child["end"])
            != (parent["start"], parent["end"])
        ]
        if not containers:
            continue
        parent_index, _ = min(
            containers, key=lambda pair: pair[1]["end"] - pair[1]["start"]
        )
        nested_by_parent[parent_index].append(child["span"])
        hidden_nested.add(child_index)

    compact_keyword = []
    for index, row in enumerate(keyword_candidates):
        if index in hidden_nested:
            continue
        compact_keyword.append(
            {
                "span": row["span"],
                "standard_names": row["standard_names"][:3],
                "types": row["types"],
                "categories": row.get("categories", [])[:3],
                "match_policy": row.get("match_policy", "direct"),
                "atomic_components": list(
                    dict.fromkeys(nested_by_parent.get(index, []))
                ),
            }
        )
    return {
        "test_id": item["test_id"],
        "title": item["title"],
        "description": item["description"],
        "keyword_candidates": compact_keyword,
        "vector_candidates": [
            {
                "phrase": row["phrase"],
                "nearest": [
                    {
                        "standard_name": neighbor["standard_name"],
                        "similarity": neighbor["similarity"],
                    }
                    for neighbor in row["neighbors"][:2]
                ],
            }
            for row in item["vector_candidates"]
        ],
        "surface_match_policies": list(item.get("surface_match_policies", {}).values()),
    }


async def call_one(
    item: dict[str, Any],
    model: str,
    system: str,
    cache_dir: Path,
    api_key: str,
    semaphore: asyncio.Semaphore,
    flash_skills: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], dict[str, int]]:
    user = compact_candidates(item)
    if flash_skills is not None:
        user["flash_draft"] = flash_skills
    prompt_fingerprint = hashlib.sha256(
        (
            f"{model}\n{system}\n"
            + json.dumps(user, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        ).encode("utf-8")
    ).hexdigest()[:12]
    cache_path = cache_dir / prompt_fingerprint / f"{item['test_id']}.json"
    cache_path.parent.mkdir(parents=True, exist_ok=True)
    if cache_path.exists():
        cached = json.loads(cache_path.read_text(encoding="utf-8"))
        return cached["result"], cached.get("usage", {})
    request_body = {
        "model": model,
        "messages": [
            {"role": "system", "content": system},
            {
                "role": "user",
                "content": json.dumps(user, ensure_ascii=False, separators=(",", ":")),
            },
        ],
        "response_format": {"type": "json_object"},
        "temperature": 0,
        "max_tokens": 8000,
        "thinking": {"type": "disabled"},
    }
    last_error: Exception | None = None
    for attempt in range(3):
        try:
            async with semaphore:
                response = await asyncio.to_thread(
                    post_json,
                    f"{BASE_URL.rstrip('/')}/chat/completions",
                    request_body,
                    api_key,
                )
            skills, usage = parse_response(response)
            valid = validate_skills(skills, item)
            result = {"test_id": item["test_id"], "skills": valid}
            cache_path.write_text(
                json.dumps({"result": result, "usage": usage}, ensure_ascii=False, indent=2)
                + "\n",
                encoding="utf-8",
            )
            return result, usage
        except Exception as exc:
            last_error = exc
            if attempt < 2:
                await asyncio.sleep(1.5 * (2**attempt))
    raise RuntimeError(f"{model}处理{item['test_id']}失败: {last_error}") from last_error


def aggregate_usage(usages: Iterable[dict[str, int]]) -> dict[str, int]:
    total: defaultdict[str, int] = defaultdict(int)
    for usage in usages:
        for key, value in usage.items():
            total[key] += int(value)
    return dict(total)


def estimated_cost(usage: dict[str, int], model_kind: str) -> float:
    hit = usage.get("prompt_cache_hit_tokens", 0)
    miss = usage.get("prompt_cache_miss_tokens", 0)
    if not hit and not miss:
        miss = usage.get("prompt_tokens", 0)
    if model_kind == "flash":
        return hit / 1_000_000 * 0.02 + miss / 1_000_000 * 1 + usage.get(
            "completion_tokens", 0
        ) / 1_000_000 * 2
    return hit / 1_000_000 * 0.03 + miss / 1_000_000 * 3 + usage.get(
        "completion_tokens", 0
    ) / 1_000_000 * 6


async def run_flash() -> None:
    api_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("未设置DEEPSEEK_API_KEY")
    data = json.loads(PREPARED.read_text(encoding="utf-8"))
    FLASH_CACHE.mkdir(parents=True, exist_ok=True)
    semaphore = asyncio.Semaphore(4)
    responses = await asyncio.gather(
        *(
            call_one(
                item, FLASH_MODEL, FLASH_SYSTEM, FLASH_CACHE, api_key, semaphore
            )
            for item in data["items"]
        )
    )
    results = [result for result, _ in responses]
    usage = aggregate_usage(usage for _, usage in responses)
    payload = {
        "model": FLASH_MODEL,
        "test_count": len(results),
        "usage": usage,
        "estimated_cost_cny": estimated_cost(usage, "flash"),
        "items": results,
    }
    FLASH_OUTPUT.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "model": FLASH_MODEL,
                "test_count": len(results),
                "predictions": sum(len(row["skills"]) for row in results),
                "estimated_cost_cny": payload["estimated_cost_cny"],
                "output": str(FLASH_OUTPUT),
            },
            ensure_ascii=False,
        )
    )


def low_confidence_candidates(
    skills: Iterable[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Candidates eligible for the generic second-stage review."""
    return [
        dict(row)
        for row in skills
        if LOW_CONFIDENCE_REVIEW_MIN
        <= float(row.get("confidence") or 0)
        < DEFAULT_CONFIDENCE
    ]


def merge_low_confidence_review(
    original: Iterable[dict[str, Any]],
    reviewed: Iterable[dict[str, Any]],
    item: dict[str, Any],
) -> list[dict[str, Any]]:
    """Upgrade only reviewed low-confidence spans; never add a new span."""
    original_rows = [dict(row) for row in original]
    eligible_keys = {
        norm(row.get("raw_span")) for row in low_confidence_candidates(original_rows)
    }
    accepted: dict[str, dict[str, Any]] = {}
    for row in reviewed:
        key = norm(row.get("raw_span"))
        if (
            key in eligible_keys
            and float(row.get("confidence") or 0) >= DEFAULT_CONFIDENCE
            and (
                key not in accepted
                or float(row.get("confidence") or 0)
                > float(accepted[key].get("confidence") or 0)
            )
        ):
            accepted[key] = dict(row)

    merged = []
    for row in original_rows:
        key = norm(row.get("raw_span"))
        replacement = accepted.get(key)
        if replacement is None:
            merged.append(row)
            continue
        replacement["reason"] = clean(replacement.get("reason"))[:80]
        merged.append(replacement)
    # The reviewer is deliberately a confidence gate only. Boundary changes
    # belong to the first-stage generic extraction policy and are forbidden here.
    return merged


async def run_low_confidence_review() -> None:
    """Targeted Pro review that cannot introduce test-specific new entities."""
    api_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("未设置DEEPSEEK_API_KEY")
    prepared = json.loads(PREPARED.read_text(encoding="utf-8"))["items"]
    flash = json.loads(FLASH_OUTPUT.read_text(encoding="utf-8"))
    flash_by_id = {row["test_id"]: row["skills"] for row in flash["items"]}
    selected = [
        item
        for item in prepared
        if low_confidence_candidates(flash_by_id[item["test_id"]])
    ]
    RESCUE_CACHE.mkdir(parents=True, exist_ok=True)
    semaphore = asyncio.Semaphore(3)
    responses = await asyncio.gather(
        *(
            call_one(
                item,
                PRO_MODEL,
                LOW_CONFIDENCE_REVIEW_SYSTEM,
                RESCUE_CACHE,
                api_key,
                semaphore,
                low_confidence_candidates(flash_by_id[item["test_id"]]),
            )
            for item in selected
        )
    )
    reviewed = {result["test_id"]: result["skills"] for result, _ in responses}
    usage = aggregate_usage(usage for _, usage in responses)
    review_cost = estimated_cost(usage, "pro")
    final_items = []
    accepted_count = 0
    for item in prepared:
        test_id = item["test_id"]
        original = flash_by_id[test_id]
        review_rows = reviewed.get(test_id, [])
        merged = merge_low_confidence_review(original, review_rows, item)
        original_high = sum(
            float(row.get("confidence") or 0) >= DEFAULT_CONFIDENCE
            for row in original
        )
        merged_high = sum(
            float(row.get("confidence") or 0) >= DEFAULT_CONFIDENCE for row in merged
        )
        accepted_count += max(0, merged_high - original_high)
        final_items.append(
            {
                "test_id": test_id,
                "reviewed_by_pro": test_id in reviewed,
                "review_score": len(low_confidence_candidates(original)),
                "skills": merged,
            }
        )

    review_payload = {
        "model": PRO_MODEL,
        "policy": {
            "eligible_confidence": [
                LOW_CONFIDENCE_REVIEW_MIN,
                DEFAULT_CONFIDENCE,
            ],
            "new_spans_allowed": False,
            "gold_access": False,
        },
        "reviewed_test_count": len(selected),
        "reviewed_candidate_count": sum(
            len(low_confidence_candidates(flash_by_id[item["test_id"]]))
            for item in selected
        ),
        "accepted_candidate_count": accepted_count,
        "usage": usage,
        "estimated_cost_cny": review_cost,
        "items": [
            {"test_id": test_id, "skills": skills}
            for test_id, skills in sorted(reviewed.items())
        ],
    }
    RESCUE_OUTPUT.write_text(
        json.dumps(review_payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    final_payload = {
        "pipeline": "keyword_candidates -> bge_vector_candidates -> flash_open_extract -> generic_low_confidence_pro_review",
        "default_confidence_threshold": DEFAULT_CONFIDENCE,
        "flash_model": FLASH_MODEL,
        "pro_model": PRO_MODEL,
        "flash_cost_cny": flash["estimated_cost_cny"],
        "pro_cost_cny": review_cost,
        "items": final_items,
    }
    RESCUED_FINAL_OUTPUT.write_text(
        json.dumps(final_payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(
        json.dumps(
            {
                "model": PRO_MODEL,
                "reviewed_test_count": len(selected),
                "reviewed_candidate_count": review_payload[
                    "reviewed_candidate_count"
                ],
                "accepted_candidate_count": accepted_count,
                "estimated_cost_cny": review_cost,
                "output": str(RESCUED_FINAL_OUTPUT),
            },
            ensure_ascii=False,
        )
    )


def pro_review_score(item: dict[str, Any], skills: list[dict[str, Any]]) -> float:
    keyword_count = len(item["keyword_candidates"])
    low_conf = sum(float(row["confidence"]) < 0.9 for row in skills)
    open_count = sum(row["source"] == "open" for row in skills)
    score = low_conf * 2 + open_count * 0.3
    score += max(0, keyword_count - len(skills) - 5) * 0.25
    if not skills:
        score += 6
    if len(skills) > 28:
        score += 5
    return score


async def run_pro() -> None:
    api_key = os.getenv("DEEPSEEK_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("未设置DEEPSEEK_API_KEY")
    prepared = json.loads(PREPARED.read_text(encoding="utf-8"))["items"]
    flash = json.loads(FLASH_OUTPUT.read_text(encoding="utf-8"))
    flash_by_id = {row["test_id"]: row["skills"] for row in flash["items"]}
    ranked = sorted(
        prepared,
        key=lambda item: (
            -pro_review_score(item, flash_by_id[item["test_id"]]),
            item["test_id"],
        ),
    )
    selected = [
        item
        for item in ranked
        if pro_review_score(item, flash_by_id[item["test_id"]]) > 0
    ][:PRO_REVIEW_LIMIT]
    PRO_CACHE.mkdir(parents=True, exist_ok=True)
    semaphore = asyncio.Semaphore(3)
    responses = await asyncio.gather(
        *(
            call_one(
                item,
                PRO_MODEL,
                PRO_SYSTEM,
                PRO_CACHE,
                api_key,
                semaphore,
                flash_by_id[item["test_id"]],
            )
            for item in selected
        )
    )
    reviewed = {result["test_id"]: result["skills"] for result, _ in responses}
    usage = aggregate_usage(usage for _, usage in responses)
    final_items = []
    for item in prepared:
        test_id = item["test_id"]
        final_items.append(
            {
                "test_id": test_id,
                "reviewed_by_pro": test_id in reviewed,
                "review_score": pro_review_score(item, flash_by_id[test_id]),
                "skills": reviewed.get(test_id, flash_by_id[test_id]),
            }
        )
    pro_payload = {
        "model": PRO_MODEL,
        "reviewed_test_count": len(selected),
        "reviewed_test_ids": [item["test_id"] for item in selected],
        "usage": usage,
        "estimated_cost_cny": estimated_cost(usage, "pro"),
        "items": [
            {"test_id": test_id, "skills": skills}
            for test_id, skills in sorted(reviewed.items())
        ],
    }
    if pro_payload["estimated_cost_cny"] > 3.0:
        raise RuntimeError(
            f"Pro阶段估算费用{pro_payload['estimated_cost_cny']:.2f}元超过3元保护线"
        )
    PRO_OUTPUT.write_text(
        json.dumps(pro_payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    final_payload = {
        "pipeline": "keyword_candidates -> bge_vector_candidates -> flash_open_extract -> pro_ambiguous_review",
        "default_confidence_threshold": DEFAULT_CONFIDENCE,
        "flash_model": FLASH_MODEL,
        "pro_model": PRO_MODEL,
        "flash_cost_cny": json.loads(FLASH_OUTPUT.read_text(encoding="utf-8"))[
            "estimated_cost_cny"
        ],
        "pro_cost_cny": pro_payload["estimated_cost_cny"],
        "items": final_items,
    }
    FINAL_OUTPUT.write_text(
        json.dumps(final_payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(
        json.dumps(
            {
                "model": PRO_MODEL,
                "reviewed_test_count": len(selected),
                "predictions": sum(len(row["skills"]) for row in final_items),
                "estimated_cost_cny": pro_payload["estimated_cost_cny"],
                "output": str(FINAL_OUTPUT),
            },
            ensure_ascii=False,
        )
    )


def exact_metric(
    gold_by_id: dict[str, list[dict[str, Any]]],
    pred_by_id: dict[str, list[dict[str, Any]]],
    threshold: float,
    strict_type: bool,
    label_filter: str | None = None,
) -> dict[str, Any]:
    tp = fp = fn = 0
    per_doc = []
    for test_id, gold_rows in gold_by_id.items():
        gold_set = {
            (norm(row["raw_span"]), row["label_type"]) if strict_type else norm(row["raw_span"])
            for row in gold_rows
            if not label_filter or row["label_type"] == label_filter
        }
        pred_set = {
            (norm(row["raw_span"]), row["label_type"]) if strict_type else norm(row["raw_span"])
            for row in pred_by_id.get(test_id, [])
            if float(row.get("confidence") or 0) >= threshold
            and (not label_filter or row["label_type"] == label_filter)
        }
        hits = len(gold_set & pred_set)
        tp += hits
        fp += len(pred_set - gold_set)
        fn += len(gold_set - pred_set)
        per_doc.append(
            {
                "test_id": test_id,
                "gold": len(gold_set),
                "predicted": len(pred_set),
                "tp": hits,
                "fp": len(pred_set - gold_set),
                "fn": len(gold_set - pred_set),
            }
        )
    precision = tp / (tp + fp) if tp + fp else 0
    recall = tp / (tp + fn) if tp + fn else 0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "per_doc": per_doc,
    }


def loose_pair_score(left: str, right: str) -> float:
    left_key, right_key = norm(left), norm(right)
    if left_key == right_key:
        return 1.0
    if not left_key or not right_key:
        return 0.0
    if left_key in right_key or right_key in left_key:
        ratio = min(len(left_key), len(right_key)) / max(len(left_key), len(right_key))
        return ratio if ratio >= 0.5 else 0.0
    return 0.0


def loose_metric(
    gold_by_id: dict[str, list[dict[str, Any]]],
    pred_by_id: dict[str, list[dict[str, Any]]],
    threshold: float,
) -> dict[str, Any]:
    tp = fp = fn = 0
    for test_id, gold_rows in gold_by_id.items():
        gold = list({clean(row["raw_span"]) for row in gold_rows})
        pred = list(
            {
                clean(row["raw_span"])
                for row in pred_by_id.get(test_id, [])
                if float(row.get("confidence") or 0) >= threshold
            }
        )
        pairs = sorted(
            (
                (loose_pair_score(p, g), pi, gi)
                for pi, p in enumerate(pred)
                for gi, g in enumerate(gold)
                if loose_pair_score(p, g) > 0
            ),
            reverse=True,
        )
        used_p, used_g = set(), set()
        hits = 0
        for _, pi, gi in pairs:
            if pi not in used_p and gi not in used_g:
                used_p.add(pi)
                used_g.add(gi)
                hits += 1
        tp += hits
        fp += len(pred) - hits
        fn += len(gold) - hits
    precision = tp / (tp + fp) if tp + fp else 0
    recall = tp / (tp + fn) if tp + fn else 0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0
    return {"tp": tp, "fp": fp, "fn": fn, "precision": precision, "recall": recall, "f1": f1}


def keyword_baseline(prepared: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    output = {}
    for item in prepared:
        rows = []
        for candidate in item["keyword_candidates"]:
            label_type = (
                candidate["types"][0] if candidate["types"] else "hard_skill"
            )
            rows.append(
                {
                    "raw_span": candidate["span"],
                    "label_type": label_type,
                    "confidence": 1.0,
                    "source": "keyword",
                }
            )
        output[item["test_id"]] = rows
    return output


def error_rows(
    gold_by_id: dict[str, list[dict[str, Any]]],
    pred_by_id: dict[str, list[dict[str, Any]]],
    threshold: float,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    false_positive = []
    false_negative = []
    for test_id, gold_rows in gold_by_id.items():
        gold_keys = {norm(row["raw_span"]): row for row in gold_rows}
        pred_rows = [
            row
            for row in pred_by_id.get(test_id, [])
            if float(row.get("confidence") or 0) >= threshold
        ]
        pred_keys = {norm(row["raw_span"]): row for row in pred_rows}
        for key in sorted(pred_keys.keys() - gold_keys.keys()):
            row = pred_keys[key]
            false_positive.append(
                {
                    "test_id": test_id,
                    "predicted_span": row["raw_span"],
                    "predicted_type": row["label_type"],
                    "confidence": row["confidence"],
                    "source": row["source"],
                    "reason": row.get("reason", ""),
                }
            )
        for key in sorted(gold_keys.keys() - pred_keys.keys()):
            row = gold_keys[key]
            false_negative.append(
                {
                    "test_id": test_id,
                    "gold_span": row["raw_span"],
                    "gold_type": row["label_type"],
                }
            )
    return false_positive, false_negative


def reconcile_existing() -> None:
    """Replay deterministic boundary policy over existing paid model outputs."""
    prepared = json.loads(PREPARED.read_text(encoding="utf-8"))["items"]
    prepared_by_id = {row["test_id"]: row for row in prepared}
    if not any(
        candidate.get("force_direct")
        for item in prepared
        for candidate in item.get("keyword_candidates", [])
    ):
        raise RuntimeError("prepared_candidates.json不是新版，请先运行prepare")
    payload = json.loads(FINAL_OUTPUT.read_text(encoding="utf-8"))
    changed = 0
    added = 0
    removed = 0
    items = []
    for row in payload["items"]:
        before = row["skills"]
        after = reconcile_atomic_boundaries(
            before, prepared_by_id[row["test_id"]]
        )
        before_keys = {norm(skill["raw_span"]) for skill in before}
        after_keys = {norm(skill["raw_span"]) for skill in after}
        added += len(after_keys - before_keys)
        removed += len(before_keys - after_keys)
        changed += before_keys != after_keys
        items.append({**row, "skills": after})
    output = {
        **payload,
        "pipeline": payload.get("pipeline", "")
        + " -> deterministic_atomic_boundary",
        "boundary_replay": {
            "changed_test_count": changed,
            "added_atomic_skills": added,
            "removed_composite_or_alias_spans": removed,
            "additional_api_cost_cny": 0,
        },
        "items": items,
    }
    ATOMIC_OUTPUT.write_text(
        json.dumps(output, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    print(
        json.dumps(
            {
                "changed_test_count": changed,
                "added_atomic_skills": added,
                "removed_composite_or_alias_spans": removed,
                "output": str(ATOMIC_OUTPUT),
            },
            ensure_ascii=False,
        )
    )


def build_flash_only_output() -> None:
    """Create an evaluation-compatible final payload from the current Flash run."""
    flash = json.loads(FLASH_OUTPUT.read_text(encoding="utf-8"))
    payload = {
        "pipeline": "keyword_candidates -> bge_vector_candidates -> flash_open_extract -> deterministic_atomic_boundary",
        "default_confidence_threshold": DEFAULT_CONFIDENCE,
        "flash_model": FLASH_MODEL,
        "pro_model": "",
        "flash_cost_cny": flash["estimated_cost_cny"],
        "pro_cost_cny": 0,
        "items": [
            {
                "test_id": row["test_id"],
                "reviewed_by_pro": False,
                "review_score": 0,
                "skills": row["skills"],
            }
            for row in flash["items"]
        ],
    }
    FLASH_ONLY_OUTPUT.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def attach_standard_mappings(
    gold_by_id: dict[str, list[dict[str, Any]]],
    pred_by_id: dict[str, list[dict[str, Any]]],
) -> tuple[dict[str, list[dict[str, Any]]], dict[str, list[dict[str, Any]]]]:
    dictionary = load_dictionary()
    all_rows = [
        row
        for collection in (gold_by_id, pred_by_id)
        for rows in collection.values()
        for row in rows
    ]
    unmatched_names = []
    for row in all_rows:
        explicit_id = dictionary["resolve_standard_id"](
            clean(row.get("canonical_standard_id"))
        )
        if explicit_id and explicit_id in dictionary["standard_by_id"]:
            mapping = {
                "standard_id": explicit_id,
                "standard_name": dictionary["standard_by_id"][explicit_id][
                    "standard_name"
                ],
                "method": "gold_canonical_repair",
                "similarity": 1.0,
            }
            row["_standard_mappings"] = [mapping]
            row["_standard_mapping"] = mapping
            continue
        key = norm(row["raw_span"])
        expression_ids = dictionary["expression_decompositions"].get(
            key
        ) or decompose_expression_to_standard_ids(
            row["raw_span"], dictionary
        )
        if expression_ids:
            mappings = [
                {
                    "standard_id": standard_id,
                    "standard_name": dictionary["standard_by_id"][
                        standard_id
                    ]["standard_name"],
                    "method": "expression_decomposition",
                    "similarity": 1.0,
                }
                for standard_id in expression_ids
            ]
            row["_standard_mappings"] = mappings
            row["_standard_mapping"] = mappings[0]
            continue
        entry = dictionary["surface_index"].get(key)
        if entry:
            compatible = [
                standard_id
                for standard_id in entry["standard_ids"]
                if row.get("label_type", "")
                in dictionary["standard_by_id"][standard_id]["label_types"].split("|")
            ]
            target = (compatible or entry["standard_ids"])[0]
            mapping = {
                "standard_id": target,
                "standard_name": dictionary["standard_by_id"][target]["standard_name"],
                "method": "exact_dictionary_surface",
                "similarity": 1.0,
            }
            row["_standard_mappings"] = [mapping]
            row["_standard_mapping"] = mapping
        else:
            unmatched_names.append(clean(row["raw_span"]))
    unmatched_names = list(dict.fromkeys(unmatched_names))
    if unmatched_names:
        model = load_model()
        std_matrix, std_ids = standard_embeddings(dictionary, model)
        nearest = nearest_standards(
            unmatched_names, model, std_matrix, std_ids, dictionary, top_k=2
        )
        for row in all_rows:
            if "_standard_mapping" in row:
                continue
            neighbors = nearest.get(clean(row["raw_span"]), [])
            if not neighbors:
                continue
            top = neighbors[0]
            margin = top["similarity"] - (
                neighbors[1]["similarity"] if len(neighbors) > 1 else 0
            )
            if top["similarity"] >= 0.90 or (
                top["similarity"] >= 0.82 and margin >= 0.02
            ):
                mapping = {
                    "standard_id": top["standard_id"],
                    "standard_name": top["standard_name"],
                    "method": "bge_vector",
                    "similarity": top["similarity"],
                }
                row["_standard_mappings"] = [mapping]
                row["_standard_mapping"] = mapping
    return gold_by_id, pred_by_id


def standard_metric(
    gold_by_id: dict[str, list[dict[str, Any]]],
    pred_by_id: dict[str, list[dict[str, Any]]],
    threshold: float,
) -> dict[str, Any]:
    tp = fp = fn = 0
    gold_mapped = pred_mapped = 0
    for test_id, gold_rows in gold_by_id.items():
        gold_set = {
            mapping["standard_id"]
            for row in gold_rows
            for mapping in row.get("_standard_mappings", [])
        }
        pred_set = {
            mapping["standard_id"]
            for row in pred_by_id.get(test_id, [])
            if float(row.get("confidence") or 0) >= threshold
            for mapping in row.get("_standard_mappings", [])
        }
        gold_mapped += sum(
            bool(row.get("_standard_mappings")) for row in gold_rows
        )
        pred_mapped += sum(
            bool(row.get("_standard_mappings"))
            for row in pred_by_id.get(test_id, [])
            if float(row.get("confidence") or 0) >= threshold
        )
        hits = len(gold_set & pred_set)
        tp += hits
        fp += len(pred_set - gold_set)
        fn += len(gold_set - pred_set)
    precision = tp / (tp + fp) if tp + fp else 0
    recall = tp / (tp + fn) if tp + fn else 0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "gold_mapped_instances": gold_mapped,
        "predicted_mapped_instances": pred_mapped,
        "note": f"仅在可归一到{DICT.name}标准ID的实体集合上计算",
    }


def canonical_end_to_end_metric(
    gold_by_id: dict[str, list[dict[str, Any]]],
    pred_by_id: dict[str, list[dict[str, Any]]],
    threshold: float,
) -> dict[str, Any]:
    """Evaluate every entity as standard IDs or an explicit NEW surface key."""

    def keys(row: dict[str, Any]) -> set[str]:
        mappings = row.get("_standard_mappings", [])
        if mappings:
            return {
                f"STD::{mapping['standard_id']}" for mapping in mappings
            }
        return {f"NEW::{norm(row['raw_span'])}"}

    tp = fp = fn = 0
    for test_id, gold_rows in gold_by_id.items():
        gold_set = set().union(*(keys(row) for row in gold_rows))
        pred_set = set().union(
            *(
                keys(row)
                for row in pred_by_id.get(test_id, [])
                if float(row.get("confidence") or 0) >= threshold
            )
        ) if pred_by_id.get(test_id) else set()
        hits = len(gold_set & pred_set)
        tp += hits
        fp += len(pred_set - gold_set)
        fn += len(gold_set - pred_set)
    precision = tp / (tp + fp) if tp + fp else 0
    recall = tp / (tp + fn) if tp + fn else 0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0
    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": precision,
        "recall": recall,
        "f1": f1,
        "note": "全量金标：可映射实体按标准ID；不可映射实体按NEW::normalized_surface",
    }


def evaluate(
    prediction_path: Path = FINAL_OUTPUT, output_suffix: str = ""
) -> None:
    test_rows = read_csv(TEST)
    prepared = json.loads(PREPARED.read_text(encoding="utf-8"))["items"]
    flash_payload = json.loads(FLASH_OUTPUT.read_text(encoding="utf-8"))
    final_payload = json.loads(prediction_path.read_text(encoding="utf-8"))
    gold_by_id = {
        row["测试ID"]: json.loads(row["独立技能实体金标JSON"] or "[]")
        for row in test_rows
    }
    flash_by_id = {row["test_id"]: row["skills"] for row in flash_payload["items"]}
    final_by_id = {row["test_id"]: row["skills"] for row in final_payload["items"]}
    keyword_by_id = keyword_baseline(prepared)

    thresholds = [0.70, 0.80, 0.85, 0.90, 0.95]
    sweep = {}
    for threshold in thresholds:
        sweep[str(threshold)] = exact_metric(
            gold_by_id, final_by_id, threshold, strict_type=False
        )
        sweep[str(threshold)].pop("per_doc", None)

    keyword_result = exact_metric(
        gold_by_id, keyword_by_id, 0, strict_type=False
    )
    keyword_result.pop("per_doc", None)
    flash_result = exact_metric(
        gold_by_id, flash_by_id, DEFAULT_CONFIDENCE, strict_type=False
    )
    flash_result.pop("per_doc", None)
    main = exact_metric(
        gold_by_id, final_by_id, DEFAULT_CONFIDENCE, strict_type=False
    )
    per_doc = main.pop("per_doc")
    strict = exact_metric(
        gold_by_id, final_by_id, DEFAULT_CONFIDENCE, strict_type=True
    )
    strict.pop("per_doc", None)
    by_type = {}
    for label_type in ("hard_skill", "method_capability"):
        result = exact_metric(
            gold_by_id,
            final_by_id,
            DEFAULT_CONFIDENCE,
            strict_type=True,
            label_filter=label_type,
        )
        result.pop("per_doc", None)
        by_type[label_type] = result
    loose = loose_metric(gold_by_id, final_by_id, DEFAULT_CONFIDENCE)
    gold_by_id, final_by_id = attach_standard_mappings(gold_by_id, final_by_id)
    normalized_standard = standard_metric(
        gold_by_id, final_by_id, DEFAULT_CONFIDENCE
    )
    canonical_end_to_end = canonical_end_to_end_metric(
        gold_by_id, final_by_id, DEFAULT_CONFIDENCE
    )
    false_positive, false_negative = error_rows(
        gold_by_id, final_by_id, DEFAULT_CONFIDENCE
    )
    source_counts = Counter()
    source_hits = Counter()
    for test_id, rows in final_by_id.items():
        gold_keys = {norm(row["raw_span"]) for row in gold_by_id[test_id]}
        for row in rows:
            if float(row.get("confidence") or 0) < DEFAULT_CONFIDENCE:
                continue
            source_counts[row["source"]] += 1
            if norm(row["raw_span"]) in gold_keys:
                source_hits[row["source"]] += 1

    summary = {
        "evaluation_policy": {
            "primary": "exact raw-span match ignoring label_type",
            "default_confidence_threshold": DEFAULT_CONFIDENCE,
            "prediction_input_fields": ["招聘岗位", "职位描述"],
            "gold_used_only_after_prediction": True,
            "loose_match": "normalized containment with length ratio >= 0.5",
        },
        "inputs": {
            "test_count": len(test_rows),
            "gold_entity_count": sum(
                len({norm(row["raw_span"]) for row in rows})
                for rows in gold_by_id.values()
            ),
            "dictionary_version": (
                json.loads((DICT / "manifest.json").read_text(encoding="utf-8")).get(
                    "version", DICT.name
                )
                if (DICT / "manifest.json").exists()
                else DICT.name
            ),
        },
        "models": {
            "vector": MODEL_NAME,
            "flash": FLASH_MODEL,
            "pro": PRO_MODEL,
            "pro_reviewed_test_count": sum(
                bool(row["reviewed_by_pro"]) for row in final_payload["items"]
            ),
        },
        "cost": {
            "flash_cny": final_payload["flash_cost_cny"],
            "pro_cny": final_payload["pro_cost_cny"],
            "total_cny": final_payload["flash_cost_cny"]
            + final_payload["pro_cost_cny"],
        },
        "metrics": {
            "keyword_only_exact_ignore_type": keyword_result,
            "flash_exact_ignore_type": flash_result,
            "tiered_exact_ignore_type": main,
            "tiered_loose_ignore_type": loose,
            "tiered_exact_strict_type": strict,
            "tiered_exact_by_type": by_type,
            "tiered_normalized_standard_ignore_type": normalized_standard,
            "tiered_canonical_end_to_end_ignore_type": canonical_end_to_end,
            "confidence_sweep_ignore_type": sweep,
        },
        "stage_contribution": {
            source: {
                "predictions": source_counts[source],
                "exact_true_positives": source_hits[source],
                "stage_precision": source_hits[source] / source_counts[source]
                if source_counts[source]
                else 0,
            }
            for source in sorted(source_counts)
        },
        "error_counts": {
            "false_positive": len(false_positive),
            "false_negative": len(false_negative),
        },
    }
    OUT.mkdir(parents=True, exist_ok=True)
    eval_output = (
        EVAL_OUTPUT
        if not output_suffix
        else OUT / f"evaluation_summary{output_suffix}.json"
    )
    eval_output.write_text(
        json.dumps(summary, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    write_csv(
        OUT / f"false_positives{output_suffix}.csv",
        false_positive,
        [
            "test_id",
            "predicted_span",
            "predicted_type",
            "confidence",
            "source",
            "context_role",
            "technical_object",
            "match_policy",
            "reason",
        ],
    )
    write_csv(
        OUT / f"false_negatives{output_suffix}.csv",
        false_negative,
        ["test_id", "gold_span", "gold_type"],
    )
    write_csv(
        OUT / f"per_job_metrics{output_suffix}.csv",
        per_doc,
        ["test_id", "gold", "predicted", "tp", "fp", "fn"],
    )
    prediction_rows = []
    for item in final_payload["items"]:
        for skill in item["skills"]:
            mappings = skill.get("_standard_mappings") or []
            prediction_rows.append(
                {
                    "test_id": item["test_id"],
                    "reviewed_by_pro": item["reviewed_by_pro"],
                    **skill,
                    "standard_id": "|".join(
                        mapping["standard_id"] for mapping in mappings
                    ),
                    "standard_name": "|".join(
                        mapping["standard_name"] for mapping in mappings
                    ),
                    "normalization_method": "|".join(
                        mapping["method"] for mapping in mappings
                    ),
                    "normalization_similarity": "|".join(
                        str(mapping["similarity"]) for mapping in mappings
                    ),
                }
            )
    write_csv(
        OUT / f"predictions{output_suffix}.csv",
        prediction_rows,
        [
            "test_id",
            "reviewed_by_pro",
            "raw_span",
            "normalized_key",
            "label_type",
            "confidence",
            "source",
            "reason",
            "standard_id",
            "standard_name",
            "normalization_method",
            "normalization_similarity",
        ],
    )
    print(json.dumps(summary, ensure_ascii=False, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "phase",
        choices=(
            "prepare",
            "flash",
            "flash-evaluate",
            "low-confidence-review",
            "review-evaluate",
            "pro",
            "evaluate",
            "reconcile",
            "all",
        ),
    )
    args = parser.parse_args()
    if args.phase in {"prepare", "all"}:
        prepare()
    if args.phase in {"flash", "all"}:
        asyncio.run(run_flash())
    if args.phase in {"pro", "all"}:
        asyncio.run(run_pro())
    if args.phase in {"evaluate", "all"}:
        evaluate()
    if args.phase == "reconcile":
        reconcile_existing()
        evaluate(ATOMIC_OUTPUT, "_atomic_boundary")
    if args.phase == "flash-evaluate":
        build_flash_only_output()
        evaluate(FLASH_ONLY_OUTPUT, "_flash_atomic_prompt")
    if args.phase == "low-confidence-review":
        asyncio.run(run_low_confidence_review())
    if args.phase == "review-evaluate":
        evaluate(RESCUED_FINAL_OUTPUT, "_generalized_review")


if __name__ == "__main__":
    main()
