from collections.abc import AsyncIterator

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.core.config import Settings

write_engine: AsyncEngine | None = None
read_engine: AsyncEngine | None = None
WriteSession: async_sessionmaker[AsyncSession] | None = None
ReadSession: async_sessionmaker[AsyncSession] | None = None


def _create_engine(url: str, pool_size: int, timeout: int) -> AsyncEngine:
    return create_async_engine(
        url,
        pool_size=pool_size,
        max_overflow=0,
        pool_timeout=timeout,
        pool_pre_ping=True,
    )


def init_engines(settings: Settings, *, api_process: bool = True) -> None:
    global write_engine, read_engine, WriteSession, ReadSession

    write_pool = settings.db_api_write_pool_size if api_process else settings.db_write_pool_size
    write_engine = _create_engine(
        settings.database_write_url,
        write_pool,
        settings.db_pool_timeout_seconds,
    )
    WriteSession = async_sessionmaker(write_engine, expire_on_commit=False)

    if api_process:
        read_engine = _create_engine(
            settings.read_database_url,
            settings.db_read_pool_size,
            settings.db_pool_timeout_seconds,
        )
        ReadSession = async_sessionmaker(read_engine, expire_on_commit=False)
    else:
        read_engine = write_engine
        ReadSession = WriteSession


async def dispose_engines() -> None:
    global write_engine, read_engine, WriteSession, ReadSession
    if read_engine is not None and read_engine is not write_engine:
        await read_engine.dispose()
    if write_engine is not None:
        await write_engine.dispose()
    write_engine = None
    read_engine = None
    WriteSession = None
    ReadSession = None


async def ping_engine(engine: AsyncEngine) -> None:
    async with engine.connect() as connection:
        await connection.execute(text("SELECT 1"))


async def get_write_session() -> AsyncIterator[AsyncSession]:
    if WriteSession is None:
        raise RuntimeError("Write session factory is not initialized")
    async with WriteSession() as session:
        yield session


async def get_read_session() -> AsyncIterator[AsyncSession]:
    if ReadSession is None:
        raise RuntimeError("Read session factory is not initialized")
    async with ReadSession() as session:
        yield session
