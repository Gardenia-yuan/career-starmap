"""Common, auditable adapters for competition community detection backends.

The adapters only partition an already-built weighted skill graph. Candidate
normalisation, support gates and semantic governance remain downstream so every
backend is compared under the same evidence contract.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import time
from typing import Iterable, Mapping, Protocol

import networkx as nx

from src.discovery.new_job_discovery import louvain_local_moving


WeightedAdjacency = Mapping[str, Mapping[str, float]]


def canonical_communities(communities: Iterable[Iterable[str]]) -> tuple[tuple[str, ...], ...]:
    """Return a stable, duplicate-free representation shared by all backends."""

    unique = {tuple(sorted(set(group))) for group in communities if group}
    return tuple(sorted(unique, key=lambda group: (-len(group), group)))


def partition_sha256(communities: Iterable[Iterable[str]]) -> str:
    canonical = canonical_communities(communities)
    payload = json.dumps([list(group) for group in canonical]).encode("utf-8")
    return hashlib.sha256(payload).hexdigest()


def graph_from_adjacency(adjacency: WeightedAdjacency) -> nx.Graph:
    graph = nx.Graph()
    graph.add_nodes_from(sorted(adjacency))
    for left in sorted(adjacency):
        for right, raw_weight in sorted(adjacency[left].items()):
            if left <= right:
                graph.add_edge(left, right, weight=float(raw_weight))
    return graph


@dataclass(frozen=True)
class CommunityRunConfig:
    resolution: float = 1.0
    seed: int = 2026
    weight_field: str = "weight"


@dataclass(frozen=True)
class CommunityRunResult:
    backend: str
    communities: tuple[tuple[str, ...], ...]
    node_count: int
    community_count: int
    partition_sha256: str
    runtime_seconds: float
    config: CommunityRunConfig


class CommunityBackend(Protocol):
    name: str

    def detect(self, adjacency: WeightedAdjacency, config: CommunityRunConfig) -> CommunityRunResult:
        ...


class _BaseBackend:
    name = "base"

    def _partition(
        self, adjacency: WeightedAdjacency, config: CommunityRunConfig
    ) -> Iterable[Iterable[str]]:
        raise NotImplementedError

    def detect(self, adjacency: WeightedAdjacency, config: CommunityRunConfig) -> CommunityRunResult:
        started = time.perf_counter()
        communities = canonical_communities(self._partition(adjacency, config))
        runtime = time.perf_counter() - started
        covered = {node for group in communities for node in group}
        expected = set(adjacency)
        if covered != expected:
            missing = sorted(expected - covered)[:5]
            extra = sorted(covered - expected)[:5]
            raise ValueError(f"{self.name} is not a partition: missing={missing}, extra={extra}")
        if sum(map(len, communities)) != len(covered):
            raise ValueError(f"{self.name} returned overlapping communities")
        return CommunityRunResult(
            backend=self.name,
            communities=communities,
            node_count=len(covered),
            community_count=len(communities),
            partition_sha256=partition_sha256(communities),
            runtime_seconds=runtime,
            config=config,
        )


class CurrentDeterministicLouvainBackend(_BaseBackend):
    name = "current_deterministic_louvain_first_phase"

    def _partition(
        self, adjacency: WeightedAdjacency, config: CommunityRunConfig
    ) -> Iterable[Iterable[str]]:
        # The frozen implementation is deterministic; seed is retained in the
        # shared contract to keep invocation metadata comparable.
        materialized = {
            node: {neighbor: float(weight) for neighbor, weight in neighbors.items()}
            for node, neighbors in adjacency.items()
        }
        return louvain_local_moving(materialized, resolution=config.resolution)


class StandardLouvainBackend(_BaseBackend):
    name = "standard_multilevel_louvain"

    def _partition(
        self, adjacency: WeightedAdjacency, config: CommunityRunConfig
    ) -> Iterable[Iterable[str]]:
        graph = graph_from_adjacency(adjacency)
        return nx.community.louvain_communities(
            graph,
            weight=config.weight_field,
            resolution=config.resolution,
            seed=config.seed,
        )


class LeidenBackend(_BaseBackend):
    name = "leiden"

    def _partition(
        self, adjacency: WeightedAdjacency, config: CommunityRunConfig
    ) -> Iterable[Iterable[str]]:
        try:
            import igraph as ig
            import leidenalg
        except ImportError as exc:  # pragma: no cover - exercised by deployment preflight
            raise RuntimeError(
                "Leiden backend requires python-igraph and leidenalg from requirements-experiments.txt"
            ) from exc

        graph = graph_from_adjacency(adjacency)
        nodes = sorted(graph.nodes)
        index = {node: position for position, node in enumerate(nodes)}
        edge_pairs = list(graph.edges)
        target = ig.Graph(
            n=len(nodes),
            edges=[(index[left], index[right]) for left, right in edge_pairs],
            directed=False,
        )
        target.es[config.weight_field] = [
            float(graph[left][right][config.weight_field]) for left, right in edge_pairs
        ]
        partition = leidenalg.find_partition(
            target,
            leidenalg.RBConfigurationVertexPartition,
            weights=config.weight_field,
            resolution_parameter=config.resolution,
            seed=config.seed,
        )
        return ({nodes[position] for position in group} for group in partition)


BACKENDS: dict[str, type[_BaseBackend]] = {
    CurrentDeterministicLouvainBackend.name: CurrentDeterministicLouvainBackend,
    StandardLouvainBackend.name: StandardLouvainBackend,
    LeidenBackend.name: LeidenBackend,
}


def get_community_backend(name: str) -> CommunityBackend:
    try:
        return BACKENDS[name]()
    except KeyError as exc:
        raise ValueError(f"Unsupported community backend: {name}; allowed={sorted(BACKENDS)}") from exc
