# TradeMind AI

Research and paper-trading platform for NSE cash equities with a swing-trading workflow. Deterministic quantitative analysis, with optional LLM explanations that can never place orders or invent prices.

**Status:** Stage 3 (quant foundation: NSE calendar, indicators, strategies, scanner). See [`ARCHITECTURE.md`](ARCHITECTURE.md) for the design and [`DEVELOPMENT_PROGRESS.md`](DEVELOPMENT_PROGRESS.md) for what's done.

> Research and education only. Not investment advice. The MVP has no live order placement.

## Layout

```text
apps/api/        Django product API, Celery tasks
apps/web/        React + TypeScript + Tailwind (Vite)
libs/quant/      Pure-Python quant package (no I/O): NSE calendar, bar validation,
                 indicators, strategies, scanner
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

### First-time setup

In a second terminal, while the stack is running:

```bash
# Your workspace (tenant) and owner login; you'll be prompted for a password
docker compose -f infra/compose.yaml exec api python manage.py create_tenant --name "My Desk" --owner-email you@example.com

# Synthetic demo instruments and a year of daily bars (fictional DEMO* symbols, not market data)
docker compose -f infra/compose.yaml exec api python manage.py load_fixture_data

# Optional: Django admin access
docker compose -f infra/compose.yaml exec api python manage.py createsuperuser
```

Then sign in at http://localhost:5173.

### Run a scan

```bash
# Strategies: trend_pullback, breakout. Read-only; prints each symbol's result or why it was skipped.
docker compose -f infra/compose.yaml exec api python manage.py run_scan --strategy breakout
docker compose -f infra/compose.yaml exec api python manage.py run_scan --strategy trend_pullback \
    --as-of 2026-11-27T16:30:00+05:30 --param rsi_low=35 --json
```

Results are research output on synthetic data, not advice. Saving results as signals comes in Stage 4.

> **Upgrading from Stage 1?** Stage 2 introduces a custom user model, so reset the local database once: `docker compose -f infra/compose.yaml down -v`, then start again.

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

## API

Base path `/api/v1`. JSON only; decimals are strings; instants are UTC.

| Method / route | Who | Purpose |
|---|---|---|
| `GET /health/live`, `GET /health/ready` | anyone | Liveness; readiness of Postgres + Redis |
| `GET /auth/csrf` | anyone | Sets the CSRF cookie |
| `POST /auth/login`, `POST /auth/logout` | anyone / signed in | Session login (rate-limited) and logout |
| `GET /me` | signed in | Profile and tenant memberships |
| `GET /tenant` | tenant member | Current tenant and your role |
| `GET /audit-events` | tenant admin/owner | This tenant's audit trail |
| `GET /instruments?symbol=` | tenant member | Instrument list (cursor-paginated) |
| `GET /candles?instrument=&start=&end=` | tenant member | Daily bars with source, licence-use and `as_of` metadata |

- **Tenant:** send `X-Tenant-ID: <uuid>`; optional if you belong to exactly one tenant. Tenants you don't belong to return 404.
- **Unsafe requests** (POST etc.) need the `X-CSRFToken` header from the `csrftoken` cookie.
- **Errors** always use one envelope; every response carries `X-Request-ID`:

```json
{ "error": { "code": "tenant_not_found", "message": "…", "request_id": "…", "details": {} } }
```
