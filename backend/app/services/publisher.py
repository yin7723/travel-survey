from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

import aio_pika
from aio_pika import DeliveryMode, ExchangeType, Message
from aio_pika.abc import AbstractChannel, AbstractExchange, AbstractRobustConnection

from app.core.config import Settings
from app.core.errors import ApiError

logger = logging.getLogger(__name__)


class VotePublisher(Protocol):
    async def publish(self, payload: dict[str, Any]) -> None: ...

    async def ready(self) -> bool: ...


class RabbitVotePublisher:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._connection: AbstractRobustConnection | None = None
        self._channel: AbstractChannel | None = None
        self._exchange: AbstractExchange | None = None

    async def connect(self, retries: int = 30, delay_seconds: float = 1.0) -> None:
        last_error: Exception | None = None
        for attempt in range(1, retries + 1):
            try:
                self._connection = await aio_pika.connect_robust(self._settings.rabbitmq_url)
                await self._setup_channel()
                self._connection.reconnect_callbacks.add(self._on_reconnect)
                return
            except Exception as exc:
                last_error = exc
                logger.warning("RabbitMQ connect attempt %s/%s failed", attempt, retries)
                await asyncio.sleep(delay_seconds)
        raise last_error or RuntimeError("Unable to connect to RabbitMQ")

    async def _setup_channel(self) -> None:
        if self._connection is None:
            raise RuntimeError("RabbitMQ connection is not initialized")
        self._channel = await self._connection.channel(publisher_confirms=True)
        await declare_topology(self._channel, self._settings)
        self._exchange = await self._channel.get_exchange(self._settings.rabbitmq_exchange)

    async def _on_reconnect(self, *_args) -> None:
        logger.info("RabbitMQ reconnected; recreating publisher channel")
        await self._setup_channel()

    async def close(self) -> None:
        if self._channel is not None and not self._channel.is_closed:
            await self._channel.close()
        if self._connection is not None and not self._connection.is_closed:
            await self._connection.close()

    async def ready(self) -> bool:
        return (
            self._connection is not None
            and not self._connection.is_closed
            and self._channel is not None
            and not self._channel.is_closed
        )

    async def publish(self, payload: dict[str, Any]) -> None:
        if self._exchange is None or self._channel is None:
            raise ApiError(503, "queue_unavailable", "Vote queue is not available")
        body = json.dumps(payload, default=_json_default).encode("utf-8")
        message = Message(
            body,
            delivery_mode=DeliveryMode.PERSISTENT,
            content_type="application/json",
            headers={"x-retry": 0},
        )
        try:
            await self._exchange.publish(
                message,
                routing_key=self._settings.rabbitmq_routing_key,
                timeout=self._settings.rabbitmq_publish_timeout_seconds,
            )
        except Exception:
            logger.exception("Failed to publish vote message")
            raise ApiError(503, "queue_unavailable", "Vote queue is not available")


def _json_default(value: Any) -> Any:
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError(f"Cannot serialize {type(value)!r}")


async def declare_topology(channel: AbstractChannel, settings: Settings) -> None:
    dlx = await channel.declare_exchange(
        settings.rabbitmq_dlx,
        ExchangeType.FANOUT,
        durable=True,
    )
    dlq = await channel.declare_queue(settings.rabbitmq_dlq, durable=True)
    await dlq.bind(dlx)

    exchange = await channel.declare_exchange(
        settings.rabbitmq_exchange,
        ExchangeType.DIRECT,
        durable=True,
    )
    queue = await channel.declare_queue(
        settings.rabbitmq_queue,
        durable=True,
        arguments={
            "x-queue-type": "quorum",
            "x-dead-letter-exchange": settings.rabbitmq_dlx,
        },
    )
    await queue.bind(exchange, routing_key=settings.rabbitmq_routing_key)
