# Travel Survey Development Harness

## 1. Purpose

This document is the source of truth for implementing and evaluating the Travel Survey project, including architecture, API, persistence, deployment, testing, and acceptance contracts.

The implementation must remain simple enough to demonstrate, while preserving a credible path for traffic spikes:

- FastAPI provides versioned JSON APIs.
- Nginx serves the static frontend and load-balances API instances.
- HTML, vanilla JavaScript, and Apache ECharts provide the minimal UI.
- PostgreSQL is the system of record.
- RabbitMQ buffers vote writes.
- Docker Compose runs the complete system.

Values marked as a baseline or estimate are starting points to validate, not unsupported production guarantees.

## 2. Scope and terminology

### In scope

- A survey page with country checkboxes and a maximum of five selections.
- Traditional Chinese (`tc`), Simplified Chinese (`sc`), and English (`en`) labels stored in frontend i18n files.
- Append-only vote submission.
- Capture of survey-page query parameters in the vote's `user_info`.
- Aggregate totals, top-three countries, and a rolling 24-hour distribution.
- Horizontal FastAPI scaling, asynchronous writes, PostgreSQL read replicas, and container deployment.
- A deterministic generator for one million test records.

### Explicit decisions

- Every accepted form submission represents one participant and creates one logical row. There is no login, browser identity, or vote replacement.
- A participant may select between one and five unique countries.
- A **participant count** is the number of committed vote rows.
- A **country-selection count** is the sum of the lengths of all `country_codes` arrays. This is also called the total number of votes in charts.
- A **country vote** is one participant selecting one country.
- Country identifiers use uppercase ISO 3166-1 alpha-3 codes, for example `HKG`, `TWN`, `JPN`, `KOR`, and `SGP`.
- All submissions that pass structural validation are valid. Authentication, fraud detection, rate limiting, and deduplication of people are out of scope.
- RabbitMQ delivery is at least once. A server-generated UUID `receipt_id` makes a retried message idempotent without treating separate form submissions as duplicates. PostgreSQL assigns the numeric `submission_id` when the worker inserts the row.
- Result APIs are eventually consistent by a short queue-processing and optional replica-lag interval.

### Out of scope

- User accounts, authentication, authorization, and one-person-one-vote enforcement.
- An administration UI for changing the country list.
- Cross-region disaster recovery.
- Automatic database sharding.
- Pixel-perfect frontend design.

## 3. Functional requirements

### 3.1 Survey page

The survey page must:

1. Display the configured country list as localized checkboxes.
2. Disable unchecked choices after five countries have been selected, while allowing selected choices to be cleared.
3. Reject zero, more than five, duplicate, malformed, or unsupported country codes in both the browser and API.
4. Preserve the page's query-string parameters and send them as `user_info.query_params`.
5. Show clear pending, accepted, and failed states.
6. Generate no participant identity. Pressing submit again is a new participant submission.

Client-side checks are for usability only; the API is authoritative.

### 3.2 Results page

The results page must show:

- Total participants.
- Total country selections.
- Number of participants who selected exactly 1, 2, 3, 4, or 5 countries.
- Top three countries by country-selection count.
- A chart of country-selection totals.
- A rolling last-24-hour distribution in hourly UTC buckets.

ECharts should render:

- A bar chart for all-country totals, sorted by count descending.
- A five-bar participant distribution grouped by number of countries selected.
- A highlighted top-three list or series.
- A stacked bar or multi-line chart for hourly country votes during the last 24 hours.
- A last-24-hour stacked bar chart showing, per hour, how many participants selected exactly 1, 2, 3, 4, or 5 countries.

The browser translates country codes using frontend i18n. The API does not localize country names.

## 4. High-level architecture

