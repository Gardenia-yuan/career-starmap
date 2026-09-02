from __future__ import annotations

import pytest

from src.discovery.community_backends import (
    CommunityRunConfig,
    CurrentDeterministicLouvainBackend,
    StandardLouvainBackend,
    get_community_backend,
)


@pytest.fixture
def adjacency() -> dict[str, dict[str, float]]:
    edges = {
        "a": {"b": 4.0, "c": 3.0},
        "b": {"a": 4.0, "c": 3.0},
        "c": {"a": 3.0, "b": 3.0, "d": 0.1},
        "d": {"c": 0.1, "e": 4.0, "f": 3.0},
        "e": {"d": 4.0, "f": 3.0},
        "f": {"d": 3.0, "e": 3.0},
    }
    return edges


@pytest.mark.parametrize("backend_type", [CurrentDeterministicLouvainBackend, StandardLouvainBackend])
def test_backends_cover_nodes_once_and_repeat(adjacency, backend_type):
    backend = backend_type()
    config = CommunityRunConfig(seed=17)
    first = backend.detect(adjacency, config)
    second = backend.detect(adjacency, config)
    flattened = [node for group in first.communities for node in group]
    assert sorted(flattened) == sorted(adjacency)
    assert first.partition_sha256 == second.partition_sha256


def test_unknown_backend_is_rejected():
    with pytest.raises(ValueError, match="Unsupported community backend"):
        get_community_backend("unknown")
