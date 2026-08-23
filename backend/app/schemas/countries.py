from pydantic import BaseModel, ConfigDict, Field


class CountryItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str = Field(description="ISO 3166-1 alpha-3 country code.", examples=["JPN"])
    display_order: int = Field(description="Stable display order for the survey UI.")


class CountriesResponse(BaseModel):
    countries: list[CountryItem]
    max_selections: int = Field(description="Maximum number of countries a participant may pick.")