```mermaid
flowchart LR
    Browser["Browser: HTML, JS, ECharts"] --> Nginx["Nginx: static files and API proxy"]
    Nginx --> ApiPool["FastAPI instance pool"]
    ApiPool -->|"durable publish with confirm"| Rabbit["RabbitMQ quorum queue"]
    Rabbit --> WorkerPool["Vote worker pool"]
    WorkerPool -->|"insert vote"| Writer["PostgreSQL writer"]
    Writer --> ReplicaOne["Read replica 1 (optional)"]
    Writer --> ReplicaTwo["Read replica 2 (optional)"]
    ApiPool -->|"result reads"| ReadTarget["Read target"]
    ReadTarget --> Writer
    ReadTarget --> ReplicaOne
    ReadTarget --> ReplicaTwo
```

Nginx balances API traffic across healthy FastAPI instances. POST requests validate and durably enqueue submissions instead of waiting for PostgreSQL. Workers consume messages and insert only the source vote row, avoiding counter-row contention on the write path. Result endpoints calculate statistics directly from `votes` through a configured read target.

With no replicas, result reads use the writer. With replicas, ordinary result reads may use one or two replicas and therefore may briefly lag. The submission-status endpoint should use the writer when an immediate authoritative answer is required. Direct aggregation intentionally spends more work on infrequent GET requests to keep frequent inserts simple and fast.

## 5. Write consistency and failure behavior

The submission path is:

1. FastAPI validates the request and generates a UUID `receipt_id` and server timestamp.
2. FastAPI publishes a persistent message to a durable RabbitMQ quorum queue.
3. FastAPI waits for a publisher confirm.
4. On confirm, the API returns `202 Accepted` with `receipt_id` and status `pending`. The numeric `submission_id` does not exist until the worker inserts the row.
5. A worker starts a PostgreSQL transaction.
6. The worker inserts the vote with `ON CONFLICT (receipt_id) DO NOTHING`; PostgreSQL generates the auto-incrementing `submission_id`.
7. The worker commits, then acknowledges the RabbitMQ message.

Consequences:

- A publish failure or confirm timeout returns `503 Service Unavailable`; the client may retry as a new submission.
- Worker failure before commit causes redelivery and no database change.
- Worker failure after commit but before acknowledgement causes redelivery; `receipt_id` prevents double counting.
- When PostgreSQL is unavailable, each worker cancels its consumer, returns prefetched deliveries to the durable queue without incrementing their retry count, and polls the writer until it is healthy before consuming again.
- Invalid or permanently failing messages move to a dead-letter queue after a bounded retry count.
- Operators must be able to inspect queue depth, oldest-message age, retry count, and dead-letter count.
- Graceful shutdown stops accepting new work, finishes the current transaction, and then closes channels and connections.

RabbitMQ protects PostgreSQL from short spikes; it does not create infinite capacity. Alerting and load shedding are required if the queue grows beyond the tested drain capacity.

## 6. API contract

All APIs are under `/api/v1`. JSON uses `snake_case`. Times are RFC 3339 UTC strings. Errors use:

```json
{
  "error": {
    "code": "invalid_country_selection",
    "message": "Select between 1 and 5 unique supported countries",
    "details": {}
  }
}
```

### `GET /api/v1/countries`

Returns enabled codes and display order. Names remain in frontend i18n.

```json
{
  "countries": [
    {"code": "JPN", "display_order": 10},
    {"code": "KOR", "display_order": 20},
    {"code": "SGP", "display_order": 30}
  ],
  "max_selections": 5
}
```

The response needs to be cached by Nginx because the initial country list is deployment configuration.

### `POST /api/v1/votes`

Request:

```json
{
  "country_codes": ["JPN", "KOR"],
  "user_info": {
    "query_params": {
      "campaign": "summer",
      "source": "qr"
    }
  }
}
```

Validation:

- `country_codes` is required and contains 1–5 unique, enabled alpha-3 codes.
- Codes are normalized to uppercase before validation.
- The decoded request body is at most 16 KiB.
- `user_info.query_params` is an object with at most 32 keys.
- Each query key is at most 64 characters and each scalar/list value is at most 512 characters after serialization.

Accepted response:

```json
{
  "receipt_id": "1fc0d80a-89d4-4d3c-b1e7-c60ee72c383a",
  "status": "pending",
  "received_at": "2026-08-22T04:30:00Z"
}
```

