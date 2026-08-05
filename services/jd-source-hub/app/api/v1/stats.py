from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.database import get_session
from app.services.acquisition_stats import AcquisitionStatsService

router = APIRouter(tags=["acquisition statistics"])


@router.get("/stats/acquisition")
async def acquisition_stats(session: AsyncSession = Depends(get_session)):
    settings = get_settings()
    return await AcquisitionStatsService(
        current_recent_days=settings.current_recent_days
    ).snapshot(session)
