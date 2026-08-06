"""API route for generating a path from a completed skill-gap analysis."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.models import GapAnalysisResponse, LearningPathResponse
from app.services.learning_planner import LearningPlanner

router = APIRouter(prefix="/api/v1/plan", tags=["learning"])


def get_learning_planner(request: Request) -> LearningPlanner:
    """Read the singleton planner created in the application lifespan."""
    planner = getattr(request.app.state, "learning_planner", None)
    if planner is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Learning planner is not ready. Check service startup logs.",
        )
    return planner


@router.post("/learning-path", response_model=LearningPathResponse)
async def generate_learning_path(
    gap_analysis: GapAnalysisResponse,
    planner: LearningPlanner = Depends(get_learning_planner),
) -> LearningPathResponse:
    """Generate a prerequisite-aware learning path from an existing gap analysis."""
    result = await asyncio.to_thread(planner.plan_from_gap_analysis, gap_analysis)
    return LearningPathResponse(
        gap_analysis=gap_analysis,
        learner_profile=result.learner_profile,
        learning_path=result.learning_path,
    )
