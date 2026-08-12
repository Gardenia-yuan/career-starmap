"""Build a traceable ChallengerConfig from one deterministic diagnosis."""

from __future__ import annotations

from ..evidence.bundle_builder import canonical_hash
from .genome import mutate_genome
from .schemas import ChallengerConfig, EvolutionDiagnosis, GovernanceGenome


def build_challenger(
    champion: GovernanceGenome, diagnosis: EvolutionDiagnosis
) -> ChallengerConfig:
    genome, diff = mutate_genome(champion, diagnosis)
    payload = {
        "parent": champion.genome_version,
        "diagnosis": diagnosis.diagnosis_id,
        "genome": genome.model_dump(mode="json"),
        "diff": [row.model_dump(mode="json") for row in diff],
    }
    return ChallengerConfig(
        challenger_id="CHALLENGER_" + canonical_hash(payload)[:24].upper(),
        parent_genome_version=champion.genome_version,
        diagnosis_id=diagnosis.diagnosis_id,
        genome=genome,
        diff=diff,
        automatic_promotion_allowed=False,
    )