Status is `202`. Validation errors are `422`; unavailable queue publishing is `503`.

### `GET /api/v1/votes/status/{receipt_id}`

Returns `pending`, `committed`, `failed`, or `unknown`. A committed response includes the PostgreSQL-generated numeric ID:

```json
{
  "receipt_id": "1fc0d80a-89d4-4d3c-b1e7-c60ee72c383a",
  "submission_id": 1048576,
  "status": "committed"
}
```

The minimum implementation may return `committed` with `submission_id` when `receipt_id` exists in PostgreSQL and `unknown` otherwise. The UI must not imply that `unknown` means rejected.

### `GET /api/v1/results?hours=24`

`hours` defaults to and is capped at 24 for the UI.

```json
{
  "generated_at": "2026-08-22T04:31:00Z",
  "consistency": "eventual",
  "totals": {
    "participants": 1000000,
    "country_selections": 2998124
  },
  "selection_distribution": [
    {"countries_selected": 1, "participants": 200450},
    {"countries_selected": 2, "participants": 199870},
    {"countries_selected": 3, "participants": 201120},
    {"countries_selected": 4, "participants": 198930},
    {"countries_selected": 5, "participants": 199630}
  ],
  "country_totals": [
    {"country_code": "JPN", "votes": 190120}
  ],
  "last_24_hours": [
    {
      "bucket_start": "2026-08-21T04:00:00Z",
      "participants": 120,
      "country_selections": 354,
      "selection_distribution": [
        {"countries_selected": 1, "participants": 22},
        {"countries_selected": 2, "participants": 25},
        {"countries_selected": 3, "participants": 24},
        {"countries_selected": 4, "participants": 27},
        {"countries_selected": 5, "participants": 22}
      ],
      "countries": [
        {"country_code": "JPN", "votes": 48},
        {"country_code": "KOR", "votes": 20}
      ]
    }
  ]
}
```

The endpoint must return 25 hourly buckets for `hours=24` (the current partial UTC hour plus one extra earliest hour so the window reaches exactly 24 hours before `generated_at`). Zero-filled hours are included. The earliest bucket is itself partial: it counts only rows with `created_at >= generated_at - 24 hours`. Nginx caches successful GET responses; FastAPI does not set `Cache-Control`.

`totals.country_selections` is the total number of country choices made by all participants, calculated as `SUM(cardinality(country_codes))`. The top-level `selection_distribution` always contains five entries for selection sizes 1 through 5, including zero-count entries. The sum of its `participants` values must equal `totals.participants`.

Each `last_24_hours[].participants` value is the number of vote rows in that UTC hour that also fall inside the rolling lookback; `last_24_hours[].country_selections` is the number of country choices contained in those rows. Every hourly `selection_distribution` also contains all five selection sizes, including zeros, and its participant counts must sum to that hour's `participants`.

Country totals are ordered by vote count descending, then country code ascending to make ties deterministic. The UI shows the first three entries as the top countries.

### Health endpoints

- `GET /health/live`: process is running; no dependency checks.
- `GET /health/ready`: required dependencies are usable. Readiness fails when RabbitMQ publishing is unavailable or the configured read database is unavailable.

## 7. PostgreSQL model

PostgreSQL `16` or newer is the initial target.

### 7.1 Source-of-truth table

```sql
CREATE TABLE votes (
    submission_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    receipt_id uuid NOT NULL UNIQUE,
    country_codes varchar(3)[] NOT NULL,
    created_at timestamptz NOT NULL,
    user_info jsonb NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX votes_country_codes_gin
    ON votes USING gin (country_codes);

CREATE INDEX votes_created_at_btree
    ON votes (created_at DESC);
```

`submission_id` is database-generated and monotonically allocated, but it is not guaranteed to be gapless because rolled-back transactions and sequence caching may consume values. Code must not use it as a participant-count calculation.

Application validation guarantees uppercase, unique, enabled country codes.

The GIN inverted index accelerates predicates such as:

