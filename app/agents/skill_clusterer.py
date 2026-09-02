"""Dependency-constrained agglomerative clustering for learning-path skills."""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable


@dataclass
class _Cluster:
    skills: list[str]
    members: list[int]
    first_index: int


class ConstrainedSkillClusterer:
    """Group skills by embedding similarity while preserving dependency order.

    This is average-linkage HAC. Pair similarities are updated incrementally
    after each merge, while every accepted merge is checked against the
    quotient dependency graph. The quotient graph must remain a DAG, which is
    stronger than merely checking direct two-way edges.
    """

    def __init__(
        self,
        embedding_path: Path | None,
        prerequisites: dict[str, list[str]],
        *,
        max_groups: int = 8,
    ) -> None:
        self.max_groups = max(1, max_groups)
        self._prerequisites = prerequisites
        self._embeddings = self._load_embeddings(embedding_path) if embedding_path else {}

    @staticmethod
    def _load_embeddings(path: Path) -> dict[str, list[float]]:
        """Load vectors keyed case-insensitively by skill name."""
        try:
            payload = json.loads(path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return {}
        except json.JSONDecodeError as exc:
            raise ValueError(f"Invalid skill embedding JSON: {path}") from exc

        records = payload.get("embeddings", [])
        if not isinstance(records, list):
            raise ValueError(f"Invalid embeddings array: {path}")
        vectors: dict[str, list[float]] = {}
        for record in records:
            if not isinstance(record, dict):
                continue
            skill = record.get("skill")
            vector = record.get("embedding")
            if not isinstance(skill, str) or not isinstance(vector, list):
                continue
            if vector and all(isinstance(value, (int, float)) for value in vector):
                vectors[skill.casefold()] = [float(value) for value in vector]
        return vectors

    def cluster(
        self,
        ordered_skills: Iterable[str],
        embeddings: dict[str, list[float]] | None = None,
    ) -> list[list[str]]:
        """Return dependency-safe groups in a valid learning order."""
        if embeddings is not None:
            self._embeddings = {str(name).casefold(): vector for name, vector in embeddings.items()}
        skills = list(dict.fromkeys(skill for skill in ordered_skills if skill.strip()))
        if not skills:
            return []
        position = {skill.casefold(): index for index, skill in enumerate(skills)}

        active: dict[int, _Cluster] = {
            index: _Cluster([skill], [index], index)
            for index, skill in enumerate(skills)
        }
        similarities = self._initial_similarities(skills)
        next_id = len(active)
        target_groups = min(self.max_groups, max(1, math.ceil(math.sqrt(len(skills)))))

        while len(active) > target_groups:
            graph = self._build_graph(active)
            candidate = self._best_merge(active, similarities, graph)
            if candidate is None:
                break
            left, right = candidate
            left_cluster, right_cluster = active[left], active[right]
            merged_id = next_id
            next_id += 1
            merged = _Cluster(
                skills=left_cluster.skills + right_cluster.skills,
                members=left_cluster.members + right_cluster.members,
                first_index=min(left_cluster.first_index, right_cluster.first_index),
            )

            for other in list(active):
                if other in (left, right):
                    continue
                old_left = similarities.get(self._pair_key(left, other), -1.0)
                old_right = similarities.get(self._pair_key(right, other), -1.0)
                weighted = (
                    old_left * len(left_cluster.members)
                    + old_right * len(right_cluster.members)
                ) / (len(left_cluster.members) + len(right_cluster.members))
                similarities[self._pair_key(merged_id, other)] = weighted

            for key in list(similarities):
                if left in key or right in key:
                    del similarities[key]
            del active[left]
            del active[right]
            active[merged_id] = merged

        return self._topological_clusters(active, position)

    @staticmethod
    def _pair_key(left: int, right: int) -> tuple[int, int]:
        return (left, right) if left < right else (right, left)

    def _initial_similarities(self, skills: list[str]) -> dict[tuple[int, int], float]:
        similarities: dict[tuple[int, int], float] = {}
        for left in range(len(skills)):
            for right in range(left + 1, len(skills)):
                score = self._cosine(
                    self._embeddings.get(skills[left].casefold()),
                    self._embeddings.get(skills[right].casefold()),
                )
                similarities[(left, right)] = score if score is not None else -1.0
        return similarities

    def _best_merge(
        self,
        active: dict[int, _Cluster],
        similarities: dict[tuple[int, int], float],
        graph: dict[int, set[int]],
    ) -> tuple[int, int] | None:
        candidates = []
        ids = list(active)
        for offset, left in enumerate(ids):
            for right in ids[offset + 1 :]:
                candidates.append(
                    (
                        similarities.get(self._pair_key(left, right), -1.0),
                        -active[left].first_index,
                        -active[right].first_index,
                        left,
                        right,
                    )
                )
        candidates.sort(reverse=True)
        for _, _, _, left, right in candidates:
            if self._merge_keeps_dag(graph, left, right):
                return left, right
        return None

    def _build_graph(self, clusters: dict[int, _Cluster]) -> dict[int, set[int]]:
        owner = {
            skill.casefold(): cluster_id
            for cluster_id, cluster in clusters.items()
            for skill in cluster.skills
        }
        graph = {cluster_id: set() for cluster_id in clusters}
        for dependent, prerequisites in self._prerequisites.items():
            dependent_owner = owner.get(dependent.casefold())
            if dependent_owner is None:
                continue
            for prerequisite in prerequisites:
                prerequisite_owner = owner.get(prerequisite.casefold())
                if prerequisite_owner is None or prerequisite_owner == dependent_owner:
                    continue
                graph[prerequisite_owner].add(dependent_owner)
        return graph

    @staticmethod
    def _merge_keeps_dag(graph: dict[int, set[int]], left: int, right: int) -> bool:
        merged_id = max(graph, default=-1) + 1
        remap = {left: merged_id, right: merged_id}
        trial = {remap.get(node, node): set() for node in graph if node not in (left, right)}
        trial[merged_id] = set()
        for source, successors in graph.items():
            mapped_source = remap.get(source, source)
            for target in successors:
                mapped_target = remap.get(target, target)
                if mapped_source != mapped_target:
                    trial[mapped_source].add(mapped_target)
        indegree = {node: 0 for node in trial}
        for successors in trial.values():
            for target in successors:
                indegree[target] += 1
        queue = [node for node, degree in indegree.items() if degree == 0]
        visited = 0
        while queue:
            current = queue.pop()
            visited += 1
            for successor in trial[current]:
                indegree[successor] -= 1
                if indegree[successor] == 0:
                    queue.append(successor)
        return visited == len(trial)

    def _topological_clusters(
        self,
        clusters: dict[int, _Cluster],
        position: dict[str, int],
    ) -> list[list[str]]:
        graph = self._build_graph(clusters)
        indegree = {node: 0 for node in graph}
        for successors in graph.values():
            for target in successors:
                indegree[target] += 1
        ready = sorted(
            (node for node, degree in indegree.items() if degree == 0),
            key=lambda node: clusters[node].first_index,
        )
        result: list[list[str]] = []
        while ready:
            current = ready.pop(0)
            result.append(
                sorted(
                    clusters[current].skills,
                    key=lambda skill: position.get(skill.casefold(), len(position)),
                )
            )
            for successor in sorted(graph[current], key=lambda node: clusters[node].first_index):
                indegree[successor] -= 1
                if indegree[successor] == 0:
                    ready.append(successor)
            ready.sort(key=lambda node: clusters[node].first_index)
        if len(result) != len(clusters):
            raise ValueError("Skill cluster dependency graph contains a cycle")
        return result

    @staticmethod
    def _cosine(left: list[float] | None, right: list[float] | None) -> float | None:
        if not left or not right or len(left) != len(right):
            return None
        dot = sum(a * b for a, b in zip(left, right))
        left_norm = math.sqrt(sum(value * value for value in left))
        right_norm = math.sqrt(sum(value * value for value in right))
        if not left_norm or not right_norm:
            return None
        return dot / (left_norm * right_norm)


__all__ = ["ConstrainedSkillClusterer"]
