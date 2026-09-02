"""Create and optionally apply an auditable within-role Chroma pruning plan."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
from collections import defaultdict
from datetime import datetime
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

import chromadb
import numpy as np


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--persist-dir", type=Path, default=Path("data/chroma_db"))
    parser.add_argument("--collection", default="text_memory")
    parser.add_argument("--max-per-role", type=int, default=70)
    parser.add_argument("--near-duplicate-cosine", type=float, default=0.995)
    parser.add_argument("--near-duplicate-text-ratio", type=float, default=0.97)
    parser.add_argument(
        "--plan-output",
        type=Path,
        default=Path("data/evaluation/llm_gen/job_embedding_pruning_plan.json"),
    )
    parser.add_argument("--apply", action="store_true", help="实际从 Chroma 删除计划中的 JD。")
    return parser.parse_args()


def normalize_rows(matrix: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    if np.any(norms == 0):
        raise ValueError("检测到零向量。")
    return matrix / norms


def normalize_text(value: str) -> str:
    value = value.replace("\r", " ").replace("\n", " ")
    return re.sub(r"\s+", "", value).casefold()


def document_body(value: str) -> str:
    marker = "职位描述："
    return value.split(marker, 1)[-1] if marker in value else value


def rounded(value: float) -> float:
    return round(float(value), 6)


def robust_outliers(scores: np.ndarray) -> tuple[np.ndarray, float]:
    q1, q3 = np.percentile(scores, [25, 75])
    threshold = float(q1 - 1.5 * (q3 - q1))
    return scores < threshold, threshold


def role_plan(
    role: str,
    ids: list[str],
    embeddings: np.ndarray,
    documents: list[str],
    max_per_role: int,
    cosine_threshold: float,
    text_threshold: float,
) -> dict[str, Any]:
    vectors = normalize_rows(embeddings)
    center = normalize_rows(vectors.mean(axis=0, keepdims=True))[0]
    centrality = vectors @ center
    removal: dict[int, dict[str, Any]] = {}

    # Exact normalized-body duplicates: retain the most central representative.
    exact_groups: dict[str, list[int]] = defaultdict(list)
    normalized_bodies = [normalize_text(document_body(document)) for document in documents]
    for index, body in enumerate(normalized_bodies):
        exact_groups[hashlib.sha256(body.encode("utf-8")).hexdigest()].append(index)
    for group in exact_groups.values():
        if len(group) < 2:
            continue
        keep = max(group, key=lambda index: centrality[index])
        for index in group:
            if index != keep:
                removal[index] = {
                    "reason": "exact_duplicate",
                    "representative_id": ids[keep],
                    "similarity_to_role_center": rounded(centrality[index]),
                }

    candidates = [index for index in range(len(ids)) if index not in removal]
    candidate_vectors = vectors[candidates]
    robust_center = normalize_rows(candidate_vectors.mean(axis=0, keepdims=True))[0]
    robust_scores = candidate_vectors @ robust_center
    outlier_mask, outlier_threshold = robust_outliers(robust_scores)
    for local_index, is_outlier in enumerate(outlier_mask):
        if is_outlier:
            index = candidates[local_index]
            removal[index] = {
                "reason": "robust_outlier",
                "similarity_to_role_center": rounded(robust_scores[local_index]),
                "outlier_threshold": rounded(outlier_threshold),
            }

    # Basic near duplicates need both an extremely high embedding score and a
    # highly similar JD body; title text alone cannot trigger removal.
    candidates = [index for index in candidates if index not in removal]
    near_duplicate_pairs = 0
    for position, left in enumerate(candidates):
        if left in removal:
            continue
        for right in candidates[position + 1 :]:
            if right in removal:
                continue
            cosine = float(vectors[left] @ vectors[right])
            if cosine < cosine_threshold:
                continue
            text_ratio = SequenceMatcher(
                None, normalized_bodies[left], normalized_bodies[right]
            ).ratio()
            if text_ratio < text_threshold:
                continue
            near_duplicate_pairs += 1
            keep, discard = (
                (left, right) if centrality[left] >= centrality[right] else (right, left)
            )
            removal[discard] = {
                "reason": "near_duplicate",
                "representative_id": ids[keep],
                "embedding_cosine": rounded(cosine),
                "text_similarity_ratio": rounded(text_ratio),
                "similarity_to_role_center": rounded(centrality[discard]),
            }

    candidates = [index for index in range(len(ids)) if index not in removal]
    final_center = normalize_rows(vectors[candidates].mean(axis=0, keepdims=True))[0]
    final_scores = vectors[candidates] @ final_center
    if len(candidates) > max_per_role:
        final_score_by_index = dict(zip(candidates, final_scores))
        ordered = sorted(candidates, key=final_score_by_index.__getitem__, reverse=True)
        selected = set(ordered[:max_per_role])
        for index in candidates:
            if index not in selected:
                removal[index] = {
                    "reason": "over_role_cap",
                    "similarity_to_robust_center": rounded(final_score_by_index[index]),
                    "retained_limit": max_per_role,
                }
    retained = [index for index in range(len(ids)) if index not in removal]
    reasons = defaultdict(int)
    for detail in removal.values():
        reasons[detail["reason"]] += 1
    return {
        "role": role,
        "before_count": len(ids),
        "after_count": len(retained),
        "outlier_threshold": rounded(outlier_threshold),
        "near_duplicate_pair_count": near_duplicate_pairs,
        "removed_by_reason": dict(sorted(reasons.items())),
        "retained_ids": [ids[index] for index in retained],
        "removed": [
            {"evidence_id": ids[index], **detail}
            for index, detail in sorted(removal.items(), key=lambda item: ids[item[0]])
        ],
    }


def main() -> None:
    args = parse_args()
    if args.max_per_role <= 0:
        raise ValueError("--max-per-role 必须为正整数")
    if not 0 < args.near_duplicate_cosine <= 1:
        raise ValueError("--near-duplicate-cosine 必须在 0 和 1 之间")
    if not 0 < args.near_duplicate_text_ratio <= 1:
        raise ValueError("--near-duplicate-text-ratio 必须在 0 和 1 之间")

    client = chromadb.PersistentClient(path=str(args.persist_dir))
    collection = client.get_collection(args.collection)
    data = collection.get(include=["embeddings", "metadatas", "documents"])
    grouped: dict[str, list[tuple[str, list[float], str]]] = defaultdict(list)
    for evidence_id, embedding, metadata, document in zip(
        data["ids"], data["embeddings"], data["metadatas"], data["documents"]
    ):
        role = str((metadata or {}).get("canonical_position", "")).strip()
        if not role:
            raise ValueError(f"{evidence_id} 缺少 canonical_position 元数据。")
        grouped[role].append((evidence_id, embedding, document or ""))

    per_role = []
    ids_to_delete: list[str] = []
    for role in sorted(grouped):
        values = grouped[role]
        plan = role_plan(
            role,
            [item[0] for item in values],
            np.asarray([item[1] for item in values], dtype=np.float32),
            [item[2] for item in values],
            args.max_per_role,
            args.near_duplicate_cosine,
            args.near_duplicate_text_ratio,
        )
        ids_to_delete.extend(item["evidence_id"] for item in plan["removed"])
        per_role.append(plan)

    before_count = len(data["ids"])
    summary = {
        "role_count": len(per_role),
        "before_count": before_count,
        "planned_delete_count": len(ids_to_delete),
        "planned_after_count": before_count - len(ids_to_delete),
        "max_per_role": args.max_per_role,
        "near_duplicate_cosine": args.near_duplicate_cosine,
        "near_duplicate_text_ratio": args.near_duplicate_text_ratio,
        "removed_by_reason": dict(
            sorted(
                (
                    reason,
                    sum(role["removed_by_reason"].get(reason, 0) for role in per_role),
                )
                for reason in {key for role in per_role for key in role["removed_by_reason"]}
            )
        ),
    }
    report = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "persist_dir": str(args.persist_dir),
        "collection": args.collection,
        "apply_requested": args.apply,
        "summary": summary,
        "roles": per_role,
    }
    args.plan_output.parent.mkdir(parents=True, exist_ok=True)
    args.plan_output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")

    if args.apply and ids_to_delete:
        collection.delete(ids=ids_to_delete)
        report["applied_delete_count"] = len(ids_to_delete)
        report["collection_count_after_delete"] = collection.count()
        args.plan_output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    client.close()
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    print(f"裁剪计划：{args.plan_output}")


if __name__ == "__main__":
    main()