```sql
SELECT count(*) FROM votes WHERE country_codes @> ARRAY['JPN']::varchar(3)[];
```

It does **not** make `unnest(country_codes)` over the complete table cheap. This design accepts that cost because result requests are infrequent, while avoiding aggregate-table locks on every insert. Run result queries on a read replica when available and consider a short HTTP cache if measurements justify it.

### 7.2 Direct result queries

Participant and country-selection totals require one source-table scan. `cardinality` counts each row's array elements without expanding them:

```sql
SELECT count(*) AS participants,
       coalesce(sum(cardinality(country_codes)), 0) AS country_selections
FROM votes;
```

The global participant distribution groups rows by array cardinality. FastAPI joins the result to the fixed series 1–5 so missing sizes are returned as zero:

```sql
SELECT cardinality(country_codes) AS countries_selected,
       count(*) AS participants
FROM votes
GROUP BY cardinality(country_codes)
ORDER BY countries_selected;
```

All-country counts use one `unnest` aggregation, not one GIN query per configured country:

```sql
SELECT country_code, count(*) AS votes
FROM votes
CROSS JOIN LATERAL unnest(country_codes) AS selected(country_code)
GROUP BY country_code
ORDER BY votes DESC, country_code ASC;
```

FastAPI returns the complete ordered set as `country_totals`. The frontend takes the first three rows for the top-countries list.

Hourly participant and country-selection totals use the `created_at` index to limit the source rows and `generate_series` to preserve empty UTC hours. A lookback of N hours emits N+1 hour-aligned buckets so votes from exactly N hours ago are included:

```sql
WITH bounds AS (
    SELECT
        date_trunc('hour', now()) AS current_hour,
        now() - interval '24 hours' AS window_start
),
buckets AS (
    SELECT generate_series(
        current_hour - interval '24 hours',
        current_hour,
        interval '1 hour'
    ) AS bucket_start
    FROM bounds
),
hourly AS (
    SELECT date_trunc('hour', created_at) AS bucket_start,
           count(*) AS participants,
           sum(cardinality(country_codes)) AS country_selections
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
ORDER BY buckets.bucket_start;
```

The participant selection-size distribution for the same rolling window is grouped by hour and array cardinality:

```sql
SELECT date_trunc('hour', created_at) AS bucket_start,
       cardinality(country_codes) AS countries_selected,
       count(*) AS participants
FROM votes
WHERE created_at >= now() - interval '24 hours'
  AND created_at < date_trunc('hour', now()) + interval '1 hour'
GROUP BY bucket_start, countries_selected
ORDER BY bucket_start, countries_selected;
```

FastAPI combines this result with the generated hourly buckets and fixed selection sizes 1–5, ensuring every hour contains five entries even when no participants selected a particular number of countries.

The per-country distribution for those same hours is calculated from the filtered rows:

```sql
SELECT date_trunc('hour', created_at) AS bucket_start,
       country_code,
       count(*) AS votes
FROM votes
CROSS JOIN LATERAL unnest(country_codes) AS selected(country_code)
WHERE created_at >= now() - interval '24 hours'
  AND created_at < date_trunc('hour', now()) + interval '1 hour'
GROUP BY bucket_start, country_code
ORDER BY bucket_start, country_code;
```

FastAPI merges the hourly query results and emits an empty `countries` array plus five zero-count selection-distribution entries for hours without votes. Database sessions used by these queries must use the UTC timezone so `date_trunc` produces the required UTC buckets. These are exact counts for the database snapshot used by each query. A repeatable-read transaction may be used when all fields in one response must share precisely the same snapshot; otherwise normal read-committed semantics are sufficient for this infrequent dashboard.

Result-query concurrency and statement duration must be bounded so simultaneous full-scan requests cannot starve writes when reads fall back to the writer. Prefer a read replica and optionally cache the complete response for a few seconds; neither option introduces persisted aggregate tables.

### 7.3 Writer, replicas, and pools

