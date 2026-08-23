from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from app.db import session as db_session
from app.schemas.health import LiveResponse, ReadyResponse

router = APIRouter(tags=["health"])


@router.get(
    "/health/live",
    response_model=LiveResponse,
    summary="Liveness probe",
    description="Process is running. Does not check RabbitMQ or PostgreSQL.",
)
async def live() -> dict[str, str]:
    return {"status": "ok"}


@router.get(
    "/health/ready",
    response_model=ReadyResponse,
    responses={
        200: {"model": ReadyResponse, "description": "Dependencies are usable."},
        503: {"model": ReadyResponse, "description": "RabbitMQ or the read database is down."},
    },
    summary="Readiness probe",
    description="Fails when RabbitMQ publishing is unavailable or the configured read database does not respond.",
)
async def ready(request: Request) -> JSONResponse:
    publisher = getattr(request.app.state, "publisher", None)
    publisher_ok = publisher is not None and await publisher.ready()
    database_ok = False
    if db_session.read_engine is not None:
        try:
            await db_session.ping_engine(db_session.read_engine)
            database_ok = True
        except Exception:
            database_ok = False

    status_code = 200 if publisher_ok and database_ok else 503
    return JSONResponse(
        status_code=status_code,
        content={
            "status": "ok" if status_code == 200 else "unavailable",
            "rabbitmq": publisher_ok,
            "database": database_ok,
        },
    )
