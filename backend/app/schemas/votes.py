from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class VoteRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    country_codes: list[str] = Field(min_length=1, max_length=5)
    user_info: dict[str, Any] = Field(default_factory=dict)


class VoteAcceptedResponse(BaseModel):
    receipt_id: UUID
    status: Literal["pending"] = "pending"
    received_at: datetime


class VoteStatusResponse(BaseModel):
    receipt_id: UUID
    status: Literal["pending", "committed", "failed", "unknown"]
    submission_id: int | None = None
