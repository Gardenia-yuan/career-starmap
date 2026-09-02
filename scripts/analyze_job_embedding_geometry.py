"""Analyze compactness and separation of sampled JD embeddings in Chroma.

The script reads only stored embeddings.  It never calls an embedding API and
does not modify the Chroma collection.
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


DEFAULT_ROLES = [
    "云平台开发工程师",
    "云计算运维工程师",
    "运维工程师",
    "机器学习算法工程师",
    "计算机视觉算法工程师",
    "数据分析师",
    "大数据开发工程师",
    "系统测试工程师",
    "Java 后端开发工程师",
    "售前架构师",
    "解决方案架构师",
    "平台架构师",
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="分析岗位 JD 向量的同类聚合度与类别间分离度。")
    parser.add_argument(
        "--manifest",
        type=Path,
        default=Path("data/evaluation/llm_gen/top207岗位抽样清单.json"),
    )
    parser.add_argument("--persist-dir", type=Path, default=Path("data/chroma_db"))
    parser.add_argument("--collection", default="text_memory")
    parser.add_argument("--roles", nargs="*", default=DEFAULT_ROLES)
    parser.add_argument("--min-samples", type=int, default=5)
    parser.add_argument("--outliers-per-role", type=int, default=3)
    parser.add_argument(
        "--output",
        type=Path,
        default=Path("data/evaluation/llm_gen/job_embedding_geometry_report.json"),
    )
    parser.add_argument(
        "--markdown-output",
        type=Path,
        default=Path("data/evaluation/llm_gen/job_embedding_geometry_report.md"),
    )
    return parser.parse_args()


def normalized(array: np.ndarray) -> np.ndarray:
    norms = np.linalg.norm(array, axis=1, keepdims=True)
    if np.any(norms == 0):
        raise ValueError("检测到零向量，无法计算余弦相似度。")
    return array / norms


def number(value: float) -> float:
    return round(float(value), 6)


def load_role_ids(manifest_path: Path, requested_roles: list[str]) -> dict[str, list[str]]:
    with manifest_path.open("r", encoding="utf-8") as file:
        manifest = json.load(file)
    samples_by_role = {
        item["canonical_position"]: item["sample_ids"]
        for item in manifest["positions"]
    }
    missing = [role for role in requested_roles if role not in samples_by_role]
    if missing:
        raise ValueError(f"抽样清单中不存在岗位：{', '.join(missing)}")
    return {role: samples_by_role[role] for role in requested_roles}


def load_vectors(
    persist_dir: Path,
    collection_name: str,
    role_ids: dict[str, list[str]],
    min_samples: int,
) -> tuple[dict[str, np.ndarray], dict[str, list[dict[str, Any]]], dict[str, Any]]:
    role_by_id = {sample_id: role for role, ids in role_ids.items() for sample_id in ids}
    client = chromadb.PersistentClient(path=str(persist_dir))
    collection = client.get_collection(collection_name)
    result = collection.get(
        ids=list(role_by_id),
        include=["embeddings", "metadatas", "documents"],
    )

    vectors: dict[str, list[list[float]]] = defaultdict(list)
    records: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for sample_id, embedding, metadata, document in zip(
        result["ids"], result["embeddings"], result["metadatas"], result["documents"]
    ):
        role = role_by_id[sample_id]
        vectors[role].append(embedding)
        records[role].append(
            {
                "evidence_id": sample_id,
                "title": (metadata or {}).get("title", ""),
                "source": (metadata or {}).get("source", ""),
                "document_preview": (document or "").replace("\n", " ")[:240],
            }
        )

    excluded = {}
    selected_vectors = {}
    selected_records = {}
    for role in role_ids:
        count = len(vectors[role])
        if count < min_samples:
            excluded[role] = {"stored_count": count, "reason": f"少于最小样本数 {min_samples}"}
            continue
        selected_vectors[role] = normalized(np.asarray(vectors[role], dtype=float))
        selected_records[role] = records[role]
    return selected_vectors, selected_records, excluded


def analyze(
    vectors: dict[str, np.ndarray], records: dict[str, list[dict[str, Any]]], outlier_count: int
) -> dict[str, Any]:
    roles = list(vectors)
    centroids = normalized(np.vstack([vectors[role].mean(axis=0) for role in roles]))
    centroid_similarity = centroids @ centroids.T
    results = {}

    for index, role in enumerate(roles):
        role_vectors = vectors[role]
        own_centroid_scores = role_vectors @ centroids[index]
        pairwise = role_vectors @ role_vectors.T
        pairwise_scores = pairwise[np.triu_indices(len(role_vectors), k=1)]
        other_indices = [other for other in range(len(roles)) if other != index]
        other_scores = role_vectors @ centroids[other_indices].T
        best_other_indices = np.argmax(other_scores, axis=1)
        best_other_scores = np.max(other_scores, axis=1)
        best_other_roles = [roles[other_indices[other]] for other in best_other_indices]
        # Leave-one-out centers prevent a JD from making its own class center
        # artificially closer during the discriminability calculation.
        leave_one_out_centroids = normalized(
            (role_vectors.sum(axis=0, keepdims=True) - role_vectors) / (len(role_vectors) - 1)
        )
        leave_one_out_scores = np.sum(role_vectors * leave_one_out_centroids, axis=1)
        margins = leave_one_out_scores - best_other_scores
        nearest_other_index = max(other_indices, key=lambda other: centroid_similarity[index, other])

        outlier_order = np.argsort(own_centroid_scores)[:outlier_count]
        outliers = []
        for item_index in outlier_order:
            record = dict(records[role][int(item_index)])
            record.update(
                {
                    "similarity_to_own_centroid": number(own_centroid_scores[item_index]),
                    "nearest_other_role": best_other_roles[item_index],
                    "margin_to_nearest_other_centroid": number(margins[item_index]),
                }
            )
            outliers.append(record)

        results[role] = {
            "sample_count": len(role_vectors),
            "within_role_pairwise_cosine": {
                "mean": number(np.mean(pairwise_scores)),
                "median": number(np.median(pairwise_scores)),
                "p05": number(np.percentile(pairwise_scores, 5)),
                "minimum": number(np.min(pairwise_scores)),
            },
            "similarity_to_own_centroid": {
                "mean": number(np.mean(own_centroid_scores)),
                "p05": number(np.percentile(own_centroid_scores, 5)),
                "minimum": number(np.min(own_centroid_scores)),
            },
            "nearest_foreign_centroid": {
                "role": roles[nearest_other_index],
                "cosine_similarity": number(centroid_similarity[index, nearest_other_index]),
                "cosine_distance": number(1 - centroid_similarity[index, nearest_other_index]),
            },
            "centroid_discriminability": {
                "method": "留一法：每条 JD 与不含自身的本岗位中心及所有外部岗位中心比较。",
                "assignment_accuracy": number(np.mean(leave_one_out_scores >= best_other_scores)),
                "mean_margin": number(np.mean(margins)),
                "p05_margin": number(np.percentile(margins, 5)),
                "negative_margin_count": int(np.sum(margins < 0)),
            },
            "outliers": outliers,
        }

    center_pairs = []
    for left in range(len(roles)):
        for right in range(left + 1, len(roles)):
            similarity = centroid_similarity[left, right]
            center_pairs.append(
                {
                    "role_a": roles[left],
                    "role_b": roles[right],
                    "cosine_similarity": number(similarity),
                    "cosine_distance": number(1 - similarity),
                }
            )
    center_pairs.sort(key=lambda item: item["cosine_similarity"], reverse=True)
    return {"roles": roles, "per_role": results, "centroid_pairs": center_pairs}


def classify_value(value: float, high: float, medium: float) -> str:
    if value >= high:
        return "高"
    if value >= medium:
        return "中等"
    return "低"


def build_markdown(report: dict[str, Any]) -> str:
    analysis = report["analysis"]
    per_role = analysis["per_role"]
    within_means = [item["within_role_pairwise_cosine"]["mean"] for item in per_role.values()]
    weighted_correct = sum(
        item["sample_count"] * item["centroid_discriminability"]["assignment_accuracy"]
        for item in per_role.values()
    )
    nearest_pair = analysis["centroid_pairs"][0]
    farthest_pair = analysis["centroid_pairs"][-1]
    total_samples = sum(item["sample_count"] for item in per_role.values())
    lines = [
        "# JD 嵌入空间几何检验报告",
        "",
        f"生成时间：{report['generated_at']}  ",
        f"向量库：`{report['collection']}`，共选取 {len(analysis['roles'])} 个规范岗位、{report['selected_document_count']} 条 JD。",
        "",
        "## 口径",
        "",
        "- 对 Chroma 已保存向量做 L2 归一化后，以余弦相似度计算。余弦距离为 `1 - 相似度`，越大表示岗位中心越远。",
        "- 同岗位聚合度：该岗位所有 JD 两两相似度的均值，以及每条 JD 到本岗位中心的相似度。",
        "- 可判别性：对每条 JD 用不含该条 JD 的同岗位中心（留一法）与所有外部岗位中心比较，中心最高者等于其规范岗位的比例；平均边际为“本岗位中心相似度 - 最近外部中心相似度”。",
        "- 当前入库文本是 `岗位标题 + 职位描述`，标题也参与嵌入。因此本结果反映现有检索库的实际几何结构，但会高估仅凭 JD 正文可区分的程度。",
        "",
        "## 结论摘要",
        "",
        f"- **不同岗位中心并非普遍相距很远。** 12 个岗位中心的最近一对是“{nearest_pair['role_a']}”与“{nearest_pair['role_b']}”，余弦相似度为 {nearest_pair['cosine_similarity']:.3f}、距离仅 {nearest_pair['cosine_distance']:.3f}；售前/解决方案架构、解决方案/平台架构、机器学习/计算机视觉也均属于高重叠的相邻岗位对。",
        f"- **跨领域岗位能够拉开距离。** 本组最远的中心对是“{farthest_pair['role_a']}”与“{farthest_pair['role_b']}”，相似度 {farthest_pair['cosine_similarity']:.3f}、距离 {farthest_pair['cosine_distance']:.3f}。因此，现有向量空间更像由若干相近岗位簇组成，而不是 12 个均匀分离的类别。",
        f"- **同一规范岗位的 JD 整体较集中。** 同岗位两两相似度均值位于 {min(within_means):.3f}-{max(within_means):.3f}；在这 600 条样本上的留一法中心归属正确率为 {weighted_correct / total_samples:.1%}。这说明每个岗位的主干特征可形成中心，但不意味着所有样本都同样具有代表性。",
        "- **对检索准确率的含义：** 对相邻岗位，单靠向量分数难以表达岗位边界，应结合规范岗位、关键技能/职责约束与重排序；对偏离中心的 JD，应优先人工复核其标题与职责是否一致，或降低其检索权重。",
        "",
        "## 同岗位聚合与中心判别",
        "",
        "| 岗位 | 样本 | 同岗位两两均值 | 两两 P05 | 到本中心均值 | 最近外部中心 | 外部中心相似度 | 中心归属正确率 | 平均边际 |",
        "| --- | ---: | ---: | ---: | ---: | --- | ---: | ---: | ---: |",
    ]
    for role in analysis["roles"]:
        item = analysis["per_role"][role]
        within = item["within_role_pairwise_cosine"]
        own = item["similarity_to_own_centroid"]
        foreign = item["nearest_foreign_centroid"]
        disc = item["centroid_discriminability"]
        lines.append(
            f"| {role} | {item['sample_count']} | {within['mean']:.3f} | {within['p05']:.3f} | "
            f"{own['mean']:.3f} | {foreign['role']} | {foreign['cosine_similarity']:.3f} | "
            f"{disc['assignment_accuracy']:.1%} | {disc['mean_margin']:.3f} |"
        )
    lines.extend([
        "",
        "## 最接近的岗位中心对",
        "",
        "以下岗位对在本次选择中最容易发生语义重叠；并不意味着标注错误，但应作为 JD 标准化与检索重排序的重点对象。",
        "",
        "| 岗位 A | 岗位 B | 中心相似度 | 中心距离 |",
        "| --- | --- | ---: | ---: |",
    ])
    for item in analysis["centroid_pairs"][:12]:
        lines.append(
            f"| {item['role_a']} | {item['role_b']} | {item['cosine_similarity']:.3f} | {item['cosine_distance']:.3f} |"
        )
    lines.extend(["", "## 最偏离本岗位中心的 JD", ""])
    for role in analysis["roles"]:
        item = analysis["per_role"][role]
        lines.append(f"### {role}")
        lines.append("")
        for outlier in item["outliers"]:
            lines.append(
                f"- `{outlier['evidence_id']}`，标题：{outlier['title'] or '未提供'}；"
                f"到本中心：{outlier['similarity_to_own_centroid']:.3f}；"
                f"最近外部中心：{outlier['nearest_other_role']}；"
                f"边际：{outlier['margin_to_nearest_other_centroid']:.3f}。"
            )
        lines.append("")
    return "\n".join(lines)


def main() -> None:
    args = parse_args()
    role_ids = load_role_ids(args.manifest, args.roles)
    vectors, records, excluded = load_vectors(
        args.persist_dir, args.collection, role_ids, args.min_samples
    )
    if len(vectors) < 2:
        raise RuntimeError("可分析岗位少于两个，无法比较岗位中心。")
    analysis = analyze(vectors, records, args.outliers_per_role)
    report = {
        "generated_at": datetime.now().astimezone().isoformat(timespec="seconds"),
        "collection": args.collection,
        "persist_dir": str(args.persist_dir),
        "manifest": str(args.manifest),
        "embedding_source": "Chroma 中既有 JD 向量；入库文本包含岗位标题与职位描述。",
        "selected_document_count": sum(len(values) for values in vectors.values()),
        "excluded_roles": excluded,
        "analysis": analysis,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    args.markdown_output.write_text(build_markdown(report), encoding="utf-8")
    print(f"分析岗位：{', '.join(analysis['roles'])}")
    print(f"报告已写入：{args.output}")
    print(f"报告已写入：{args.markdown_output}")


if __name__ == "__main__":
    main()
