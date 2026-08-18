"""Whitelist-only deterministic GovernanceGenome mutation."""

from __future__ import annotations

from ..evidence.bundle_builder import canonical_hash
from ..schemas import SupportLevel
from .schemas import EvolutionDiagnosis, GenomeDiff, GovernanceGenome


IMMUTABLE_RULES = [
    "dataset_isolation",
    "gold_blind_holdout_protection",
    "evidence_subject_ownership",
    "formal_dictionary_human_approval",
    "registry_write_forbidden",
    "partial_year_deletion_protection",
    "whole_batch_budget_preflight",
    "safe_output_directory",
]


def default_genome() -> GovernanceGenome:
    return GovernanceGenome(
        genome_version="champion.v1",
        immutable_safety_rules_hash=canonical_hash(IMMUTABLE_RULES),
    )


def mutate_genome(
    champion: GovernanceGenome,
    diagnosis: EvolutionDiagnosis,
) -> tuple[GovernanceGenome, list[GenomeDiff]]:
    falsifier = champion.falsifier
    auditor = champion.auditor
    router = champion.router
    memory = champion.memory
    diffs: list[GenomeDiff] = []
    for path in diagnosis.suggested_strategy_dimensions:
        if len(diffs) >= 2:
            break
        if path == "falsifier.search_top_k" and falsifier.search_top_k < 5:
            before = falsifier.search_top_k
            falsifier = falsifier.model_copy(update={"search_top_k": before + 1})
            diffs.append(GenomeDiff(path=path, before=before, after=before + 1))
        elif path == "falsifier.mandatory_boundary_check" and not falsifier.mandatory_boundary_check:
            falsifier = falsifier.model_copy(update={"mandatory_boundary_check": True})
            diffs.append(GenomeDiff(path=path, before=False, after=True))
        elif path == "falsifier.reviewed_case_top_k" and falsifier.reviewed_case_top_k < 3:
            before = falsifier.reviewed_case_top_k
            falsifier = falsifier.model_copy(update={"reviewed_case_top_k": before + 1})
            memory = memory.model_copy(update={"top_k": max(memory.top_k, before + 1)})
            diffs.append(GenomeDiff(path=path, before=before, after=before + 1))
        elif path == "auditor.max_extra_evidence" and auditor.max_extra_evidence < 5:
            before = auditor.max_extra_evidence
            auditor = auditor.model_copy(update={"max_extra_evidence": before + 1})
            diffs.append(GenomeDiff(path=path, before=before, after=before + 1))
        elif path == "auditor.source_risk_trigger" and auditor.source_risk_trigger is SupportLevel.MEDIUM:
            auditor = auditor.model_copy(update={"source_risk_trigger": SupportLevel.LOW})
            diffs.append(GenomeDiff(path=path, before="MEDIUM", after="LOW"))
        elif path == "router.pro_similarity_lower" and router.pro_similarity_lower > 0.5:
            before = router.pro_similarity_lower
            after = max(0.5, round(before - 0.02, 2))
            router = router.model_copy(update={"pro_similarity_lower": after})
            diffs.append(GenomeDiff(path=path, before=before, after=after))
        elif path == "memory.top_k" and memory.top_k < 3:
            before = memory.top_k
            memory = memory.model_copy(update={"top_k": before + 1})
            diffs.append(GenomeDiff(path=path, before=before, after=before + 1))
    if not diffs:
        raise ValueError("NO_LEGAL_GENOME_MUTATION_AVAILABLE")
    version_payload = {
        "parent": champion.genome_version,
        "diagnosis": diagnosis.diagnosis_id,
        "diff": [row.model_dump(mode="json") for row in diffs],
    }
    challenger = GovernanceGenome(
        genome_version="challenger." + canonical_hash(version_payload)[:12],
        falsifier=falsifier,
        auditor=auditor,
        router=router,
        memory=memory,
        immutable_safety_rules_hash=champion.immutable_safety_rules_hash,
    )
    return challenger, diffs
