from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.models import Vote
from app.schemas.votes import VoteAcceptedResponse, VoteStatusResponse
from app.services.publisher import VotePublisher
from app.services.validation import sanitize_user_info, validate_country_codes


async def accept_vote(
    payload: dict[str, Any],
    settings: Settings,
    publisher: VotePublisher,
    *,
    request_id: str,
    client_language: str | None = None,
    trace_id: str | None = None,
) -> VoteAcceptedResponse:
    received_at = datetime.now(timezone.utc)
    country_codes = validate_country_codes(payload["country_codes"], settings)
    user_info = sanitize_user_info(
        payload.get("user_info") or {},
        settings,
        request_id=request_id,
        received_at=received_at,
        client_language=client_language,
        trace_id=trace_id,
    )
    receipt_id = uuid4()
    message = {
        "receipt_id": str(receipt_id),
        "country_codes": country_codes,
        "created_at": received_at.isoformat(),
        "user_info": user_info,
    }
    await publisher.publish(message)
    return VoteAcceptedResponse(receipt_id=receipt_id, received_at=received_at)


async def insert_vote(
    session: AsyncSession,
    *,
    receipt_id: UUID,
    country_codes: list[str],
    created_at: datetime,
    user_info: dict[str, Any],
) -> int | None:
    statement = (
        insert(Vote)
        .values(
            receipt_id=receipt_id,
            country_codes=country_codes,
            created_at=created_at,
            user_info=user_info,
        )
        .on_conflict_do_nothing(index_elements=["receipt_id"])
        .returning(Vote.submission_id)
    )
    result = await session.execute(statement)
    return result.scalar_one_or_none()


async def get_vote_status(session: AsyncSession, receipt_id: UUID) -> VoteStatusResponse:
    result = await session.execute(
        select(Vote.submission_id).where(Vote.receipt_id == receipt_id)
    )
    submission_id = result.scalar_one_or_none()
    if submission_id is None:
        return VoteStatusResponse(receipt_id=receipt_id, status="unknown")
    return VoteStatusResponse(
        receipt_id=receipt_id,
        status="committed",
        submission_id=int(submission_id),
    )