- One PostgreSQL writer accepts migrations and worker writes.
- Zero, one, or two streaming read replicas are selectable through Docker Compose profiles; the design can add more later.
- If there are no replicas, reads use the writer.
- Replicas are read-only and asynchronous. Replica lag must be observable.
- Migrations run once against the writer, never independently against replicas.

The writer connection budget is 50 application connections in total, not 50 per process. Pool sizes must be calculated across every API and worker process. PgBouncer in transaction mode is recommended once multiple processes make that budget difficult to enforce. Reserve PostgreSQL connections for migrations, replication, and administration.

## 8. Query-parameter and tracing metadata

The frontend reads `window.location.search`, preserves repeated keys as arrays, and sends the bounded structure in `user_info.query_params`. Empty query strings produce an empty object.

FastAPI adds server-owned metadata under `user_info.server`, for example:

- `request_id`
- `trace_id` when tracing is enabled
- `client_language`
- `received_at`

Do not store or log cookies, authorization headers, or raw IP addresses in `user_info`. Query parameters may contain personal data even though abuse prevention is out of scope, so values must be size-bounded and logs should record keys rather than full values. JSONB is intended for modest metadata, not arbitrary documents.

## 9. Frontend harness

Proposed files:

```text
frontend/
  index.html
  results.html
  assets/
    css/app.css
    js/api.js
    js/i18n.js
    js/survey.js
    js/results.js
    i18n/en.json
    i18n/sc.json
    i18n/tc.json
```

Language selection order is `?lang=`, saved browser preference, browser language, then `en`. Unsupported values fall back to `en`. Query parameters used for local behavior, including `lang`, may still be captured in `user_info` unless explicitly excluded by configuration.

Country codes are data keys; each i18n file maps them to localized names. Translation files must contain the same code set. The results page includes a global five-bar selection-size chart and a stacked hourly selection-size chart in addition to the country charts. Because results are calculated directly from `votes`, the results page defaults to manual refresh or polls no faster than every 30 seconds. It disposes or updates existing ECharts instances rather than creating a new instance on every refresh.

Accessibility minimums include associated checkbox labels, keyboard operation, visible focus, text equivalents for chart totals, and status announcements that do not rely only on color.

## 10. Nginx harness

Nginx must:

- Serve frontend files directly.
- Route `/api/` to an upstream containing one or more FastAPI containers.
- Use passive failure detection and retry only safe/idempotent reads.
- Never automatically retry `POST /votes`, because a confirmed first publish followed by a lost response could create a second valid append-only submission.
- Apply request body and timeout limits.
- Forward `X-Request-ID`, `X-Forwarded-For`, `X-Forwarded-Proto`, and `Host`.
- Cache immutable static assets with content hashes.
- Cache country metadata and result GET responses for 1 minute.

FastAPI must trust forwarded headers only from the internal Nginx network.

## 11. Container and script contract

The future repository should use this shape:

```text
backend/
  app/
    api/
    core/
    db/
    models/
    schemas/
    services/
    worker/
  migrations/
  scripts/generate_votes.py
  tests/
  Dockerfile
database/
  init/
frontend/
nginx/
  nginx.conf
scripts/
  install.ps1
  install.sh
  up.ps1
  up.sh
  migrate.ps1
  migrate.sh
  seed-million.ps1
  seed-million.sh
  down.ps1
  down.sh
compose.yaml
.env.example
```

Docker Compose services:

- `nginx`
- `api` with scalable replicas
- `vote-worker` with scalable replicas
- `rabbitmq` with management UI enabled only for local development
- `postgres-writer`
- optional `postgres-replica-1` and `postgres-replica-2`
- optional `pgbouncer`
- one-shot `migrate` and `seed` services

The install scripts must be idempotent and:

1. Verify supported Docker Engine/Desktop and Compose versions.
2. Copy `.env.example` to `.env` only when `.env` is absent.
3. Generate local-only passwords when practical, without printing secrets.
4. Pull/build images and create named volumes and networks through Compose.
5. Start dependencies, wait for health checks, run migrations, then start application services.
6. Print local survey, results, and health URLs.

