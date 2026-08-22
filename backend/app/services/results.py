from __future__ import annotations

from datetime import datetime, timedelta, timezone

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.schemas.results import (
    CountryVotes,
    HourlyBucket,
    ResultTotals,
    ResultsResponse,
    SelectionSizeCount,
)

TOTALS_SQL = text(
    """
    SELECT count(*) AS participants,
           coalesce(sum(cardinality(country_codes)), 0) AS country_selections
    FROM votes
    """
)

SELECTION_DISTRIBUTION_SQL = text(
    """
    SELECT cardinality(country_codes) AS countries_selected,
           count(*) AS participants
    FROM votes
    GROUP BY cardinality(country_codes)
    ORDER BY countries_selected
    """
)

COUNTRY_TOTALS_SQL = text(
    """
    SELECT country_code, count(*) AS votes
    FROM votes
    CROSS JOIN LATERAL unnest(country_codes) AS selected(country_code)
    GROUP BY country_code
    ORDER BY votes DESC, country_code ASC
    """
)

HOURLY_TOTALS_SQL = text(
    """
    WITH bounds AS (
        SELECT
            date_trunc('hour', CAST(:now AS timestamptz)) AS current_hour,
            CAST(:now AS timestamptz)
                - make_interval(hours => :lookback_hours) AS window_start
    ),
    buckets AS (
        SELECT generate_series(
            current_hour - make_interval(hours => :lookback_hours),
            current_hour,
            interval '1 hour'
        ) AS bucket_start
        FROM bounds
    ),
    hourly AS (
        SELECT date_trunc('hour', created_at) AS bucket_start,
               count(*) AS participants,
               coalesce(sum(cardinality(country_codes)), 0) AS country_selections
        FROM votes, bounds
        WHERE created_at >= window_start
          AND created_at < current_hour + interval '1 hour'
        GROUP BY date_trunc('hour', created_at)
    )
    SELECT buckets.bucket_start,
           coalesce(hourly.participants, 0) AS participants,
           coalesce(hourly.country_selections, 0) AS country_selections
    FROM buckets
    LEFT JOIN hourly USING (bucket_start)
    ORDER BY buckets.bucket_start
    """
)

HOURLY_SELECTION_SQL = text(
    """
    SELECT date_trunc('hour', created_at) AS bucket_start,
           cardinality(country_codes) AS countries_selected,
           count(*) AS participants
    FROM votes
    WHERE created_at >= CAST(:now AS timestamptz)
          - make_interval(hours => :lookback_hours)
      AND created_at < date_trunc('hour', CAST(:now AS timestamptz)) + interval '1 hour'
    GROUP BY bucket_start, countries_selected
    ORDER BY bucket_start, countries_selected
    """
)

HOURLY_COUNTRIES_SQL = text(
    """
    SELECT date_trunc('hour', created_at) AS bucket_start,
           country_code,
           count(*) AS votes
    FROM votes
    CROSS JOIN LATERAL unnest(country_codes) AS selected(country_code)
    WHERE created_at >= CAST(:now AS timestamptz)
          - make_interval(hours => :lookback_hours)
      AND created_at < date_trunc('hour', CAST(:now AS timestamptz)) + interval '1 hour'
    GROUP BY bucket_start, country_code
    ORDER BY bucket_start, country_code
    """
)


def aware_utc(moment: datetime) -> datetime:
    if moment.tzinfo is None:
        return moment.replace(tzinfo=timezone.utc)
    return moment.astimezone(timezone.utc)


def fill_selection_distribution(
    counts: dict[int, int],
    settings: Settings,
) -> list[SelectionSizeCount]:
    return [
        SelectionSizeCount(
            countries_selected=size,
            participants=int(counts.get(size, 0)),
        )
        for size in settings.selection_sizes
    ]


def utc_hour(moment: datetime) -> datetime:
    aware = moment if moment.tzinfo else moment.replace(tzinfo=timezone.utc)
    return aware.astimezone(timezone.utc).replace(minute=0, second=0, microsecond=0)


def hourly_bucket_starts(now: datetime, hours: int) -> list[datetime]:
    current = utc_hour(now)
    return [current - timedelta(hours=offset) for offset in range(hours, -1, -1)]


async def fetch_results(
    session: AsyncSession,
    settings: Settings,
    *,
    hours: int,
    now: datetime | None = None,
) -> ResultsResponse:
    generated_at = now or datetime.now(timezone.utc)
    bounded_hours = max(1, min(hours, settings.max_result_hours))

    await session.execute(text("SET LOCAL TIME ZONE 'UTC'"))
    await session.execute(
        text(f"SET LOCAL statement_timeout = {int(settings.result_statement_timeout_ms)}")
    )

    totals_row = (await session.execute(TOTALS_SQL)).one()
    selection_rows = (await session.execute(SELECTION_DISTRIBUTION_SQL)).all()
    country_rows = (await session.execute(COUNTRY_TOTALS_SQL)).all()
    hourly_params = {"now": generated_at, "lookback_hours": bounded_hours}
    hourly_rows = (await session.execute(HOURLY_TOTALS_SQL, hourly_params)).all()
    hourly_selection_rows = (await session.execute(HOURLY_SELECTION_SQL, hourly_params)).all()
    hourly_country_rows = (await session.execute(HOURLY_COUNTRIES_SQL, hourly_params)).all()

    country_totals = [
        CountryVotes(country_code=row.country_code, votes=int(row.votes))
        for row in country_rows
    ]
    global_selection = fill_selection_distribution(
        {int(row.countries_selected): int(row.participants) for row in selection_rows},
        settings,
    )

    countries_by_bucket: dict[datetime, list[CountryVotes]] = {}
    for row in hourly_country_rows:
        bucket = aware_utc(row.bucket_start)
        countries_by_bucket.setdefault(bucket, []).append(
            CountryVotes(country_code=row.country_code, votes=int(row.votes))
        )

    selection_by_bucket: dict[datetime, dict[int, int]] = {}
    for row in hourly_selection_rows:
        bucket = aware_utc(row.bucket_start)
        selection_by_bucket.setdefault(bucket, {})[int(row.countries_selected)] = int(
            row.participants
        )

    last_hours = [
        HourlyBucket(
            bucket_start=aware_utc(row.bucket_start),
            participants=int(row.participants),
            country_selections=int(row.country_selections),
            selection_distribution=fill_selection_distribution(
                selection_by_bucket.get(aware_utc(row.bucket_start), {}),
                settings,
            ),
            countries=countries_by_bucket.get(aware_utc(row.bucket_start), []),
        )
        for row in hourly_rows
    ]

    return ResultsResponse(
        generated_at=generated_at,
        consistency="eventual",
        totals=ResultTotals(
            participants=int(totals_row.participants),
            country_selections=int(totals_row.country_selections),
        ),
        selection_distribution=global_selection,
        top_countries=country_totals[:3],
        country_totals=country_totals,
        last_24_hours=last_hours,
    )
