from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import read_session_dep, settings_dep
from app.core.config import Settings
from app.schemas.results import ResultsResponse
from app.services.results import fetch_results

router = APIRouter(prefix="/api/v1", tags=["results"])


@router.get(
    "/results",
    response_model=ResultsResponse,
    summary="Get aggregated results",
    description=(
        "Counts participants, country totals, selection-size distribution, "
        "and a rolling hourly window from committed vote rows. "
        "hours=24 returns 25 hour-aligned UTC buckets so the window reaches exactly 24 hours ago."
    ),
)
async def get_results(
    hours: int = Query(
        default=24,
        ge=1,
        le=24,
        description="Lookback in hours. The response includes lookback+1 hourly buckets.",
    ),
    settings: Settings = Depends(settings_dep),
    session: AsyncSession = Depends(read_session_dep),
) -> ResultsResponse:
    async with session.begin():
        return await fetch_results(session, settings, hours=hours)
