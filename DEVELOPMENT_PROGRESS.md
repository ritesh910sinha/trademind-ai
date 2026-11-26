# TradeMind AI — Development Progress

**Updated:** 27 November 2026  
**Current phase:** Stage 1 — skeleton  
**Status:** Architecture approved; Stage 1 built, awaiting CI and review.

## Decisions (approved 27 November 2026)

1. Python-first **Django modular monolith** with an in-process quantitative package.
2. TimescaleDB and WebSockets **deferred** until there is measured need.
3. **Fixture/mock market data** until a licensed data provider is selected.
4. **No public/paid recommendations and no live order placement** in the MVP, pending Indian legal and broker/exchange review.
5. **Tenant-safe schema from day one**; customer onboarding and subscriptions deferred (single-owner use first).

## Completed

### Stage 0 — Foundation
- Confirmed the repository was empty; no legacy code or data to preserve.
- Evaluated stack options; recommended and approved Django-first.
- Reviewed the four requested open-source projects at repository/documentation level (see `ARCHITECTURE.md` §7).
- Researched Groww API, NSE market-data policy, and SEBI IA/RA/retail API-trading materials.
- Proposed database entities, API outline, repository structure, system flow, risk boundaries, and staged roadmap.

### Stage 1 — Skeleton (in review)
- Monorepo layout: `apps/api`, `apps/web`, `libs/quant`, `infra`, `docs/decisions`.
- Django API: env-driven settings (no secrets in source), PostgreSQL with SQLite fallback for quick local tests, Celery app on Redis, `X-Request-ID` middleware, JSON error envelope, `/api/v1/health/live` and `/api/v1/health/ready` (checks Postgres + Redis, 503 when degraded).
- React + TypeScript + Tailwind (Vite) shell showing API readiness; dev proxy to the API.
- `trademind-quant` package stub (no I/O), installed into the API image.
- Docker Compose: Postgres 17, Redis 7, API, Celery worker, web; ports bound to 127.0.0.1; healthchecks.
- `.env.example`, `.gitignore`, `.dockerignore`, README run instructions, ADR 0001.
- CI: quant tests; Django `check --deploy`, migration drift check, pytest, live readiness against real Postgres/Redis; web typecheck/test/build; compose config validation.

**Verified locally:** quant tests pass; all Python compiles; compose config validates; JSON/YAML configs parse.  
**Not yet verified:** Django tests, web tests/build and a full `docker compose up`. The authoring workspace could not install packages, so CI on the pull request is the first real run.

**Remaining Stage 1 risks:** dependency ranges are not yet locked (commit `package-lock.json` and a Python lock file at Stage 2); no secret-scanning step in CI yet.

## Not started

- Stages 2–8 (identity, quant engine, signals, backtest/paper, Groww read-only, SaaS readiness).
- Source-level dependency/security/license audits of the referenced projects.
- Market data provider selection and commercial license negotiation.
- Indian securities counsel review.
- Groww credential flow/integration tests; no API credentials supplied.

## Known issues

- No licensed market data source selected. Fixture data is the only safe default.
- Groww API account access does not establish rights to redistribute or pool data for a multi-tenant SaaS.
- Paid security-specific recommendations and personalised advice have regulatory implications.
- Retail algo rules, broker implementation and static IP requirements must be rechecked before any execution work.

## Next step

Get Stage 1 CI green and confirm `docker compose up` from a fresh clone (exit criterion). Then Stage 2: authentication, tenant membership/roles, audit/outbox, rate limits, instrument and data-source schemas, fixture data provider.
