from datetime import UTC, datetime

from app.agents.base import BaseAgent
from app.agents.schemas import AgentResult, AgentTask


class StubAgent(BaseAgent):
    async def execute(self, task: AgentTask) -> AgentResult:
        now = datetime.now(UTC)
        return AgentResult(
            task_id=task.task_id,
            agent_name=self.agent_name,
            status="not_implemented",
            errors=[
                {
                    "code": "NOT_IMPLEMENTED",
                    "message": f"{self.agent_name} business logic is not implemented",
                }
            ],
            started_at=now,
            finished_at=now,
        )


class CleaningTrustAgentStub(StubAgent):
    agent_name = "CleaningTrustAgent"


class JobSkillExtractionAgentStub(StubAgent):
    agent_name = "JobSkillExtractionAgent"


class JobEvolutionAgentStub(StubAgent):
    agent_name = "JobEvolutionAgent"
