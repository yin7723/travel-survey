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

The script checks Docker, creates `.env` from `.env.example` if needed, generates local passwords, builds images, runs migrations, and starts Postgres, RabbitMQ, the API, vote worker, and Nginx.

Open:

- Survey: http://127.0.0.1:8080/
- Results: http://127.0.0.1:8080/results.html
- API docs (Swagger): http://127.0.0.1:8080/docs
- OpenAPI JSON: http://127.0.0.1:8080/openapi.json

Existing `.env` files are not overwritten. Volumes are never deleted.

## Load test data

After the stack is up, insert random vote rows directly into PostgreSQL (this bypasses the API and RabbitMQ). From the repo root:

```bash
docker compose --profile seed run --rm seed python scripts/generate_votes.py --count 1000000
```

The default is one million rows over the last seven days. Use a smaller `--count` for a quicker local dataset.

## Some ideas

- In this business case, the aggregated results query is assumed to be low-traffic and have 1-minute tolerence on data delay, while the voting is assumed to have a very high traffic with occasional spikes.
- PostgreSQL is used for high efficiency in counting number of country votes in array by inverted indexes, and future expansion on JSON columns.
- Single row per vote instead of a user-vote relational table for faster query in aggregated results and lower storage usage.
- The aggregated results are calculated on-the-fly with cache in Nginx server for 1 minute. Performance can improve if counting tables logs the number of votes globally or by country. However, the insert performance will be affected due to the locking of counting tables. It can partially be resolved if the inserting is done in large batch, by consuming a batch of messages.
- Scaling up of FastAPI and workers can be done by deploying more instances or add more workers in one instance depend on the specification of the server. DB read and write can be separated by having a replica.
- DB write is still the bottleneck. RabbitMQ handles the queuing of DB write jobs. RabbitMQ can also scale up using 3-node config.
- Can consider not checking the status of submission in frontend, as it is making a lot of GET requests.
- Not a nice idea to put plain-text password in .env.
- Can consider cache countries and results output in FastAPI but not Nginx.