"""Run the repository's evidence-constrained RAG module inside the platform.

The RAG project remains an independent service directory.  This adapter only
loads its lightweight, offline path and converts normalized JD records at the
existing integration boundary; it does not duplicate the extraction method.
"""

from __future__ import annotations

import sys
from functools import lru_cache
from pathlib import Path
from typing import Any, Iterable, Mapping

from .rag_adapter import normalized_jd_to_rag_record


class _MemoryRetriever:
    """Small retriever used by the offline closed-loop demonstration."""

    def __init__(self) -> None:
        self.documents: list[Any] = []

    def add_documents(self, documents: Iterable[Any]) -> None:
        self.documents.extend(documents)

    def search(self, _query: str, *, k: int = 12) -> list[Any]:
        return self.documents[: max(1, int(k))]


def _evidence_skill_level(item: Mapping[str, Any]) -> str:
    """Map only explicit proficiency cues already present in evidence snippets."""

    evidence = " ".join(str(value) for value in item.get("snippets") or [])
    if "精通" in evidence:
        return "expert"
    if "熟练掌握" in evidence or "熟练" in evidence:
        return "proficient"
    if "熟悉" in evidence:
        return "familiar"
    if "了解" in evidence:
        return "basic"
    return "unknown"


@lru_cache(maxsize=1)
def _rag_components() -> tuple[Any, Any, Any, set[str]]:
    root = Path(__file__).resolve().parents[2]
    service_root = root / "services" / "rag-job-definition"
    if not service_root.is_dir():
        raise RuntimeError("RAG service directory is unavailable")
    service_path = str(service_root)
    if service_path not in sys.path:
        sys.path.insert(0, service_path)

    from rag.config import SKILL_PATTERNS
    from rag.definition_generator import JobDefinitionGenerator
    from rag.evidence_store import EvidenceStore
    from rag.models import JobRecord

    return EvidenceStore, JobDefinitionGenerator, JobRecord, set(SKILL_PATTERNS)


def build_evidence_constrained_definition(
    records: Iterable[Mapping[str, Any]],
    *,
    requirement: str,
    role_name: str,
) -> dict[str, Any]:
    """Build a grounded job definition with the existing offline RAG method."""

    EvidenceStore, JobDefinitionGenerator, JobRecord, controlled_skills = (
        _rag_components()
    )
    native_records = [dict(record) for record in records]
    if not native_records:
        raise ValueError("at least one normalized JD is required for RAG definition")

    rag_records = [JobRecord(**normalized_jd_to_rag_record(record)) for record in native_records]
    store = EvidenceStore(rag_records, retriever=_MemoryRetriever())
    definition = JobDefinitionGenerator(store).generate_from_records(
        requirement,
        rag_records,
        role_name=role_name,
    ).to_dict()

    # Dynamic candidates are useful for recall but may contain partial phrases.
    # The platform publication path retains only controlled RAG skills or skills
    # already extracted by the frozen main dictionary.
    extracted_skills = {
        str(item.get("standard_name") or "").strip()
        for record in native_records
        for item in (record.get("normalized_skills") or record.get("skills") or [])
        if isinstance(item, Mapping)
    }
    allowed_skills = controlled_skills | extracted_skills
    for field in ("required_skills", "bonus_skills"):
        definition[field] = [
            item
            for item in definition.get(field) or []
            if str(item.get("skill") or "").strip() in allowed_skills
        ]
        for item in definition[field]:
            item.setdefault("minimum_level", _evidence_skill_level(item))
    if not definition.get("required_skills"):
        raise ValueError("RAG definition produced no controlled required skills")

    definition["generation_mode"] = "offline_evidence_constrained_rag"
    definition["validation_policy"] = (
        "复用岗位定义 RAG 的证据聚合；只保留受控词表或冻结字典已抽取技能，"
        "且待审核能力不能进入正式图谱或匹配分数。"
    )
    definition["runtime"] = {
        "service": "rag-job-definition",
        "retrieval": "fixed_normalized_jd_window",
        "external_model_called": False,
    }
    return definition
