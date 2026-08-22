from __future__ import annotations

import argparse
import random
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

import psycopg
from psycopg.types.json import Jsonb

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.core.config import Settings  # noqa: E402
from app.services.results import hourly_bucket_starts  # noqa: E402

DEFAULT_SEED = 20260822
DEFAULT_COUNT = 1_000_000
DEFAULT_BATCH_SIZE = 10_000


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Insert random vote rows for load testing.")
    parser.add_argument("--count", type=int, default=DEFAULT_COUNT)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--batch-size", type=int, default=DEFAULT_BATCH_SIZE)
    parser.add_argument("--days", type=int, default=7)
    parser.add_argument(
        "--deterministic-ids",
        action="store_true",
        help="Derive receipt IDs from the RNG so a rerun can collide instead of appending.",
    )
    return parser.parse_args()


def random_countries(rng: random.Random, codes: list[str], max_selections: int) -> list[str]:
    count = rng.randint(1, max_selections)
    return rng.sample(codes, k=min(count, len(codes)))


def ascending_timestamps(
    rng: random.Random,
    now: datetime,
    days: int,
    count: int,
) -> list[datetime]:
    """Uniform timestamps over the window, assigned in ascending insert order."""
    if count <= 0:
        return []
    window_seconds = days * 24 * 60 * 60
    start = now - timedelta(seconds=window_seconds)
    offsets = [rng.random() * window_seconds for _ in range(count)]
    offsets.sort()
    return [start + timedelta(seconds=offset) for offset in offsets]


def generate_receipt_id(rng: random.Random, deterministic: bool) -> uuid.UUID:
    if not deterministic:
        return uuid.uuid4()
    return uuid.UUID(int=rng.getrandbits(128), version=4)


def insert_batch(connection, rows: list[tuple]) -> None:
    with connection.cursor() as cursor:
        with cursor.copy(
            "COPY votes (receipt_id, country_codes, created_at, user_info) FROM STDIN"
        ) as copy:
            for row in rows:
                copy.write_row(row)


def print_checks(connection, settings: Settings, hours: int = 24) -> None:
    now = datetime.now(timezone.utc)
    with connection.cursor() as cursor:
        cursor.execute("ANALYZE votes")
        cursor.execute("SET TIME ZONE 'UTC'")
        cursor.execute(
            """
            SELECT count(*) AS participants,
                   coalesce(sum(cardinality(country_codes)), 0) AS country_selections
            FROM votes
            """
        )
        participants, country_selections = cursor.fetchone()
        print(f"participants={participants}")
        print(f"country_selections={country_selections}")

        cursor.execute(
            """
            SELECT cardinality(country_codes) AS countries_selected,
                   count(*) AS participants
            FROM votes
            GROUP BY cardinality(country_codes)
            ORDER BY countries_selected
            """
        )
        selection_counts = {int(row[0]): int(row[1]) for row in cursor.fetchall()}
        print("selection_distribution=")
        for size in settings.selection_sizes:
            print(f"  {size}={selection_counts.get(size, 0)}")

        cursor.execute(
            """
            SELECT country_code, count(*) AS votes
            FROM votes
            CROSS JOIN LATERAL unnest(country_codes) AS selected(country_code)
            GROUP BY country_code
            ORDER BY votes DESC, country_code ASC
            LIMIT 5
            """
        )
        print("top_countries=")
        for code, votes in cursor.fetchall():
            print(f"  {code}={votes}")

        cursor.execute(
            """
            SELECT date_trunc('hour', created_at) AS bucket_start,
                   count(*) AS participants
            FROM votes
            WHERE created_at >= now() - make_interval(hours => %s)
              AND created_at < date_trunc('hour', now()) + interval '1 hour'
            GROUP BY 1
            ORDER BY 1
            """,
            (hours,),
        )
        hourly = {row[0]: int(row[1]) for row in cursor.fetchall()}
        print("last_24_hours_participants=")
        for bucket in hourly_bucket_starts(now, hours):
            naive = bucket.replace(tzinfo=None) if bucket.tzinfo else bucket
            count = hourly.get(bucket, hourly.get(naive, 0))
            print(f"  {bucket.isoformat()}={count}")

        cursor.execute(
            """
            SELECT date_trunc('hour', created_at) AS bucket_start,
                   cardinality(country_codes) AS countries_selected,
                   count(*) AS participants
            FROM votes
            WHERE created_at >= now() - make_interval(hours => %s)
              AND created_at < date_trunc('hour', now()) + interval '1 hour'
            GROUP BY 1, 2
            ORDER BY 1, 2
            """,
            (hours,),
        )
        print("last_24_hours_selection_distribution=")
        hourly_selection: dict = {}
        for bucket_start, size, count in cursor.fetchall():
            hourly_selection.setdefault(bucket_start, {})[int(size)] = int(count)
        for bucket in hourly_bucket_starts(now, hours):
            naive = bucket.replace(tzinfo=None) if bucket.tzinfo else bucket
            counts = hourly_selection.get(bucket) or hourly_selection.get(naive) or {}
            parts = ",".join(
                f"{size}:{counts.get(size, 0)}" for size in settings.selection_sizes
            )
            print(f"  {bucket.isoformat()}={parts}")

        cursor.execute(
            """
            SELECT pg_size_pretty(pg_table_size('votes')) AS heap,
                   pg_size_pretty(pg_indexes_size('votes')) AS indexes,
                   pg_size_pretty(pg_total_relation_size('votes')) AS total
            """
        )
        heap, indexes, total = cursor.fetchone()
        print(f"votes_heap={heap}")
        print(f"votes_indexes={indexes}")
        print(f"votes_total={total}")


def main() -> None:
    args = parse_args()
    settings = Settings()
    rng = random.Random(args.seed)
    now = datetime.now(timezone.utc)
    timestamps = ascending_timestamps(rng, now, args.days, args.count)
    started = time.perf_counter()
    inserted = 0

    print(
        f"Generating {args.count} votes seed={args.seed} batch_size={args.batch_size}",
        flush=True,
    )
    with psycopg.connect(settings.database_migrate_url.replace("postgresql+psycopg://", "postgresql://")) as connection:
        connection.autocommit = False
        batch: list[tuple] = []
        try:
            for index in range(args.count):
                countries = random_countries(rng, settings.country_codes, settings.max_selections)
                created_at = timestamps[index]
                user_info = {
                    "query_params": {
                        "campaign": rng.choice(("summer", "winter", "qr", "web")),
                        "source": rng.choice(("seed", "load-test")),
                    }
                }
                batch.append(
                    (
                        generate_receipt_id(rng, args.deterministic_ids),
                        countries,
                        created_at,
                        Jsonb(user_info),
                    )
                )
                if len(batch) >= args.batch_size:
                    insert_batch(connection, batch)
                    connection.commit()
                    inserted += len(batch)
                    elapsed = time.perf_counter() - started
                    rate = inserted / elapsed if elapsed else 0
                    print(
                        f"progress={inserted}/{args.count} rows_per_sec={rate:.1f}",
                        flush=True,
                    )
                    batch = []
            if batch:
                insert_batch(connection, batch)
                connection.commit()
                inserted += len(batch)
        except KeyboardInterrupt:
            connection.rollback()
            print(f"Interrupted after {inserted} committed rows", flush=True)
            raise SystemExit(1)

        elapsed = time.perf_counter() - started
        print(f"inserted={inserted} elapsed_sec={elapsed:.1f}", flush=True)
        print_checks(connection, settings)
        connection.commit()


if __name__ == "__main__":
    main()
