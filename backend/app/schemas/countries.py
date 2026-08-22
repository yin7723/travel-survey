from pydantic import BaseModel, ConfigDict


class CountryItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    code: str
    display_order: int


class CountriesResponse(BaseModel):
    countries: list[CountryItem]
    max_selections: int
