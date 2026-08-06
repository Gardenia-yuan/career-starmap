"""跨年度能力簇追踪实验代码。

该模块不进入第一版新岗位发现主流程。待全量数据和人工标注集准备完成后，
可重新评估阈值、分裂合并事件和间隔窗口重连策略。
"""

from __future__ import annotations

from typing import Any, Dict, List, Set, Tuple


def ordinary_jaccard(left: Set[str], right: Set[str]) -> float:
    union = left | right
    return len(left & right) / len(union) if union else 0.0


def weighted_jaccard(left: Set[str], right: Set[str], weights: Dict[str, float]) -> float:
    union = left | right
    if not union:
        return 0.0
    numerator = sum(weights.get(item, 1.0) for item in left & right)
    denominator = sum(weights.get(item, 1.0) for item in union)
    return numerator / denominator if denominator else 0.0


def track_similarity(left: Dict[str, Any], right: Dict[str, Any], idf: Dict[str, float]) -> float:
    skill_score = weighted_jaccard(set(left["skills"]), set(right["skills"]), idf)
    duty_score = ordinary_jaccard(set(left["duties"]), set(right["duties"]))
    return 0.75 * skill_score + 0.25 * duty_score


def track_clusters(
    clusters_by_year: Dict[int, List[Dict[str, Any]]],
    idf: Dict[str, float],
    min_similarity: float = 0.30,
) -> List[Dict[str, Any]]:
    """执行旧版相邻年度一对一贪心匹配，仅供后续实验。"""
    tracks: List[Dict[str, Any]] = []
    next_id = 1
    for year in sorted(clusters_by_year):
        candidates: List[Tuple[float, int, int]] = []
        for track_index, track in enumerate(tracks):
            if track["years"][-1] != year - 1:
                continue
            for cluster_index, cluster in enumerate(clusters_by_year[year]):
                similarity = track_similarity(track["clusters"][-1], cluster, idf)
                if similarity >= min_similarity:
                    candidates.append((similarity, track_index, cluster_index))
        candidates.sort(key=lambda item: (-item[0], item[1], item[2]))
        matched_tracks: Set[int] = set()
        matched_clusters: Set[int] = set()
        for similarity, track_index, cluster_index in candidates:
            if track_index in matched_tracks or cluster_index in matched_clusters:
                continue
            track = tracks[track_index]
            cluster = clusters_by_year[year][cluster_index]
            track["clusters"].append(cluster)
            track["years"].append(year)
            track["transition_similarities"].append(round(similarity, 6))
            matched_tracks.add(track_index)
            matched_clusters.add(cluster_index)
        for cluster_index, cluster in enumerate(clusters_by_year[year]):
            if cluster_index not in matched_clusters:
                tracks.append({
                    "track_id": f"TRACK_{next_id:03d}",
                    "years": [year],
                    "clusters": [cluster],
                    "transition_similarities": [],
                })
                next_id += 1
    return tracks
