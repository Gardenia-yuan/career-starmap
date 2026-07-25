from app.agents.base import BaseAgent
from app.agents.schemas import AgentResult, AgentTask


class SystemSupervisorAgent(BaseAgent):
    agent_name = "SystemSupervisorAgent"

    def __init__(self, agents: list[BaseAgent]) -> None:
        self.agents = {agent.agent_name: agent for agent in agents}

    async def execute(self, task: AgentTask) -> AgentResult:
        agent = self.agents.get(task.agent_name)
        if agent is None:
            return AgentResult(
                task_id=task.task_id,
                agent_name=self.agent_name,
                status="failed",
                errors=[{"code": "unknown_agent", "message": task.agent_name}],
            )
        return await agent.execute(task)
