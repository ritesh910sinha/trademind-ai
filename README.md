# TradeMind AI

Research and paper-trading platform for NSE cash equities with a swing-trading workflow. Deterministic quantitative analysis, with optional LLM explanations that can never place orders or invent prices.

**Status:** Stage 5 (backtester, paper trading, journal with consent, behaviour insights, full web UI). See [`ARCHITECTURE.md`](ARCHITECTURE.md) for the design and [`DEVELOPMENT_PROGRESS.md`](DEVELOPMENT_PROGRESS.md) for what's done.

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

```bash
# Backtest with Indian delivery charges and 10 bps slippage (read-only)
docker compose -f infra/compose.yaml exec api python manage.py run_backtest --strategy breakout \
    --start 2026-01-01 --end 2026-11-26 --capital 500000
```

Results are research output on synthetic data, not advice. To save results as risk-checked signals, set a risk policy (`PUT /api/v1/risk/policy`) and start a run through the API.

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
| `GET /strategies/catalog`, `GET /strategies`, `GET /strategies/{id}` | tenant member | Built-in strategies and this tenant's saved configs |
| `POST /strategies` | analyst+ | Save a strategy config (`name`, `params`) |
| `POST /strategies/{id}/runs` | analyst+ | Start a scan (202; optional `Idempotency-Key`) |
| `GET /runs/{id}`, `GET /signals`, `GET /signals/{id}` | tenant member | Run status; signals with risk checks, evidence, outcome, AI analysis |
| `GET /strategies/{id}/evidence` | tenant member | Strategy scorecard from real signal outcomes (R multiples) |
| `GET /risk/policy` · `PUT /risk/policy` | member · admin+ | Risk limits; every change is a new audited version |
| `POST /risk/kill-switch` | admin+ | `{"engaged": true}` rejects every new candidate until released |
| `POST /strategies/{id}/backtests` | analyst+ | Backtest (`start`, `end`, optional `horizon_sessions`, `slippage_bps`); 202 |
| `POST /strategies/{id}/walk-forward` | analyst+ | Walk-forward with `param_grid` (≤ 12 combinations), `train_sessions`, `test_sessions`; 202 |
| `GET /backtests`, `GET /backtests/{id}` | tenant member | Metrics, manifest, equity curve, trades; walk-forward folds, DSR and PBO |
| `GET /paper/account` · `POST /paper/account` | member · admin+ | Paper portfolio; open the workspace's virtual account |
| `GET/POST /paper/orders`, `POST /paper/orders/{id}/cancel` | member · analyst+ | Paper orders (`signal`, or `symbol`+`stop`+`target`, or `side: sell`); `Idempotency-Key` required |
| `GET /paper/trades`, `GET /paper/ledger`, `POST /paper/process` | member · admin+ (process) | Closed trades, cash ledger, process sessions now |
| `GET/POST /consents` | signed-in member | Your consent per purpose; withdrawing journal consent erases your journal |
| `GET/POST /journal`, `DELETE /journal/{id}`, `GET /insights` | member with consent | Your journal and behaviour insights |

- **Tenant:** send `X-Tenant-ID: <uuid>`; optional if you belong to exactly one tenant. Tenants you don't belong to return 404.
- **Unsafe requests** (POST etc.) need the `X-CSRFToken` header from the `csrftoken` cookie.
- **Errors** always use one envelope; every response carries `X-Request-ID`:

```json
{ "error": { "code": "tenant_not_found", "message": "…", "request_id": "…", "details": {} } }
```
