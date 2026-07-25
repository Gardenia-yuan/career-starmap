"""Thin adapters that connect independently developed project modules."""

from .contracts import canonical_normalized_jd
from .lineage import LineageCrosswalk

__all__ = ["LineageCrosswalk", "canonical_normalized_jd"]
