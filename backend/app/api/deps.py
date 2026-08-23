from fastapi import Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.db.session import get_read_session, get_write_session
from app.services.publisher import VotePublisher


def settings_dep(request: Request) -> Settings:
    return request.app.state.settings


async def write_session_dep() -> AsyncSession:
    async for session in get_write_session():
        yield session


async def read_session_dep() -> AsyncSession:
    async for session in get_read_session():
        yield session


def publisher_dep(request: Request) -> VotePublisher:
    publisher = getattr(request.app.state, "publisher", None)
    if publisher is None:
        raise RuntimeError("Vote publisher is not initialized")
    return publisher


def request_id_dep(request: Request) -> str:
    return getattr(request.state, "request_id", "unknown")
