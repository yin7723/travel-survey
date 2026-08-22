from __future__ import annotations

import json
import re
from datetime import datetime
from typing import Any

from app.core.config import Settings
from app.core.errors import ApiError

COUNTRY_CODE_RE = re.compile(r"^[A-Z]{3}$")
RESERVED_USER_INFO_KEYS = frozenset({"request_id", "trace_id", "received_at", "server"})


def normalize_country_codes(codes: list[str]) -> list[str]:
    return [code.strip().upper() for code in codes]


def _country_selection_message(settings: Settings) -> str:
    return (
        f"Select between 1 and {settings.max_selections} unique supported countries"
    )


def validate_country_codes(codes: list[str], settings: Settings) -> list[str]:
    normalized = normalize_country_codes(codes)
    if not normalized:
        raise ApiError(
            422,
            "invalid_country_selection",
            _country_selection_message(settings),
            {"max_selections": settings.max_selections},
        )
    if len(normalized) > settings.max_selections:
        raise ApiError(
            422,
            "invalid_country_selection",
            _country_selection_message(settings),
            {"max_selections": settings.max_selections},
        )
    if len(set(normalized)) != len(normalized):
        raise ApiError(
            422,
            "invalid_country_selection",
            "Country codes must be unique",
        )

    unsupported: list[str] = []
    malformed: list[str] = []
    for code in normalized:
        if not COUNTRY_CODE_RE.fullmatch(code):
            malformed.append(code)
        elif code not in settings.enabled_countries:
            unsupported.append(code)
    if malformed or unsupported:
        raise ApiError(
            422,
            "invalid_country_selection",
            _country_selection_message(settings),
            {
                "max_selections": settings.max_selections,
                "malformed": malformed,
                "unsupported": unsupported,
            },
        )
    return normalized


def _serialized_length(value: Any) -> int:
    if isinstance(value, str):
        return len(value)
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":")))


def sanitize_user_info(
    user_info: dict[str, Any],
    settings: Settings,
    *,
    request_id: str,
    received_at: datetime,
    client_language: str | None = None,
    trace_id: str | None = None,
) -> dict[str, Any]:
    reserved = RESERVED_USER_INFO_KEYS.intersection(user_info)
    if reserved:
        raise ApiError(
            422,
            "invalid_user_info",
            "Reserved user_info keys cannot be set by the client",
            {"reserved_keys": sorted(reserved)},
        )

    query_params = user_info.get("query_params", {})
    if query_params is None:
        query_params = {}
    if not isinstance(query_params, dict):
        raise ApiError(422, "invalid_user_info", "user_info.query_params must be an object")
    if len(query_params) > settings.max_query_param_keys:
        raise ApiError(
            422,
            "invalid_user_info",
            "Too many query parameters",
            {"max_keys": settings.max_query_param_keys},
        )

    cleaned_params: dict[str, Any] = {}
    for key, value in query_params.items():
        if not isinstance(key, str) or len(key) > settings.max_query_param_key_length:
            raise ApiError(
                422,
                "invalid_user_info",
                "Query parameter keys must be strings of at most 64 characters",
            )
        if _serialized_length(value) > settings.max_query_param_value_length:
            raise ApiError(
                422,
                "invalid_user_info",
                "Query parameter values must be at most 512 characters after serialization",
                {"key": key},
            )
        cleaned_params[key] = value

    sanitized = {
        key: value
        for key, value in user_info.items()
        if key != "query_params"
    }
    sanitized["query_params"] = cleaned_params
    server: dict[str, Any] = {
        "request_id": request_id,
        "received_at": received_at.isoformat(),
    }
    if client_language:
        server["client_language"] = client_language
    if trace_id:
        server["trace_id"] = trace_id
    sanitized["server"] = server
    return sanitized
