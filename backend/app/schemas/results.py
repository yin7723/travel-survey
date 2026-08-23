from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class CountryVotes(BaseModel):
    country_code: str = Field(description="ISO 3166-1 alpha-3 country code.")
    votes: int = Field(description="How many times this country was selected.")


class ResultTotals(BaseModel):
    participants: int = Field(description="COUNT(*) of vote rows.")
    country_selections: int = Field(
        description="SUM(cardinality(country_codes)) across all vote rows."
    )


class SelectionSizeCount(BaseModel):
    countries_selected: int = Field(description="How many countries that participant picked.")
    participants: int = Field(description="How many participants picked that many countries.")


class HourlyBucket(BaseModel):
    bucket_start: datetime = Field(description="UTC hour start for this bucket.")
    participants: int
    country_selections: int
    selection_distribution: list[SelectionSizeCount] = Field(
        description="Always one entry per configured selection size, including zeros."
    )
    countries: list[CountryVotes]


class ResultsResponse(BaseModel):
    generated_at: datetime
    consistency: Literal["eventual"] = Field(
        default="eventual",
        description="Counts reflect committed rows. Queued votes and replica lag may delay updates.",
    )
    totals: ResultTotals
    selection_distribution: list[SelectionSizeCount]
    country_totals: list[CountryVotes] = Field(
        description="All countries ordered by vote count descending, then country code. The UI takes the first three as the top countries."
    )
    last_24_hours: list[HourlyBucket] = Field(
        description="Hour-aligned buckets for the rolling lookback. hours=24 returns 25 buckets."
    )
