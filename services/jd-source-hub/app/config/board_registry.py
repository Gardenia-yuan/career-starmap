from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

BOARD_PATTERN = r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$"
SOURCE_PATTERN = r"^[a-z][a-z0-9_]{1,127}$"


class BoardDefinition(BaseModel):
    model_config = ConfigDict(frozen=True)

    source_name: str = Field(pattern=SOURCE_PATTERN)
    company: str = Field(min_length=1, max_length=255)
    ats: Literal["greenhouse", "lever", "ashby"]
    board: str = Field(pattern=BOARD_PATTERN)
    region: str = Field(default="global", min_length=1, max_length=64)
    enabled: bool = False
    crawl_interval_seconds: int = Field(default=86400, ge=3600, le=2_592_000)
    rate_limit_per_minute: int = Field(default=30, ge=1, le=600)
    max_concurrency: int = Field(default=2, ge=1, le=20)
    max_targets_per_run: int = Field(default=5000, ge=1, le=5000)

    @field_validator("board")
    @classmethod
    def reject_ambiguous_dots(cls, value: str) -> str:
        if ".." in value or value.endswith("."):
            raise ValueError("board identifier contains an unsafe dot sequence")
        return value

    def api_url(self) -> str:
        if self.ats == "greenhouse":
            return f"https://boards-api.greenhouse.io/v1/boards/{self.board}/jobs"
        if self.ats == "lever":
            return f"https://api.lever.co/v0/postings/{self.board}"
        return f"https://api.ashbyhq.com/posting-api/job-board/{self.board}"

    def to_source_dict(self) -> dict[str, Any]:
        url = self.api_url()
        config: dict[str, Any] = {
            "api_url": url,
            "company": self.company,
            "region": self.region,
            "job_families": ["ai_agent", "rag", "java", "python"],
            "max_targets_per_run": self.max_targets_per_run,
        }
        if self.ats == "lever":
            config["team"] = self.company
            config["page_size"] = 100
        return {
            "source_name": self.source_name,
            "display_name": f"{self.company} public {self.ats.title()} postings",
            "source_type": "api",
            "data_kind": "jd",
            "base_url": url,
            "adapter_name": self.ats,
            "adapter_version": "2.0",
            "enabled": self.enabled,
            "robots_policy": "respect",
            "rate_limit_per_minute": self.rate_limit_per_minute,
            "max_concurrency": self.max_concurrency,
            "crawl_interval_seconds": self.crawl_interval_seconds,
            "config": config,
        }


class BoardRegistry(BaseModel):
    model_config = ConfigDict(frozen=True)

    schema_version: Literal["1.0"]
    boards: tuple[BoardDefinition, ...]

    @model_validator(mode="after")
    def unique_source_names(self) -> "BoardRegistry":
        names = [board.source_name for board in self.boards]
        if len(names) != len(set(names)):
            raise ValueError("board registry contains duplicate source_name values")
        return self

    @classmethod
    def load(cls, path: Path) -> "BoardRegistry":
        return cls.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))
