"""Pure-Python facade shared by the HTTP API, CLI demo and tests."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from pathlib import Path
from typing import Any

from src.integration.knowledge_graph_adapter import (
    ability_changes_to_graph_payload,
    merge_graph_payloads,
    normalized_jd_to_graph_payload,
)
from src.integration.rag_adapter import rag_definition_to_graph_payload
from src.integration.trust import assess_evidence_group
from src.matching.service import MatchingService, MatchResult
from src.platform.catalog import build_platform_overview
from src.recommendation.learning_path import LearningPath, LearningPathService
from src.resume.extractors import MinerUDocumentExtractor, environment_flag
from src.resume.parser import ResumeParser


class PlatformServiceUnavailable(RuntimeError):
    """Raised when an optional platform capability is not initialized."""


class PlatformService:
    def __init__(
        self,
        *,
        dictionary_version: str = "production",
        learning_path_factory: Callable[
            [], LearningPathService | None
        ] = LearningPathService,
    ) -> None:
        document_extractor = MinerUDocumentExtractor.from_environment()
        document_extractor_required = environment_flag("CAREER_MINERU_REQUIRED")
        if document_extractor_required and document_extractor is None:
            raise ValueError(
                "CAREER_MINERU_REQUIRED=true requires CAREER_MINERU_API_URL"
            )
        self.resume_parser = ResumeParser(
            dictionary_version=dictionary_version,
            document_extractor=document_extractor,
            document_extractor_required=document_extractor_required,
        )
        self.matcher = MatchingService()
        try:
            self.learning_paths = learning_path_factory()
        except PlatformServiceUnavailable:
            self.learning_paths = None
        self.dictionary_version = dictionary_version

    def parse_resume_text(self, text: str) -> dict[str, Any]:
        return self.resume_parser.parse_text(text).to_dict()

    def parse_resume_file(self, payload: bytes, filename: str) -> dict[str, Any]:
        return self.resume_parser.parse_bytes(payload, filename=filename).to_dict()

    def diagnose(
        self,
        *,
        resume_profile: Mapping[str, Any],
        target_role: Mapping[str, Any],
    ) -> dict[str, Any]:
        result = self.matcher.match(resume_profile, target_role)
        known = []
        for item in resume_profile.get("skills") or []:
            if isinstance(item, str):
                name = item.strip()
            elif isinstance(item, Mapping):
                name = str(item.get("name") or item.get("skill") or "").strip()
            else:
                name = ""
            if name:
                known.append(name)
        path = self.build_learning_path(result, known_skills=known)
        return {"match": result.to_dict(), "learning_path": path.to_dict()}

    def build_learning_path(
        self,
        match_result: MatchResult | Mapping[str, Any],
        *,
        known_skills: Iterable[str],
    ) -> LearningPath:
        """Build through the process-wide service initialized by this facade."""
        if self.learning_paths is None:
            raise PlatformServiceUnavailable("学习路径服务暂时不可用")
        return self.learning_paths.build(match_result, known_skills=known_skills)

    @staticmethod
    def assess_trust(records: list[Mapping[str, Any]]) -> dict[str, Any]:
        return assess_evidence_group(records).to_dict()

    @staticmethod
    def graph_preview(job_definition: Mapping[str, Any]) -> dict[str, Any]:
        return rag_definition_to_graph_payload(job_definition)

    @staticmethod
    def normalized_jd_graph_preview(
        records: list[Mapping[str, Any]],
    ) -> dict[str, Any]:
        return merge_graph_payloads(
            normalized_jd_to_graph_payload(record) for record in records
        )

    @staticmethod
    def ability_changes_graph_preview(
        changes: list[Mapping[str, Any]],
    ) -> dict[str, Any]:
        return ability_changes_to_graph_payload(changes)

    def overview(self) -> dict[str, Any]:
        root = Path(__file__).resolve().parents[2]
        return build_platform_overview(
            root,
            dictionary_version=self.dictionary_version,
        )

    def health(self) -> dict[str, Any]:
        root = Path(__file__).resolve().parents[2]
        services = {
            "acquisition": root / "services" / "jd-source-hub",
            "job_definition_rag": root / "services" / "rag-job-definition",
            "knowledge_graph": root / "services" / "knowledge-graph",
        }
        parser_name = self.resume_parser.document_parser_name
        return {
            "status": "ok",
            "schema_version": "1.0",
            "layers": 7,
            "services": {name: path.is_dir() for name, path in services.items()},
            "service_status_semantics": "code_present_not_runtime_ready",
            "external_readiness_checked": False,
            "resume_matching": True,
            "learning_path_ready": self.learning_paths is not None,
            "resume_document_parser": parser_name,
            "resume_document_parser_ready": True if parser_name == "builtin" else None,
            "dictionary_version": self.resume_parser.dictionary_version,
        }
