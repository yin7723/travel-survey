from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class VoteRequest(BaseModel):
    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {
                    "country_codes": ["JPN", "KOR"],
                    "user_info": {"query_params": {"campaign": "summer"}},
                }
            ]
        },
    )

    country_codes: list[str] = Field(
        min_length=1,
        max_length=5,
        description="ISO 3166-1 alpha-3 codes. Must be unique and in the enabled country list.",
        examples=[["JPN", "KOR"]],
    )
    user_info: dict[str, Any] = Field(
        default_factory=dict,
        description="Optional client metadata. query_params is persisted; reserved server keys are rejected.",
    )


class VoteAcceptedResponse(BaseModel):
    receipt_id: UUID = Field(description="Idempotency key used by the worker insert.")
    status: Literal["pending"] = Field(
        default="pending",
        description="The vote is queued. It is not committed until a worker inserts the row.",
    )
    received_at: datetime = Field(description="UTC timestamp assigned by the API.")


class VoteStatusResponse(BaseModel):
    receipt_id: UUID
    status: Literal["pending", "committed", "failed", "unknown"] = Field(
        description="committed if the row exists; unknown if it is still queued or never received."
    )
    submission_id: int | None = Field(
        default=None,
        description="Database identity assigned on insert. Present only when status is committed.",
    )
