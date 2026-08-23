from typing import Literal

from pydantic import BaseModel, Field


class LiveResponse(BaseModel):
    status: Literal["ok"] = "ok"


class ReadyResponse(BaseModel):
    status: Literal["ok", "unavailable"] = Field(
        description="ok when RabbitMQ publishing and the read database both respond."
    )
    rabbitmq: bool
    database: bool
