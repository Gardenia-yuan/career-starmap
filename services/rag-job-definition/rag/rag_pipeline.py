"""兼容入口：实现已拆分到 evidence_store、skill_extraction、definition_generator 与 io。"""

from .definition_generator import (
    JobDefinitionGenerator,
    LLMJobDefinitionGenerator,
    validate_agent_claims as _validate_agent_claims,
)
from .evidence_store import EvidenceStore
from .io import build_evidence_store_from_csv, export_definition
from .skill_extraction import _extract_skills_cached

__all__ = [
    "EvidenceStore",
    "JobDefinitionGenerator",
    "LLMJobDefinitionGenerator",
    "build_evidence_store_from_csv",
    "export_definition",
    "_extract_skills_cached",
    "_validate_agent_claims",
]

class RAGPipeline:
    """兼容旧接口的 RAG 管道类，已拆分到各模块。"""

    def __init__(
        self, 
        documents=None,
    ):
        self.store = EvidenceStore(docs=documents)
        self.generator = LLMJobDefinitionGenerator(self.store)

    def generate_definition(
        self, 
        requirement: str, 
        role_name: str | None = None
    ) -> dict:
        job_definition = self.generator.generate_with_llm(
            requirement=requirement, 
            role_name=role_name
        )
        print(f"已基于 {job_definition.evidence_summary['retrieved_jd_count']} 条检索 JD 生成岗位定义。")
        return job_definition.to_dict()