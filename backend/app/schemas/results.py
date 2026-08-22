from datetime import datetime
from typing import Literal

from pydantic import BaseModel


class CountryVotes(BaseModel):
    country_code: str
    votes: int


class ResultTotals(BaseModel):
    participants: int
    country_selections: int


class SelectionSizeCount(BaseModel):
    countries_selected: int
    participants: int


class HourlyBucket(BaseModel):
    bucket_start: datetime
    participants: int
    country_selections: int
    selection_distribution: list[SelectionSizeCount]
    countries: list[CountryVotes]


class ResultsResponse(BaseModel):
    generated_at: datetime
    consistency: Literal["eventual"] = "eventual"
    totals: ResultTotals
    selection_distribution: list[SelectionSizeCount]
    top_countries: list[CountryVotes]
    country_totals: list[CountryVotes]
    last_24_hours: list[HourlyBucket]
