from datetime import UTC, datetime

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.agents.data_acquisition import DataAcquisitionAgent
from app.agents.schemas import AgentResult, AgentTask
from app.agents.stubs import (
    CleaningTrustAgentStub,
    JobEvolutionAgentStub,
    JobSkillExtractionAgentStub,
)
from app.agents.system_supervisor import SystemSupervisorAgent
from app.api.v1.common import page
from app.core.database import get_session
from app.models import AgentRun

router = APIRouter(tags=["agents"])


def supervisor() -> SystemSupervisorAgent:
    return SystemSupervisorAgent(
        [
            DataAcquisitionAgent(),
            CleaningTrustAgentStub(),
            JobSkillExtractionAgentStub(),
            JobEvolutionAgentStub(),
        ]
    )


@router.get("/agents/status")
async def status():
    return {
        "agents": [
            {"name": "DataAcquisitionAgent", "status": "implemented"},
            {"name": "CleaningTrustAgent", "status": "not_implemented"},
            {"name": "JobSkillExtractionAgent", "status": "not_implemented"},
            {"name": "JobEvolutionAgent", "status": "not_implemented"},
        ]
    }


@router.post("/agents/execute", response_model=AgentResult)
async def execute(task: AgentTask, session: AsyncSession = Depends(get_session)):
    run = AgentRun(
        task_id=task.task_id,
        agent_name=task.agent_name,
        action=task.action,
        status="running",
        parameters=task.parameters,
        started_at=datetime.now(UTC),
    )
    session.add(run)
    result = await supervisor().execute(task)
    run.status, run.result, run.finished_at = result.status, result.result, result.finished_at
    run.error_summary = "; ".join(str(error.get("message")) for error in result.errors) or None
    await session.commit()
    return result


@router.get("/agent-runs")
async def runs(offset: int = 0, limit: int = 50, session: AsyncSession = Depends(get_session)):
    return await page(session, AgentRun, offset, min(limit, 200))


@router.get("/agent-runs/{run_id}")
async def run_detail(run_id: str, session: AsyncSession = Depends(get_session)):
    row = await session.get(AgentRun, run_id)
    if not row:
        raise HTTPException(404, "agent run not found")
    return row
