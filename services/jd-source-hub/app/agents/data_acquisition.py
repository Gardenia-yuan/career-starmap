from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from app.agents.base import BaseAgent
from app.agents.schemas import AgentResult, AgentTask

Handler = Callable[[dict[str, Any]], Awaitable[dict[str, Any]]]


class DataAcquisitionAgent(BaseAgent):
    agent_name = "DataAcquisitionAgent"
    supported_actions = {
        "collect_source",
        "collect_sources",
        "collect_all_enabled_sources",
        "retry_failed_task",
        "finalize_batch",
        "publish_pending_events",
    }

    def __init__(self, handlers: dict[str, Handler] | None = None) -> None:
        self.handlers = handlers or {}

    async def execute(self, task: AgentTask) -> AgentResult:
        started = datetime.now(UTC)
        if task.action not in self.supported_actions:
            return AgentResult(
                task_id=task.task_id,
                agent_name=self.agent_name,
                status="failed",
                errors=[{"code": "unsupported_action", "message": task.action}],
                started_at=started,
                finished_at=datetime.now(UTC),
            )
        handler = self.handlers.get(task.action)
        if handler is None:
            return AgentResult(
                task_id=task.task_id,
                agent_name=self.agent_name,
                status="queued",
                result={"action": task.action, "parameters": task.parameters},
                started_at=started,
                finished_at=datetime.now(UTC),
            )
        try:
            result = await handler(task.parameters)
            return AgentResult(
                task_id=task.task_id,
                agent_name=self.agent_name,
                status="success",
                result=result,
                started_at=started,
                finished_at=datetime.now(UTC),
            )
        except Exception as exc:
            return AgentResult(
                task_id=task.task_id,
                agent_name=self.agent_name,
                status="failed",
                errors=[{"code": getattr(exc, "code", "internal_error"), "message": str(exc)}],
                started_at=started,
                finished_at=datetime.now(UTC),
            )
