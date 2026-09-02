from __future__ import annotations

import json
from dataclasses import dataclass, asdict, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from langchain_core.documents import Document

@dataclass(frozen=True)
class JobRecord:
    evidence_id: str
    title: str
    description: str
    company: str = ""
    city: str = ""
    published_at: str = ""
    year: str = ""
    provider: str = ""
    source_file: str = ""
    source_row: int = 0
    source_type: str = "JD"
    lineage: dict[str, Any] = field(default_factory=dict)
    min_salary: str = ""
    max_salary: str = ""
    education_requirement: str = ""
    experience_requirement: str = ""

    @property
    def text(self) -> str:
        return f"岗位：{self.title}\n职位描述：{self.description}"

    @staticmethod
    def extract_description(full_text: str) -> str:
        """从 Document 正文还原描述，保留原 JD 中的换行。"""
        marker = "职位描述："
        position = full_text.find(marker)
        return full_text[position + len(marker) :].strip() if position >= 0 else full_text.strip()

    def to_dict(self) -> dict[str, Any]:
        """用于 JSON/JSONL 序列化的完整记录。"""
        return {
            "evidence_id": self.evidence_id,
            "title": self.title,
            "description": self.description,
            "company": self.company,
            "city": self.city,
            "published_at": self.published_at,
            "year": self.year,
            "provider": self.provider,
            "source_file": self.source_file,
            "source_row": self.source_row,
            "source_type": self.source_type,
            "lineage": dict(self.lineage),
            "min_salary": self.min_salary,
            "max_salary": self.max_salary,
            "education_requirement": self.education_requirement,
            "experience_requirement": self.experience_requirement,
        }

    def to_document_metadata(self) -> dict[str, Any]:
        """Chroma/BM25 检索时使用的元数据。"""
        return {
            "chunk_id": self.evidence_id,
            "filename": self.source_file,
            "source": self.source_file,
            "source_row": self.source_row,
            "title": self.title,
            "company": self.company,
            "city": self.city,
            "year": self.year,
            "provider": self.provider,
            "source_type": self.source_type,
            "published_at": self.published_at,
            "lineage_json": json.dumps(
                self.lineage, ensure_ascii=False, sort_keys=True
            ),
            "min_salary": self.min_salary,
            "max_salary": self.max_salary,
            "education_requirement": self.education_requirement,
            "experience_requirement": self.experience_requirement,
        }

    @classmethod
    def from_document(
        cls, 
        metadata: dict[str, Any],
        page_content: str = "",
    ) -> JobRecord:
        raw_lineage = metadata.get("lineage_json") or "{}"
        try:
            lineage = json.loads(raw_lineage) if isinstance(raw_lineage, str) else {}
        except json.JSONDecodeError:
            lineage = {}
        return cls(
            evidence_id=metadata.get("chunk_id", ""),
            title=metadata.get("title", ""),
            description=metadata.get("description") or cls.extract_description(page_content),
            company=metadata.get("company", ""),
            city=metadata.get("city", ""),
            published_at=metadata.get("published_at", ""),
            year=metadata.get("year", ""),
            provider=metadata.get("provider", ""),
            source_file=metadata.get("filename", ""),
            source_row=metadata.get("source_row", 0),
            source_type=metadata.get("source_type", "JD"),
            lineage=lineage if isinstance(lineage, dict) else {},
            min_salary=metadata.get("min_salary", ""),
            max_salary=metadata.get("max_salary", ""),
            education_requirement=metadata.get("education_requirement", ""),
            experience_requirement=metadata.get("experience_requirement", ""),
        )

    def to_document(self) -> "Document":
        try:
            from langchain_core.documents import Document
        except ImportError:
            from .lightweight_document import Document

        return Document(page_content=self.text, metadata=self.to_document_metadata())

@dataclass
class SkillEvidence:
    skill: str
    evidence_ids: list[str]
    evidence_count: int
    provider_count: int
    source_type_count: int
    confidence: float
    status: str
    snippets: list[str]
    required_signal_count: int = 0
    company_count: int = 0
    consistency_score: float = 0.0
    verifier_verdict: str = ""
    verifier_reason: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass
class JobDefinition:
    role_name: str
    core_responsibilities: list[dict[str, Any]]
    required_skills: list[SkillEvidence]
    bonus_skills: list[SkillEvidence]
    typical_scenarios: list[dict[str, Any]]
    evidence_summary: dict[str, Any]
    generated_at: str
    generation_mode: str = "offline_evidence_template"
    validation_policy: str = "每个技能必须至少关联一条JD证据；其余内容标注证据ID。"

    def to_dict(self) -> dict[str, Any]:
        data = asdict(self)
        data["required_skills"] = [item.to_dict() for item in self.required_skills]
        data["bonus_skills"] = [item.to_dict() for item in self.bonus_skills]
        return data
