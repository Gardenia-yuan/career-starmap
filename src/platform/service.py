"""Pure-Python facade shared by the HTTP API, CLI demo and tests."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Mapping

from src.integration.rag_adapter import rag_definition_to_graph_payload
from src.integration.trust import assess_evidence_group
from src.matching.service import MatchingService
from src.recommendation.learning_path import LearningPathService
from src.resume.parser import ResumeParser


class PlatformService:
    def __init__(self, *, dictionary_version: str = "production") -> None:
        self.resume_parser = ResumeParser(dictionary_version=dictionary_version)
        self.matcher = MatchingService()
        self.learning_paths = LearningPathService()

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
        known = [
            str(item.get("name") or item.get("skill") or "")
            for item in resume_profile.get("skills") or []
            if isinstance(item, Mapping)
        ]
        path = self.learning_paths.build(result, known_skills=known)
        return {"match": result.to_dict(), "learning_path": path.to_dict()}

    @staticmethod
    def assess_trust(records: list[Mapping[str, Any]]) -> dict[str, Any]:
        return assess_evidence_group(records).to_dict()

    @staticmethod
    def graph_preview(job_definition: Mapping[str, Any]) -> dict[str, Any]:
        return rag_definition_to_graph_payload(job_definition)

    @staticmethod
    def health() -> dict[str, Any]:
        root = Path(__file__).resolve().parents[2]
        services = {
            "acquisition": root / "services" / "jd-source-hub",
            "job_definition_rag": root / "services" / "rag-job-definition",
            "knowledge_graph": root / "services" / "knowledge-graph",
        }
        return {
            "status": "ok",
            "schema_version": "1.0",
            "layers": 7,
            "services": {name: path.is_dir() for name, path in services.items()},
            "resume_matching": True,
            "dictionary_version": "production",
        }
