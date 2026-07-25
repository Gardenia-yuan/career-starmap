from abc import ABC, abstractmethod

from app.agents.schemas import AgentResult, AgentTask


class BaseAgent(ABC):
    agent_name: str

    @abstractmethod
    async def execute(self, task: AgentTask) -> AgentResult: ...
