from __future__ import annotations

from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.responses import Response

from app.api.routes import countries, health, results, votes
from app.core.config import Settings, get_settings
from app.core.errors import (
    ApiError,
    api_error_handler,
    error_body,
    http_error_handler,
    validation_error_handler,
)
from app.core.logging import configure_logging
from app.db.session import dispose_engines, init_engines
from app.services.publisher import RabbitVotePublisher

OPENAPI_TAGS = [
    {
        "name": "countries",
        "description": "Enabled survey countries and the maximum number of selections.",
    },
    {
        "name": "votes",
        "description": "Accept a vote into the queue and look up commit status by receipt.",
    },
    {
        "name": "results",
        "description": "Aggregated counts calculated directly from the votes table.",
    },
    {
        "name": "health",
        "description": "Liveness and readiness probes for the API process.",
    },
]


class RequestIdMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        request_id = request.headers.get("x-request-id") or str(uuid4())
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-ID"] = request_id
        return response


class BodySizeLimitMiddleware(BaseHTTPMiddleware):
    def __init__(self, app: FastAPI, max_bytes: int) -> None:
        super().__init__(app)
        self.max_bytes = max_bytes

    async def dispatch(self, request: Request, call_next) -> Response:
        content_length = request.headers.get("content-length")
        if content_length and int(content_length) > self.max_bytes:
            return Response(
                content=_json_error("request_too_large", "Request body exceeds 16 KiB"),
                status_code=413,
                media_type="application/json",
            )
        return await call_next(request)


def _json_error(code: str, message: str) -> str:
    import json

    return json.dumps(error_body(code, message))


def create_app(settings: Settings | None = None, *, connect_runtime: bool = True) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level, settings.service_name)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.settings = settings
        if connect_runtime:
            init_engines(settings, api_process=True)
            publisher = RabbitVotePublisher(settings)
            try:
                await publisher.connect()
            except Exception:
                # Readiness will fail until RabbitMQ is reachable.
                pass
            app.state.publisher = publisher
        yield
        publisher = getattr(app.state, "publisher", None)
        if connect_runtime and publisher is not None:
            await publisher.close()
            await dispose_engines()

    app = FastAPI(
        title="Travel Survey API",
        summary="Vote on travel-country preferences and read aggregated results.",
        description=(
            "Participants pick 1–5 enabled countries. "
            "`POST /api/v1/votes` validates the body and publishes a durable RabbitMQ message, "
            "then returns `202` with a `receipt_id`. "
            "A worker inserts the append-only `votes` row. "
            "`GET /api/v1/results` counts committed rows directly."
        ),
        version="1.0.0",
        openapi_tags=OPENAPI_TAGS,
        docs_url="/docs",
        redoc_url="/redoc",
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.add_middleware(RequestIdMiddleware)
    app.add_middleware(BodySizeLimitMiddleware, max_bytes=settings.max_request_bytes)
    if settings.cors_origin_list:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=settings.cors_origin_list,
            allow_methods=["GET", "POST"],
            allow_headers=["*"],
        )

    app.add_exception_handler(ApiError, api_error_handler)
    app.add_exception_handler(StarletteHTTPException, http_error_handler)
    app.add_exception_handler(RequestValidationError, validation_error_handler)

    app.include_router(health.router)
    app.include_router(countries.router)
    app.include_router(votes.router)
    app.include_router(results.router)
    return app


app = create_app()
