from fastapi import APIRouter, Depends

from app.core.config import Settings
from app.api.deps import settings_dep
from app.schemas.countries import CountriesResponse, CountryItem

router = APIRouter(prefix="/api/v1", tags=["countries"])


@router.get(
    "/countries",
    response_model=CountriesResponse,
    summary="List enabled countries",
    description="Returns ISO alpha-3 codes and the maximum number of selections allowed per vote.",
)
async def list_countries(
    settings: Settings = Depends(settings_dep),
) -> CountriesResponse:
    countries = [
        CountryItem(code=code, display_order=(index + 1) * 10)
        for index, code in enumerate(settings.country_codes)
    ]
    return CountriesResponse(countries=countries, max_selections=settings.max_selections)
