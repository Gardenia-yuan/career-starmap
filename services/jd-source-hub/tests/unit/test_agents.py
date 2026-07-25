from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.agents.data_acquisition import DataAcquisitionAgent
from app.agents.graph import build_agent_graph
from app.agents.schemas import AgentTask
from app.agents.stubs import CleaningTrustAgentStub
from app.agents.system_supervisor import SystemSupervisorAgent


def task(agent: str = "DataAcquisitionAgent", action: str = "collect_source") -> AgentTask:
    return AgentTask(task_id="t1", agent_name=agent, action=action, created_at=datetime.now(UTC))


@pytest.mark.asyncio
async def test_supervisor_routing_and_stub_contract():
    supervisor = SystemSupervisorAgent([DataAcquisitionAgent(), CleaningTrustAgentStub()])
    assert (await supervisor.execute(task())).status == "queued"
    result = await supervisor.execute(task("CleaningTrustAgent", "clean"))
    assert result.status == "not_implemented"
    assert result.errors[0]["code"] == "NOT_IMPLEMENTED"


@pytest.mark.asyncio
async def test_data_agent_actions_and_handler():
    async def handler(parameters):
        return {"source_id": parameters["source_id"]}

    agent = DataAcquisitionAgent({"collect_source": handler})
    value = task()
    value.parameters = {"source_id": "src"}
    assert (await agent.execute(value)).result == {"source_id": "src"}
    assert (await agent.execute(task(action="unknown"))).status == "failed"


@pytest.mark.asyncio
async def test_langgraph_state_transition():
    result = await build_agent_graph().ainvoke(
        {"agent_name": "DataAcquisitionAgent", "history": []}
    )
    assert result["history"] == ["supervisor", "DataAcquisitionAgent"]
    assert result["status"] == "ready"


def test_agent_task_requires_timezone():
    with pytest.raises(ValidationError):
        AgentTask(task_id="x", agent_name="x", action="x", created_at=datetime(2026, 1, 1))
