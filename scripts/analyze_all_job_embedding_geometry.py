"""Inspect concentration and representativeness of all sampled JD embeddings.

This is a read-only diagnostic for the Chroma collection.  It uses the sampled
role-to-evidence-id manifest to avoid inferring a normalized role from a raw
JD title, and never calls an embedding API.
"""

from __future__ import annotations

import argparse
import json
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any

import chromadb
import numpy as np


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="分析全部规范岗位 JD 嵌入的聚合度、分离度与代表性。")
    parser.add_argument(
        "--manifest",
        type=Path,
        default=Path("data/evaluation/llm_gen/top207岗位抽样清单.json"),
        help="规范岗位到已采样 evidence_id 的映射文件。",
    )
    parser.add_argument("--persist-dir", type=Path, default=Path("data/chroma_db"))
    parser.add_argument("--collection", default="text_memory")
    parser.add_argument("--min-samples", type=int, default=5)
    parser.add_argument("--outliers-per-role", type=int, default=3)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("data/evaluation/llm_gen/all_job_embedding_geometry_report.json"),
    )
    parser.add_argument(
        "--markdown-output",
        type=Path,
        default=Path("data/evaluation/llm_gen/all_job_embedding_geometry_report.md"),
    )
    return parser.parse_args()


def normalize_rows(matrix: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(matrix, axis=1, keepdims=True)
    if np.any(norms == 0):
        raise ValueError("检测到零向量，无法计算余弦相似度。")
    return matrix / norms


def rounded(value: float) -> float:
    return round(float(value), 6)


def quantiles(values: np.ndarray) -> dict[str, float]:
    return {
        "mean": rounded(np.mean(values)),
        "minimum": rounded(np.min(values)),
        "p05": rounded(np.percentile(values, 5)),
        "p25": rounded(np.percentile(values, 25)),
        "median": rounded(np.median(values)),
        "p75": rounded(np.percentile(values, 75)),
        "p95": rounded(np.percentile(values, 95)),
        "maximum": rounded(np.max(values)),
    }


def load_manifest(path: Path) -> dict[str, list[str]]:
    with path.open("r", encoding="utf-8") as file:
        data = json.load(file)
    return {item["canonical_position"]: item["sample_ids"] for item in data["positions"]}


def load_embeddings(
    persist_dir: Path,
    collection_name: str,
    role_ids: dict[str, list[str]],
    min_samples: int,
) -> tuple[dict[str, np.ndarray], dict[str, list[dict[str, str]]], dict[str, Any]]:
    role_by_id = {evidence_id: role for role, ids in role_ids.items() for evidence_id in ids}
    collection = chromadb.PersistentClient(path=str(persist_dir)).get_collection(collection_name)
    data = collection.get(
        ids=list(role_by_id), include=["embeddings", "metadatas", "documents"]
    )

    role_vectors: dict[str, list[list[float]]] = defaultdict(list)
    role_records: dict[str, list[dict[str, str]]] = defaultdict(list)
    for evidence_id, vector, metadata, document in zip(
        data["ids"], data["embeddings"], data["metadatas"], data["documents"]
    ):
        role = role_by_id[evidence_id]
        role_vectors[role].append(vector)
        role_records[role].append(
            {
                "evidence_id": evidence_id,
                "title": str((metadata or {}).get("title", "")),
                "source": str((metadata or {}).get("source", "")),
                "document_preview": (document or "").replace("\n", " ")[:300],
            }
        )

    vectors: dict[str, np.ndarray] = {}
    records: dict[str, list[dict[str, str]]] = {}
    excluded: dict[str, Any] = {}
    for role in role_ids:
        count = len(role_vectors[role])
        if count < min_samples:
            excluded[role] = {"stored_count": count, "reason": f"少于最小样本数 {min_samples}"}
            continue
        vectors[role] = normalize_rows(np.asarray(role_vectors[role], dtype=np.float32))
        records[role] = role_records[role]
    return vectors, records, excluded


def robust_outlier_mask(scores: np.ndarray) -> tuple[np.ndarray, float]:
    """Flag only unusually low values within a role, using a Tukey lower fence."""
    q1, q3 = np.percentile(scores, [25, 75])
    threshold = float(q1 - 1.5 * (q3 - q1))
    return scores < threshold, threshold


def analyze(
    vectors: dict[str, np.ndarray],
    records: dict[str, list[dict[str, str]]],
    outliers_per_role: int,
) -> dict[str, Any]:
    roles = list(vectors)
    centers = normalize_rows(np.vstack([vectors[role].mean(axis=0) for role in roles]))
    center_similarities = centers @ centers.T
    per_role: dict[str, Any] = {}
    all_within_pair_scores: list[np.ndarray] = []

    for index, role in enumerate(roles):
        items = vectors[role]
        own_center_scores = items @ centers[index]
        pair_scores = (items @ items.T)[np.triu_indices(len(items), k=1)]
        all_within_pair_scores.append(pair_scores)

        other_indices = np.concatenate((np.arange(index), np.arange(index + 1, len(roles))))
        foreign_scores = items @ centers[other_indices].T
        nearest_other_indices = np.argmax(foreign_scores, axis=1)
        nearest_other_scores = np.max(foreign_scores, axis=1)
        nearest_other_roles = [roles[other_indices[item]] for item in nearest_other_indices]

        # Each JD is removed from its own class center before classification.
        leave_one_out_centers = normalize_rows(
            (items.sum(axis=0, keepdims=True) - items) / (len(items) - 1)
        )
        own_leave_one_out_scores = np.sum(items * leave_one_out_centers, axis=1)
        margins = own_leave_one_out_scores - nearest_other_scores
        robust_mask, robust_threshold = robust_outlier_mask(own_center_scores)

        nearest_center_index = int(np.argmax(center_similarities[index, np.arange(len(roles)) != index]))
        actual_other_indices = np.arange(len(roles))[np.arange(len(roles)) != index]
        nearest_center_index = int(actual_other_indices[nearest_center_index])
        worst_indices = np.argsort(own_center_scores)[:outliers_per_role]
        outliers = []
        for item_index in worst_indices:
            detail = dict(records[role][int(item_index)])
            detail.update(
                {
                    "similarity_to_own_centroid": rounded(own_center_scores[item_index]),
                    "leave_one_out_margin": rounded(margins[item_index]),
                    "nearest_other_role": nearest_other_roles[item_index],
                    "is_robust_outlier": bool(robust_mask[item_index]),
                }
            )
            outliers.append(detail)

        per_role[role] = {
            "sample_count": int(len(items)),
            "within_role_pairwise_cosine": quantiles(pair_scores),
            "similarity_to_own_centroid": quantiles(own_center_scores),
            "nearest_foreign_centroid": {
                "role": roles[nearest_center_index],
                "cosine_similarity": rounded(center_similarities[index, nearest_center_index]),
                "cosine_distance": rounded(1 - center_similarities[index, nearest_center_index]),
            },
            "leave_one_out_centroid_discriminability": {
                "assignment_accuracy": rounded(np.mean(margins >= 0)),
                "mean_margin": rounded(np.mean(margins)),
                "p05_margin": rounded(np.percentile(margins, 5)),
                "negative_margin_count": int(np.sum(margins < 0)),
            },
            "within_role_outliers": {
                "method": "本岗位到中心相似度低于 Q1 - 1.5 * IQR 的 JD。",
                "threshold": rounded(robust_threshold),
                "count": int(np.sum(robust_mask)),
                "ratio": rounded(np.mean(robust_mask)),
            },
            "lowest_similarity_jds": outliers,
        }

    center_pairs = []
    for left in range(len(roles)):
        for right in range(left + 1, len(roles)):
            similarity = center_similarities[left, right]
            center_pairs.append(
                {
                    "role_a": roles[left],
                    "role_b": roles[right],
                    "cosine_similarity": rounded(similarity),
                    "cosine_distance": rounded(1 - similarity),
                }
            )
    center_pairs.sort(key=lambda item: item["cosine_similarity"], reverse=True)

    within_pair_scores = np.concatenate(all_within_pair_scores)
    role_pairwise_means = np.asarray(
        [item["within_role_pairwise_cosine"]["mean"] for item in per_role.values()]
    )
    role_own_center_means = np.asarray(
        [item["similarity_to_own_centroid"]["mean"] for item in per_role.values()]
    )
    role_assignment_accuracy = np.asarray(
        [item["leave_one_out_centroid_discriminability"]["assignment_accuracy"] for item in per_role.values()]
    )
    role_mean_margin = np.asarray(
        [item["leave_one_out_centroid_discriminability"]["mean_margin"] for item in per_role.values()]
    )
    total_samples = sum(item["sample_count"] for item in per_role.values())
    total_correct = sum(
        item["sample_count"] * item["leave_one_out_centroid_discriminability"]["assignment_accuracy"]
        for item in per_role.values()
    )
    total_outliers = sum(item["within_role_outliers"]["count"] for item in per_role.values())
    return {
        "roles": roles,
        "per_role": per_role,
        "centroid_pairs_by_similarity_desc": center_pairs,
        "global_summary": {
            "role_count": len(roles),
            "document_count": total_samples,
            "within_role_pairwise_similarity_all_pairs": quantiles(within_pair_scores),
            "role_level_pairwise_mean_distribution": quantiles(role_pairwise_means),
            "role_level_own_centroid_mean_distribution": quantiles(role_own_center_means),
            "role_center_pair_similarity_distribution": quantiles(
                np.asarray([item["cosine_similarity"] for item in center_pairs])
            ),
            "leave_one_out_assignment_accuracy": rounded(total_correct / total_samples),
            "role_level_assignment_accuracy_distribution": quantiles(role_assignment_accuracy),
            "role_level_mean_margin_distribution": quantiles(role_mean_margin),
            "robust_within_role_outlier_count": total_outliers,
            "robust_within_role_outlier_ratio": rounded(total_outliers / total_samples),
        },
    }


def build_markdown(report: dict[str, Any]) -> str:
    result = report["analysis"]
    summary = result["global_summary"]
    roles = result["roles"]
    per_role = result["per_role"]
    ordered_by_compactness = sorted(
        roles, key=lambda role: per_role[role]["within_role_pairwise_cosine"]["mean"]
    )
    ordered_by_accuracy = sorted(
        roles,
        key=lambda role: per_role[role]["leave_one_out_centroid_discriminability"]["assignment_accuracy"],
    )
    lines = [
        "# 全量岗位 JD 嵌入分布与代表性检验",
        "",
        f"生成时间：{report['generated_at']}  ",
        f"分析对象：Chroma 集合 `{report['collection']}` 中的 {summary['role_count']} 个规范岗位、{summary['document_count']} 条已采样 JD。",
        "",
        "## 方法与边界",
        "",
        "- 使用 Chroma 已保存的向量，先进行 L2 归一化，再计算余弦相似度；未重新调用 embedding 服务，也未改写数据库。",
        "- 每个岗位均使用抽样清单中的 `evidence_id` 精确定位，避免把原始职位标题再次模糊归类。",
        "- 同岗位集中度以同岗位 JD 两两余弦相似度，以及 JD 到本岗位中心的相似度衡量。",
        "- 可分离性使用留一法：判断每条 JD 与“不含自身的本岗位中心”相比，是否仍比 205 个外部岗位中心更接近。",
        "- “异常 JD”仅指相对本岗位中心明显偏离的统计异常值（低于 `Q1 - 1.5 IQR`），不是业务上必然错误。",
        "- 当前入库文本包含 `岗位标题 + 职位描述`，标题也参与了嵌入。因此结论描述的是现有检索库的实际结构，并会高估仅凭 JD 正文的可区分度。",
        "",
        "## 总体结论",
        "",
        f"- **同岗位 JD 总体呈集中分布。** {summary['within_role_pairwise_similarity_all_pairs']['mean']:.3f} 是全部同岗位 JD 对的平均相似度，P05 仍为 {summary['within_role_pairwise_similarity_all_pairs']['p05']:.3f}。岗位层面的两两相似度均值中位数为 {summary['role_level_pairwise_mean_distribution']['median']:.3f}。",
        f"- **岗位中心具有较强代表性，但相邻岗位并非完全分离。** 对 {summary['document_count']} 条 JD 做留一法中心归属，整体正确率为 {summary['leave_one_out_assignment_accuracy']:.1%}；岗位层面正确率的 P05 为 {summary['role_level_assignment_accuracy_distribution']['p05']:.1%}。这说明大多数岗位均能形成稳定中心，但不能据此认为相近岗位间不存在混淆。",
        f"- **需要重点复核少数偏离样本。** 共发现 {summary['robust_within_role_outlier_count']} 条本岗位内统计离群 JD，占 {summary['robust_within_role_outlier_ratio']:.1%}。它们可能是标题与职责不一致、岗位定义过宽，或招聘文本夹杂大量公司宣传/福利信息。",
        f"- **岗位中心并不均匀分散。** 所有岗位中心对的相似度中位数为 {summary['role_center_pair_similarity_distribution']['median']:.3f}，最接近的一对见下表；高相似中心对是后续 JD 清洗、规范岗位边界和重排序应重点处理的区域。",
        "",
        "## 最易混淆的岗位中心对",
        "",
        "| 岗位 A | 岗位 B | 中心相似度 | 中心距离 |",
        "| --- | --- | ---: | ---: |",
    ]
    for item in result["centroid_pairs_by_similarity_desc"][:20]:
        lines.append(
            f"| {item['role_a']} | {item['role_b']} | {item['cosine_similarity']:.3f} | {item['cosine_distance']:.3f} |"
        )

    lines.extend([
        "",
        "## 集中度最低的岗位",
        "",
        "| 岗位 | 同岗位两两均值 | P05 | 到中心均值 | 留一法正确率 | 异常 JD 占比 |",
        "| --- | ---: | ---: | ---: | ---: | ---: |",
    ])
    for role in ordered_by_compactness[:20]:
        item = per_role[role]
        lines.append(
            f"| {role} | {item['within_role_pairwise_cosine']['mean']:.3f} | "
            f"{item['within_role_pairwise_cosine']['p05']:.3f} | "
            f"{item['similarity_to_own_centroid']['mean']:.3f} | "
            f"{item['leave_one_out_centroid_discriminability']['assignment_accuracy']:.1%} | "
            f"{item['within_role_outliers']['ratio']:.1%} |"
        )

    lines.extend([
        "",
        "## 留一法中心归属最低的岗位",
        "",
        "| 岗位 | 正确率 | 平均边际 | 最近外部中心 | 外部中心相似度 | 负边际 JD 数 |",
        "| --- | ---: | ---: | --- | ---: | ---: |",
    ])
    for role in ordered_by_accuracy[:20]:
        item = per_role[role]
        discriminability = item["leave_one_out_centroid_discriminability"]
        nearest = item["nearest_foreign_centroid"]
        lines.append(
            f"| {role} | {discriminability['assignment_accuracy']:.1%} | "
            f"{discriminability['mean_margin']:.3f} | {nearest['role']} | "
            f"{nearest['cosine_similarity']:.3f} | {discriminability['negative_margin_count']} |"
        )

    lines.extend([
        "",
        "## 全量岗位指标",
        "",
        "| 规范岗位 | 样本 | 两两均值 | 两两 P05 | 到中心均值 | 最近外部中心 | 中心相似度 | 留一法正确率 | 平均边际 | 异常数 |",
        "| --- | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: | ---: |",
    ])
    for role in roles:
        item = per_role[role]
        lines.append(
            f"| {role} | {item['sample_count']} | {item['within_role_pairwise_cosine']['mean']:.3f} | "
            f"{item['within_role_pairwise_cosine']['p05']:.3f} | "
            f"{item['similarity_to_own_centroid']['mean']:.3f} | {item['nearest_foreign_centroid']['role']} | "
            f"{item['nearest_foreign_centroid']['cosine_similarity']:.3f} | "
            f"{item['leave_one_out_centroid_discriminability']['assignment_accuracy']:.1%} | "
            f"{item['leave_one_out_centroid_discriminability']['mean_margin']:.3f} | "
            f"{item['within_role_outliers']['count']} |"
        )
    lines.extend([
        "",
        "完整的每岗位异常 JD、中心对和统计分布见同名 JSON 报告。",
    ])
    return "\n".join(lines)


def main() -> None:
    args = parse_args()
    role_ids = load_manifest(args.manifest)
    vectors, records, excluded = load_embeddings(
        args.persist_dir, args.collection, role_ids, args.min_samples
    )
    if len(vectors) < 2:
        raise RuntimeError("可分析岗位少于两个，无法开展空间分布检验。")
    analysis = analyze(vectors, records, args.outliers_per_role)
    report = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "collection": args.collection,
        "persist_dir": str(args.persist_dir),
        "manifest": str(args.manifest),
        "embedding_source": "Chroma 中既有的“岗位标题 + 职位描述”嵌入向量。",
        "excluded_roles": excluded,
        "analysis": analysis,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    args.markdown_output.write_text(build_markdown(report), encoding="utf-8")
    summary = analysis["global_summary"]
    print(f"已分析 {summary['role_count']} 个岗位、{summary['document_count']} 条 JD。")
    print(f"JSON 报告：{args.output}")
    print(f"Markdown 报告：{args.markdown_output}")


if __name__ == "__main__":
    main()
