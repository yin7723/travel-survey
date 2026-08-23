from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field
from datetime import datetime
from uuid import UUID

import aio_pika
from aio_pika import DeliveryMode, Message
from aio_pika.abc import AbstractIncomingMessage
from sqlalchemy.exc import (
    DisconnectionError,
    InterfaceError,
    OperationalError,
    TimeoutError as SQLAlchemyTimeoutError,
)

from app.core.config import Settings
from app.core.errors import ApiError
from app.db import session as db_session
from app.services.publisher import declare_topology
from app.services.validation import validate_country_codes
from app.services.votes import insert_vote

logger = logging.getLogger(__name__)

DATABASE_UNAVAILABLE_ERRORS = (
    DisconnectionError,
    InterfaceError,
    OperationalError,
    SQLAlchemyTimeoutError,
    OSError,
)


@dataclass
class WorkerState:
    database_unavailable: asyncio.Event = field(default_factory=asyncio.Event)
    handlers_drained: asyncio.Event = field(default_factory=asyncio.Event)
    active_handlers: int = 0

    def __post_init__(self) -> None:
        self.handlers_drained.set()

    def handler_started(self) -> None:
        self.active_handlers += 1
        self.handlers_drained.clear()

    def handler_finished(self) -> None:
        self.active_handlers -= 1
        if self.active_handlers == 0:
            self.handlers_drained.set()


async def run_worker(settings: Settings) -> None:
    db_session.init_engines(settings, api_process=False)
    connection = await _connect_rabbit(settings)
    channel = await connection.channel(publisher_confirms=True)
    await channel.set_qos(prefetch_count=settings.rabbitmq_prefetch)
    await declare_topology(channel, settings)
    queue = await channel.get_queue(settings.rabbitmq_queue)
    exchange = await channel.get_exchange(settings.rabbitmq_exchange)
    dlx = await channel.get_exchange(settings.rabbitmq_dlx)

    state = WorkerState()
    consumer_tag: str | None = None
    try:
        while True:
            await _wait_for_database(settings)
            state.database_unavailable.clear()
            logger.info("Worker consuming queue %s", settings.rabbitmq_queue)
            consumer_tag = await queue.consume(
                lambda message: _handle_message(
                    message,
                    settings,
                    exchange,
                    dlx,
                    state,
                )
            )

            await state.database_unavailable.wait()
            logger.warning("PostgreSQL unavailable; pausing vote consumption")
            await queue.cancel(consumer_tag)
            consumer_tag = None
            await state.handlers_drained.wait()
    except asyncio.CancelledError:
        logger.info("Worker shutting down")
    finally:
        if consumer_tag is not None:
            await queue.cancel(consumer_tag)
        await channel.close()
        await connection.close()
        await db_session.dispose_engines()


async def _connect_rabbit(settings: Settings, retries: int = 30):
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            return await aio_pika.connect_robust(settings.rabbitmq_url)
        except Exception as exc:
            last_error = exc
            logger.warning("Worker RabbitMQ connect attempt %s/%s failed", attempt, retries)
            await asyncio.sleep(1)
    raise last_error or RuntimeError("Unable to connect to RabbitMQ")


async def _wait_for_database(settings: Settings) -> None:
    if db_session.write_engine is None:
        raise RuntimeError("Write engine is not initialized")

    failures = 0
    while True:
        try:
            await db_session.ping_engine(db_session.write_engine)
        except asyncio.CancelledError:
            raise
        except Exception:
            failures += 1
            logger.warning(
                "PostgreSQL health check failed; retrying in %.1f seconds",
                settings.db_recovery_poll_seconds,
            )
            await asyncio.sleep(settings.db_recovery_poll_seconds)
        else:
            if failures:
                logger.info("PostgreSQL recovered; resuming vote consumption")
            return


async def _handle_message(
    message: AbstractIncomingMessage,
    settings: Settings,
    exchange,
    dlx,
    state: WorkerState,
) -> None:
    state.handler_started()
    try:
        async with message.process(requeue=False, ignore_processed=True):
            if state.database_unavailable.is_set():
                await message.reject(requeue=True)
                return

            retry = int((message.headers or {}).get("x-retry", 0))
            try:
                payload = json.loads(message.body.decode("utf-8"))
                await _persist_vote(payload, settings)
            except PermanentVoteError:
                logger.exception("Permanent vote failure; sending to dead-letter queue")
                await _dead_letter(dlx, message)
            except DATABASE_UNAVAILABLE_ERRORS:
                logger.exception("PostgreSQL unavailable; returning vote to queue")
                state.database_unavailable.set()
                await message.reject(requeue=True)
            except Exception:
                if retry + 1 >= settings.rabbitmq_retry_limit:
                    logger.exception("Retry limit reached; sending to dead-letter queue")
                    await _dead_letter(dlx, message)
                else:
                    logger.exception("Transient vote failure; retry %s", retry + 1)
                    await _requeue(exchange, settings, message, retry + 1)
    finally:
        state.handler_finished()


async def _persist_vote(payload: dict, settings: Settings) -> None:
    if db_session.WriteSession is None:
        raise RuntimeError("Write session is not initialized")

    try:
        receipt_id = UUID(payload["receipt_id"])
        created_at = datetime.fromisoformat(payload["created_at"])
        country_codes = validate_country_codes(payload["country_codes"], settings)
        user_info = payload.get("user_info") or {}
        if not isinstance(user_info, dict):
            raise PermanentVoteError("user_info must be an object")
    except ApiError as exc:
        raise PermanentVoteError(exc.message) from exc
    except (KeyError, TypeError, ValueError) as exc:
        raise PermanentVoteError(str(exc)) from exc

    async with db_session.WriteSession() as session:
        async with session.begin():
            await insert_vote(
                session,
                receipt_id=receipt_id,
                country_codes=country_codes,
                created_at=created_at,
                user_info=user_info,
            )


async def _dead_letter(dlx, message: AbstractIncomingMessage) -> None:
    await dlx.publish(
        Message(
            message.body,
            delivery_mode=DeliveryMode.PERSISTENT,
            content_type=message.content_type,
            headers=message.headers,
        ),
        routing_key="",
    )


async def _requeue(exchange, settings: Settings, message: AbstractIncomingMessage, retry: int) -> None:
    headers = dict(message.headers or {})
    headers["x-retry"] = retry
    await exchange.publish(
        Message(
            message.body,
            delivery_mode=DeliveryMode.PERSISTENT,
            content_type=message.content_type,
            headers=headers,
        ),
        routing_key=settings.rabbitmq_routing_key,
    )


class PermanentVoteError(Exception):
    pass
