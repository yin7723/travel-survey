from functools import lru_cache

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


DEFAULT_COUNTRIES = (
    "JPN",
    "KOR",
    "SGP",
    "TWN",
    "THA",
    "VNM",
    "MYS",
    "IDN",
    "PHL",
    "AUS",
    "NZL",
    "USA",
    "CAN",
    "GBR",
    "FRA",
    "ITA",
    "DEU",
    "ESP",
    "CHE",
)


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "travel-survey"
    log_level: str = "INFO"
    service_name: str = "api"

    database_write_url: str = Field(
        default="postgresql+asyncpg://survey:survey@localhost:5432/travel_survey"
    )
    database_read_url: str | None = None
    database_migrate_url: str = Field(
        default="postgresql+psycopg://survey:survey@localhost:5432/travel_survey"
    )

    db_write_pool_size: int = 15
    db_api_write_pool_size: int = 5
    db_read_pool_size: int = 10
    db_pool_timeout_seconds: int = 10
    db_recovery_poll_seconds: float = Field(default=2.0, gt=0)
    result_statement_timeout_ms: int = 15000
    max_result_hours: int = 24

    rabbitmq_url: str = "amqp://survey:survey@localhost:5672/"
    rabbitmq_exchange: str = "votes"
    rabbitmq_queue: str = "votes.write"
    rabbitmq_routing_key: str = "votes.write"
    rabbitmq_dlx: str = "votes.dlx"
    rabbitmq_dlq: str = "votes.write.dlq"
    rabbitmq_retry_limit: int = 5
    rabbitmq_prefetch: int = 20
    rabbitmq_publish_timeout_seconds: float = 5.0

    supported_countries: str = ",".join(DEFAULT_COUNTRIES)
    max_selections: int = 5
    max_request_bytes: int = 16 * 1024
    max_query_param_keys: int = 32
    max_query_param_key_length: int = 64
    max_query_param_value_length: int = 512

    cors_origins: str = ""

    @field_validator("supported_countries")
    @classmethod
    def normalize_countries(cls, value: str) -> str:
        codes = [code.strip().upper() for code in value.split(",") if code.strip()]
        if not codes:
            raise ValueError("supported_countries must contain at least one code")
        return ",".join(codes)

    @property
    def country_codes(self) -> list[str]:
        return self.supported_countries.split(",")

    @property
    def enabled_countries(self) -> frozenset[str]:
        return frozenset(self.country_codes)

    @property
    def selection_sizes(self) -> tuple[int, ...]:
        return tuple(range(1, self.max_selections + 1))

    @property
    def read_database_url(self) -> str:
        return self.database_read_url or self.database_write_url

    @property
    def uses_read_replica(self) -> bool:
        return bool(self.database_read_url) and (
            self.database_read_url != self.database_write_url
        )

    @property
    def cors_origin_list(self) -> list[str]:
        return [origin.strip() for origin in self.cors_origins.split(",") if origin.strip()]

    @property
    def writer_pool_budget(self) -> int:
        read_on_writer = 0 if self.uses_read_replica else self.db_read_pool_size
        return self.db_write_pool_size + self.db_api_write_pool_size + read_on_writer


@lru_cache
def get_settings() -> Settings:
    return Settings()
