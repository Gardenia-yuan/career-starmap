from dataclasses import dataclass, asdict
from typing import Any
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

    @property
    def text(self) -> str:
        return f"岗位：{self.title}\n职位描述：{self.description}"

    def extract_description(full_text: str) -> str:
        # 按换行分割两段
        lines = full_text.split("\n")
        desc_part = ""
        for line in lines:
            if line.startswith("职位描述："):
                desc_part = line.removeprefix("职位描述：")
                break
        return desc_part

    def to_dict(self) -> dict[str, Any]:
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
            }

    @classmethod
    def from_document(
        cls, 
        metadata: dict[str, Any],
        page_content: str = "",
    ) -> JobRecord:
        return cls(
            evidence_id=metadata.get("chunk_id", ""),
            title=metadata.get("title", ""),
            description=self.extract_description(page_content),
            company=metadata.get("company", ""),
            city=metadata.get("city", ""),
            published_at=metadata.get("published_at", ""),
            year=metadata.get("year", ""),
            provider=metadata.get("provider", ""),
            source_file=metadata.get("filename", ""),
            source_row=metadata.get("source_row", 0),
            source_type=metadata.get("source_type", "JD")
        )

    def to_document(self) -> "Document":
        return Document(page_content=self.text, metadata=self.to_dict())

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