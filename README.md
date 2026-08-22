# travel-survey

Questionnaire API and UI for travel-country preferences. Participants pick up to five countries; results are counted from every accepted vote.

## Architecture

The public entry point is Nginx. It serves the static HTML/JavaScript UI and load-balances `/api/` to FastAPI. Vote writes go through RabbitMQ so PostgreSQL is not hit on the request path. Result reads query the `votes` table directly.

```mermaid
flowchart LR
    Browser["Browser: HTML, JS, ECharts"] --> Nginx["Nginx: static files and API proxy"]
    Nginx --> ApiPool["FastAPI instance pool"]
    ApiPool -->|"durable publish with confirm"| Rabbit["RabbitMQ quorum queue"]
    Rabbit --> WorkerPool["Vote worker pool"]
    WorkerPool -->|"insert vote"| Writer["PostgreSQL writer"]
    Writer --> ReplicaOne["Read replica 1 optional"]
    Writer --> ReplicaTwo["Read replica 2 optional"]
    ApiPool -->|"result reads"| ReadTarget["Read target"]
    ReadTarget --> Writer
    ReadTarget --> ReplicaOne
    ReadTarget --> ReplicaTwo
```

| Component | Role |
| --- | --- |
| Nginx | Serves the survey and results pages (`en` / `sc` / `tc`). Proxies API traffic. Caches country list and results. Does not retry `POST /votes`. |
| FastAPI | Validates submissions, publishes a durable message, returns `202` with a `receipt_id`. Serves countries, vote status, and result statistics. |
| RabbitMQ | Buffers vote writes during traffic spikes. At-least-once delivery; `receipt_id` makes retries idempotent. |
| Vote worker | Consumes the queue and inserts one append-only row into `votes`. PostgreSQL assigns a numeric `submission_id`. |
| PostgreSQL | System of record. One writer, optional read replicas. Results use `COUNT(*)`, `SUM(cardinality(country_codes))`, and grouping by selection size and hour. |

A vote is `pending` until a worker commits it. Result APIs are eventually consistent by queue drain time, and by replica lag if replicas are used. Infrequent GET aggregation is accepted so inserts stay simple and do not update summary tables.

Full contract: [docs/DEVELOPMENT.md](docs/DEVELOPMENT.md)

## Start on a new machine

Install Docker Desktop or Docker Engine with Compose v2, then from the repo root:

Linux / macOS / Git Bash:

```bash
chmod +x scripts/install.sh
./scripts/install.sh
```

Windows PowerShell:

```powershell
powershell -ExecutionPolicy Bypass -File scripts\install.ps1
```

The script checks Docker, creates `.env` from `.env.example` if needed, generates local passwords, builds images, runs migrations, and starts Postgres, RabbitMQ, the API, vote worker, and Nginx.

Open:

- Survey: http://127.0.0.1/
- Results: http://127.0.0.1/results.html

Existing `.env` files are not overwritten. Volumes are never deleted.
