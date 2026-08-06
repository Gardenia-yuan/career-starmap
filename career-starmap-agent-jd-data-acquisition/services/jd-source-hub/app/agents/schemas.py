from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator


class AgentTask(BaseModel):
    task_id: str
    agent_name: str
    action: str
    parameters: dict[str, Any] = Field(default_factory=dict)
    created_at: datetime

    @field_validator("created_at")
    @classmethod
    def aware(cls, value: datetime) -> datetime:
        if value.tzinfo is None:
            raise ValueError("created_at must be timezone-aware")
        return value


class AgentResult(BaseModel):
    task_id: str
    agent_name: str
    status: Literal["queued", "running", "success", "partial_success", "failed", "not_implemented"]
    result: dict[str, Any] = Field(default_factory=dict)
    errors: list[dict[str, Any]] = Field(default_factory=list)
    started_at: datetime | None = None
    finished_at: datetime | None = None
