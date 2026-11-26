# TradeMind AI

Research and paper-trading platform for NSE cash equities with a swing-trading workflow. Deterministic quantitative analysis, with optional LLM explanations that can never place orders or invent prices.

**Status:** Stage 1 (skeleton). See [`ARCHITECTURE.md`](ARCHITECTURE.md) for the design and [`DEVELOPMENT_PROGRESS.md`](DEVELOPMENT_PROGRESS.md) for what's done.

> Research and education only. Not investment advice. The MVP has no live order placement.

## Layout

```text
apps/api/        Django product API, Celery tasks
apps/web/        React + TypeScript + Tailwind (Vite)
libs/quant/      Pure-Python quantitative package (no I/O)
infra/           Docker Compose and Dockerfiles
docs/decisions/  Architecture decision records
```

## Run locally with Docker

Requires Docker with Compose v2.

```bash
cp .env.example .env          # then set POSTGRES_PASSWORD
docker compose -f infra/compose.yaml up --build
```

| Service | URL |
|---|---|
| Web | http://localhost:5173 |
| API liveness | http://localhost:8000/api/v1/health/live |
| API readiness (Postgres + Redis) | http://localhost:8000/api/v1/health/ready |
| Django admin | http://localhost:8000/admin/ |

Create an admin user: `docker compose -f infra/compose.yaml exec api python manage.py createsuperuser`.

## Run tests without Docker

```bash
# Quant package
pip install -e "libs/quant[dev]" && pytest libs/quant

# API (uses SQLite when POSTGRES_HOST is unset; Redis checks are mocked in tests)
cd apps/api && pip install ../../libs/quant -r requirements-dev.txt && DJANGO_DEBUG=true pytest

# Web
cd apps/web && npm install && npm test && npm run typecheck
```

CI (`.github/workflows/ci.yml`) runs all of the above plus a live readiness check against real PostgreSQL and Redis.

## API conventions

Base path `/api/v1`. Errors use one envelope:

```json
{ "error": { "code": "not_found", "message": "…", "request_id": "…", "details": {} } }
```

Every response carries an `X-Request-ID` header for tracing.