They should not silently install Docker itself or erase volumes. Destructive teardown must require an explicit `--volumes` or equivalent flag.

Required configuration includes database writer/read DSNs, the worker database-recovery polling interval, RabbitMQ URL, queue and dead-letter names, supported country codes, pool budgets, log level, and replica mode. Commit `.env.example`; never commit `.env` or credentials.

Images must run as non-root where supported, use pinned major/minor base versions, include health checks, and use multi-stage builds where this materially reduces size.

## 12. One-million-row generator

`backend/scripts/generate_votes.py` must:

- Run inside the backend/seed container and support CLI arguments.
- Default to `1_000_000` rows, a fixed documented random seed, and timestamps uniformly distributed over the preceding seven days, assigned in ascending insert order so they match practical sequential voting.
- Select 1–5 unique enabled countries per row, with configurable weights.
- Let PostgreSQL generate numeric submission IDs; generate unique UUID receipt IDs and small optional `user_info` campaign/tracing samples.
- Use timezone-aware UTC timestamps.
- Insert in configurable batches, initially 5,000–20,000 rows per transaction.
- Prefer PostgreSQL `COPY` or another measured bulk path over one INSERT per row.
- Report rows/second, elapsed time, and progress without logging each row.
- Be safely interruptible; a rerun generates new append-only submissions unless a deterministic-ID mode is explicitly selected.
- Run `ANALYZE`, execute the direct result queries, and print row, country-selection, selection-size, per-country, hourly, and storage checks.

The generator writes directly to PostgreSQL for data setup; it does not benchmark RabbitMQ. A separate load test exercises the public submission API and queue.

Required post-load checks include:

```sql
SELECT count(*) AS participants,
       sum(cardinality(country_codes)) AS country_selections
FROM votes;

SELECT pg_size_pretty(pg_table_size('votes')) AS heap,
       pg_size_pretty(pg_indexes_size('votes')) AS indexes,
       pg_size_pretty(pg_total_relation_size('votes')) AS total;
```

The generated result statistics must match independent source-table checks, including total participants, total country selections, global 1–5 selection-size counts, and participant/selection-size counts for each of the last 25 hourly buckets in a 24-hour lookback.

## 13. Storage estimate for one million rows

Assumptions:

- Average of three selected countries.
- 64-bit identity primary key, UUID receipt key, timezone-aware timestamp, and array overhead.
- Average serialized JSONB metadata around 100 bytes.
- PostgreSQL tuple/page overhead and normal alignment.
- Primary-key, timestamp B-tree, and country-array GIN indexes.

Planning estimate:

- Vote heap: approximately 230–320 MiB.
- Vote indexes: approximately 100–180 MiB.
- Free space and ordinary bloat allowance: 15–25%.
- Expected primary database footprint: roughly **0.4–0.65 GiB** for one million rows under these assumptions.

JSONB size and GIN posting-list shape can materially change the result. The generator's size queries, not this estimate, are authoritative.

Capacity must also account for:

- WAL generated during load and replication, potentially another one to two times the loaded data during the operation.
- One full copy of stored data per read replica.
- Backups and restore staging.
- Container logs and growth beyond one million rows.

For a test environment, provisioning at least 3–5 GiB for the writer volume provides practical room for the dataset, WAL, migrations, and repeated tests. With two replicas and backups, budget separate storage for each copy rather than treating 0.65 GiB as the whole deployment requirement.

## 14. Observability and operations

Use structured JSON application logs with `request_id`, `receipt_id`, and numeric `submission_id` where relevant, plus service name, severity, and duration. Do not log full `user_info`.

Minimum metrics:

- API request rate, status, and latency by route.
- RabbitMQ ready/unacknowledged messages, publish failures, oldest-message age, retries, and dead letters.
- Worker consume rate, transaction latency, and failures.
- PostgreSQL connections, pool wait time, transaction rate, locks, disk usage, and replica lag.
- Result endpoint age and generated timestamp.

