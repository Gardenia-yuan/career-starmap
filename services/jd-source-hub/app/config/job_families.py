import re
from pathlib import Path

import yaml
from pydantic import BaseModel, ConfigDict, Field


class JobFamilyDefinition(BaseModel):
    model_config = ConfigDict(frozen=True)

    id: str = Field(pattern=r"^[a-z][a-z0-9_]{1,31}$")
    terms: tuple[str, ...]
    requires_domain: bool = False


class JobFamilyCatalog(BaseModel):
    model_config = ConfigDict(frozen=True)

    schema_version: str
    domain_terms: tuple[str, ...]
    families: tuple[JobFamilyDefinition, ...]

    @classmethod
    def load(cls, path: Path) -> "JobFamilyCatalog":
        return cls.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))

    @staticmethod
    def _matches(term: str, text: str) -> bool:
        normalized = term.strip().casefold()
        if not normalized:
            return False
        if normalized.isascii() and normalized.replace("-", "").isalnum() and len(normalized) <= 3:
            return re.search(rf"(?<![a-z0-9]){re.escape(normalized)}(?![a-z0-9])", text) is not None
        return normalized in text

    def match(self, title: str | None, description: str | None) -> list[str]:
        text = " ".join((title or "", description or "")).casefold()
        has_domain = any(self._matches(term, text) for term in self.domain_terms)
        return [
            family.id
            for family in self.families
            if (not family.requires_domain or has_domain)
            and any(self._matches(term, text) for term in family.terms)
        ]
