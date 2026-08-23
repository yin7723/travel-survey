from uuid import UUID

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import publisher_dep, request_id_dep, settings_dep, write_session_dep
from app.core.config import Settings
from app.schemas.errors import ErrorBody
from app.schemas.votes import VoteAcceptedResponse, VoteRequest, VoteStatusResponse
from app.services.publisher import VotePublisher
from app.services.votes import accept_vote, get_vote_status

router = APIRouter(prefix="/api/v1", tags=["votes"])


@router.post(
    "/votes",
    response_model=VoteAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    summary="Submit a vote",
    description=(
        "Validates country codes and user_info, publishes a persistent message, "
        "and returns 202 after a RabbitMQ publisher confirm. "
        "The numeric submission_id exists only after a worker inserts the row."
    ),
    responses={
        422: {"model": ErrorBody, "description": "Invalid country selection or user_info."},
        503: {"model": ErrorBody, "description": "Vote queue is unavailable."},
    },
)
async def create_vote(
    payload: VoteRequest,
    request: Request,
    settings: Settings = Depends(settings_dep),
    publisher: VotePublisher = Depends(publisher_dep),
    request_id: str = Depends(request_id_dep),
) -> VoteAcceptedResponse:
    return await accept_vote(
        payload.model_dump(),
        settings,
        publisher,
        request_id=request_id,
        client_language=request.headers.get("accept-language"),
        trace_id=request.headers.get("x-trace-id"),
    )


@router.get(
    "/votes/status/{receipt_id}",
    response_model=VoteStatusResponse,
    summary="Look up vote status",
    description=(
        "Reads the writer for an authoritative answer. "
        "Returns committed plus submission_id when the row exists, otherwise unknown."
    ),
)
async def vote_status(
    receipt_id: UUID,
    session: AsyncSession = Depends(write_session_dep),
) -> VoteStatusResponse:
    return await get_vote_status(session, receipt_id)