Minimum alerts cover sustained queue growth, any dead-letter messages, writer disk pressure, connection saturation, replica lag over the declared consistency window, and repeated readiness failure.

Database backups need a documented restore test. Health checks are not substitutes for monitoring.

## 15. Security and privacy boundaries

Although abusive use is excluded from the assignment:

- Validate all API input and use parameterized SQL.
- Enforce body and metadata limits to protect availability.
- Keep PostgreSQL and RabbitMQ off the public network.
- Expose only Nginx to the host in the default Compose setup.
- Use separate least-privilege database roles for migrations, workers, and read APIs when practical.
- Keep RabbitMQ management and database ports local-only in development.
- Set security headers and a restrictive same-origin CORS policy.
- Store secrets in environment variables or Docker secrets, not source control.
- Document retention and deletion expectations before storing real participant metadata.

## 16. Testing strategy

### Unit tests

- Country-code normalization and 1–5 unique-selection validation.
- `user_info` key/value bounds and reserved-key handling.
- Hour bucketing and zero filling.
- API schema serialization.
- i18n code-set parity.

### Integration tests

- API publish confirm and `503` behavior.
- Worker transaction inserts only the source vote row.
- Duplicate message delivery does not create or count a second row.
- Committed rows receive distinct increasing numeric submission IDs while duplicate receipt delivery keeps the original ID.
- Worker rollback and redelivery.
- Worker pauses consumption during a writer outage, preserves retry counts, and resumes after the writer health check succeeds.
- Dead-letter routing.
- Direct totals equal `COUNT(*)` and `SUM(cardinality(country_codes))` from `votes`.
- Global selection distribution has five buckets, matches direct cardinality grouping, and sums to total participants.
- Country totals equal one source-table `unnest` aggregation; the UI treats the first three as the top countries.
- Hourly output includes 25 buckets for a 24-hour lookback, with a partial earliest hour from `now - 24 hours`, correct participant, country-selection, and five-bucket selection-distribution counts.
- Writer fallback when no read replica is configured.
- Replica endpoints remain read-only.

### End-to-end tests

- Submit 1–5 countries through Nginx and observe committed totals.
- Render all three languages.
- Preserve query parameters into bounded `user_info`.
- Verify totals, the first three `country_totals` as the top countries, global selection distribution, and 25 hourly buckets for a 24-hour lookback with hourly selection distributions.
- Scale API and worker containers without changing behavior.
- Restart RabbitMQ, a worker, an API instance, and the writer under controlled tests without acknowledged-vote loss.

### Load tests

Use two distinct scenarios:

1. **Burst ingestion:** initial baseline of 1,000 POST requests/second for 60 seconds on declared hardware, API p95 below 500 ms while RabbitMQ is healthy, no publish-confirmed submission loss, and eventual queue drain.
2. **Results reads:** measure uncached and optionally cached GET performance against one million rows. Record full-scan cost, p95 latency, replica impact, and the sustainable request rate instead of imposing a high-throughput target on this intentionally infrequent endpoint.

Record hardware, container limits, API/worker counts, pool sizes, queue drain time, and PostgreSQL metrics with every result. If the environment cannot meet the starting baseline, report measured capacity and bottlenecks rather than hiding the result.

## 17. Migration and delivery rules

- Use Alembic for ordered, repeatable PostgreSQL migrations.
- Application startup must not race to run migrations; use the one-shot migration service.
- Migrations must be tested on an empty database and an existing populated database.
- Prefer backward-compatible expand/migrate/contract changes when API and worker versions may overlap.
- Pin Python dependencies with a reproducible lock file.
- Use formatting, linting, type checking, unit tests, integration tests, and container build checks in CI.
- Keep business logic out of route handlers so API, worker, generator, and result-query services share validation and counting rules.

## 18. Phased implementation roadmap

### Phase 1: skeleton and persistence

- Establish backend packaging, settings, logging, migrations, and tests.
- Add the writer schema, constraints, and indexes.
- Add Docker Compose for PostgreSQL and RabbitMQ.

### Phase 2: write path

