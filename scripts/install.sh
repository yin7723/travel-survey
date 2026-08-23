#!/usr/bin/env bash
# Initialize the Travel Survey Docker environment on a new machine.
# Does not install Docker. Does not delete volumes.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

MIN_DOCKER_MAJOR=24
MIN_COMPOSE_MAJOR=2

die() {
  echo "error: $*" >&2
  exit 1
}

info() {
  echo "==> $*"
}

require_docker() {
  command -v docker >/dev/null 2>&1 || die "Docker is not installed or not on PATH. Install Docker Desktop / Docker Engine and retry."
  docker info >/dev/null 2>&1 || die "Docker daemon is not running. Start Docker and retry."

  local version major
  version="$(docker version --format '{{.Server.Version}}' 2>/dev/null || true)"
  major="${version%%.*}"
  if [[ -z "$major" || "$major" -lt "$MIN_DOCKER_MAJOR" ]]; then
    die "Docker Engine ${MIN_DOCKER_MAJOR}+ is required (found '${version:-unknown}')."
  fi

  if docker compose version >/dev/null 2>&1; then
    COMPOSE=(docker compose)
  elif command -v docker-compose >/dev/null 2>&1; then
    COMPOSE=(docker-compose)
  else
    die "Docker Compose is not available. Install the Compose v2 plugin and retry."
  fi

  local compose_version compose_major
  compose_version="$("${COMPOSE[@]}" version --short 2>/dev/null || true)"
  compose_major="${compose_version%%.*}"
  if [[ -z "$compose_major" || "$compose_major" -lt "$MIN_COMPOSE_MAJOR" ]]; then
    die "Docker Compose v${MIN_COMPOSE_MAJOR}+ is required (found '${compose_version:-unknown}')."
  fi
}

random_secret() {
  if command -v openssl >/dev/null 2>&1; then
    openssl rand -hex 16
    return
  fi
  tr -dc 'a-zA-Z0-9' </dev/urandom | head -c 32
  echo
}

set_env_value() {
  local key="$1"
  local value="$2"
  local tmp
  tmp="$(mktemp)"
  awk -v k="$key" -v v="$value" '
    BEGIN { FS="="; OFS="=" }
    $1 == k { print k "=" v; found=1; next }
    { print }
    END { if (!found) print k "=" v }
  ' .env >"$tmp"
  mv "$tmp" .env
}

ensure_env() {
  if [[ -f .env ]]; then
    info "Using existing .env (not overwritten)"
    return
  fi
  [[ -f .env.example ]] || die ".env.example is missing"
  cp .env.example .env
  info "Created .env from .env.example"

  local postgres_password rabbit_password
  postgres_password="$(random_secret)"
  rabbit_password="$(random_secret)"
  set_env_value POSTGRES_PASSWORD "$postgres_password"
  set_env_value RABBITMQ_PASSWORD "$rabbit_password"
  set_env_value DATABASE_WRITE_URL "postgresql+asyncpg://survey:${postgres_password}@postgres-writer:5432/travel_survey"
  set_env_value DATABASE_MIGRATE_URL "postgresql+psycopg://survey:${postgres_password}@postgres-writer:5432/travel_survey"
  set_env_value RABBITMQ_URL "amqp://survey:${rabbit_password}@rabbitmq:5672/"
  info "Generated local database and RabbitMQ passwords"
}

wait_for_http() {
  local url="$1"
  local attempts="${2:-30}"
  local i
  for ((i = 1; i <= attempts; i++)); do
    if command -v curl >/dev/null 2>&1; then
      curl -fsS "$url" >/dev/null 2>&1 && return 0
    elif command -v wget >/dev/null 2>&1; then
      wget -qO- "$url" >/dev/null 2>&1 && return 0
    else
      return 0
    fi
    sleep 2
  done
  return 1
}

require_docker
ensure_env

info "Building and starting services"
"${COMPOSE[@]}" up -d --build postgres-writer rabbitmq migrate api vote-worker nginx

info "Waiting for Nginx"
if wait_for_http "http://127.0.0.1:8080/health/live" 40; then
  info "Stack is ready"
else
  echo "warning: health check did not succeed yet; containers may still be starting" >&2
  "${COMPOSE[@]}" ps
fi

cat <<'EOF'

Travel Survey is running.

  Survey:  http://127.0.0.1:8080/
  Results: http://127.0.0.1:8080/results.html
  API docs: http://127.0.0.1:8080/docs
  Health:  http://127.0.0.1:8080/health/live

Useful commands (from the repo root):

  docker compose ps
  docker compose logs -f api vote-worker nginx
  docker compose --profile seed run --rm seed python scripts/generate_votes.py --count 1000000
  docker compose down

EOF