- Implement vote validation and RabbitMQ publishing.
- Implement idempotent workers that insert only source vote rows.
- Add readiness, retries, dead-letter handling, and integration tests.

### Phase 3: reads and UI

- Implement country and result APIs using direct `votes` queries.
- Build survey/results pages, frontend i18n, and ECharts views.
- Add Nginx static serving and API balancing.

### Phase 4: scaling and data setup

- Add optional replicas and connection-budget enforcement.
- Implement the one-million-row generator and direct result verification.
- Add load tests, failure drills, metrics, and measured storage results.

### Phase 5: delivery hardening

- Add cross-platform install/operation scripts.
- Complete CI, security checks, backup/restore notes.

## 19. Acceptance criteria traceability

| Design requirement | Acceptance evidence |
| --- | --- |
| Country checkbox web interface | Survey page renders the configured localized checkbox list. |
| Maximum five selections | Browser prevents a sixth choice and API rejects invalid cardinality. |
| All cast votes valid; no abuse handling | Scope explicitly excludes identity/fraud controls; every confirmed, structurally valid submission is eventually committed once. |
| Traffic spikes | Durable RabbitMQ buffering, scalable API/workers, bounded pools, and recorded burst test. |
| Participant total | Result API and UI expose `COUNT(*)` from committed `votes`. |
| Countries-selected total | Result API and UI expose `SUM(cardinality(country_codes))` from `votes`. |
| Selection-size distribution | API and bar chart show participant counts for exactly 1, 2, 3, 4, and 5 selected countries, including zero buckets. |
| Total-vote visualization | ECharts renders country-selection totals. |
| Top three countries | UI shows the first three `country_totals` entries; ordering is vote count descending, then country code. |
| Last-24-hour distribution | API emits 25 UTC hourly buckets for a 24-hour lookback, with a partial earliest hour, participant count, country-selection count, five selection-size buckets, and per-country votes; the UI renders the hourly selection-size chart. |
| FastAPI backend | Versioned APIs, health endpoints, worker integration, and tests run in backend containers. |
| HTML, vanilla JS, ECharts | Static survey and result pages use no frontend framework. |
| PostgreSQL array, timestamp, JSON | Each append-only vote row contains `varchar(3)[]`, `timestamptz`, and `jsonb`. |
| Auto-increment submission ID | PostgreSQL assigns a unique `bigint` identity; API status returns it after commit. |
| Inverted index | Migration creates GIN on `country_codes`; query plan is demonstrated for containment queries. |
| ISO alpha-3 codes | Supported values are uppercase ISO 3166-1 alpha-3 and are validated. |
| URL parameters in `user_info` | End-to-end test confirms bounded query parameters persist in JSONB. |
| Nginx frontend and load balancing | Nginx serves static files and distributes API requests across multiple healthy instances. |
| Three languages | `en`, `sc`, and `tc` files have parity and all pages switch/fallback correctly. |
| One writer and optional readers | Compose works with zero, one, and two read replicas; reads fall back to writer. |
| Writer pool size 50 | Metrics/config prove total application writer connections stay within the 50-connection budget. |
| RabbitMQ database protection | Confirmed durable publish, idempotent consumer, retry, dead-letter, and drain tests pass. |
| Docker deployment | A clean machine with supported Docker/Compose starts the stack using the documented scripts. |
| One-million-row script | Seed command generates one million valid rows across one week and verifies direct result queries. |
| Storage estimate | Documentation states assumptions; seed output reports actual heap/index/total sizes for comparison. |

## 20. Definition of done

The project is complete when:

1. Every acceptance row above has an automated test, command output, screenshot, or documented manual verification.
2. A clean checkout can be configured and started through the provided scripts without editing committed files.
3. One million rows can be generated, analyzed, and counted directly from `votes`.
4. Confirmed submissions survive tested process restarts without loss or double counting.
5. Result endpoints return correct direct counts, and their measured one-million-row latency and read-replica impact are documented.
6. The README links to setup, architecture, API usage, load-test results, measured storage, and this harness.
