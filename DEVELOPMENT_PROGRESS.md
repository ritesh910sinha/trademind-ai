# TradeMind AI — Development Progress

**Updated:** 27 November 2026  
**Current phase:** Stage 3 — quant foundation  
**Status:** Stages 1–2 and the learning-from-trades plan merged. Stage 3 built, in review.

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

### Stage 1 — Skeleton (merged, PR #1)
- Monorepo layout: `apps/api`, `apps/web`, `libs/quant`, `infra`, `docs/decisions`.
- Django API: env-driven settings (no secrets in source), PostgreSQL with SQLite fallback for quick local tests, Celery app on Redis, `X-Request-ID` middleware, JSON error envelope, `/api/v1/health/live` and `/api/v1/health/ready` (checks Postgres + Redis, 503 when degraded).
- React + TypeScript + Tailwind (Vite) shell showing API readiness; dev proxy to the API.
- `trademind-quant` package stub (no I/O), installed into the API image.
- Docker Compose: Postgres 17, Redis 7, API, Celery worker, web; ports bound to 127.0.0.1; healthchecks.
- `.env.example`, `.gitignore`, `.dockerignore`, README run instructions, ADR 0001.
- CI: quant tests; Django `check --deploy`, migration drift check, pytest, live readiness against real Postgres/Redis; web typecheck/test/build; compose config validation.

CI passed on the PR and after merge. A full `docker compose up` on a developer machine is still to be confirmed.

### Stage 2 — Identity and data boundary (merged, PR #2)
- **Identity:** custom user model (UUID, email login, case-insensitive), session auth for the same-origin web app, CSRF-protected login, logout, `/me`. MFA flag stored; enforcement deferred to Stage 7.
- **Tenancy:** tenants, memberships with roles (viewer < analyst < admin < owner). Server-side tenant resolution from `X-Tenant-ID`; non-member tenants return 404 so IDs can't be probed; `for_tenant()` refuses unscoped queries. `create_tenant` command for the single-owner start.
- **Audit and outbox:** append-only audit events enforced in the ORM and by a PostgreSQL trigger; login success/failure (failed-login emails stored only as a hash), logout and tenant creation are audited. Transactional outbox with retry/backoff, dispatched every 10 s by Celery beat.
- **API conventions:** DRF, JSON only, decimals as strings, cursor pagination, one error envelope for every error, rate limits (anon, user, and a strict login limit) backed by Redis.
- **Market data:** instruments, data sources (licence reference, allowed use, live/synthetic, display permission, retention) and candles with database-enforced OHLC sanity and per-bar provenance (`received_at`, quality flags). Provider adapter contract plus a deterministic synthetic fixture provider (fictional `DEMO*` symbols, IST session times). Whole-batch validation on ingest; `load_fixture_data` command. `/instruments` and `/candles` return source and `as_of` metadata and hide sources not licensed for display.
- **Web:** sign-in/sign-out, workspace and role, instrument list labelled "Synthetic data only".

**Exit criteria:** cross-tenant isolation tests and migrations pass in CI against PostgreSQL (64 API tests, none skipped, including the DB trigger test). Every stored bar records its source and retrieval time.

**Known limits / carried forward:**
- ~~Exchange holidays are not modelled yet~~ — resolved in Stage 3.
- Instruments/candles are shared reference data, not tenant-owned; per-tenant data licensing is revisited before multi-tenant launch (Stage 7).
- Tenant FKs are single-column, not composite `(tenant_id, id)`; isolation is enforced in query scoping and tested. Postgres row-level security remains an option.
- Lock files (`package-lock.json`, Python lock) and a CI secret-scanning step are still to add; the authoring workspace has no package registry access.

### Plan update — learning from trades (merged, PR #3)
- Researched retail trader behaviour in India, AI trading journals (global and Indian), broker trade-history access, DPDP consent rules, SEBI's forthcoming AI guidelines and PaRRVA, and backtest-overfitting literature.
- Added `ARCHITECTURE.md` §13 with a three-layer approach: personal behaviour analytics and a strategy evidence ledger in the MVP; learned signal ranking only post-launch (new Stage 9). Pooled client trades are not used to train price prediction.
- Folded the work into Stages 4–7, added schema entries (`consent_records`, `signal_outcomes`, `strategy_evidence_snapshots`, `journal_entries`, `broker_imports`, `behaviour_insights`, later `ml_datasets`/`ml_models`) and new compliance gates (DPDP, SEBI AI governance, PaRRVA). Recorded as decision 6 in §12.

### Stage 3 — Quant foundation (in review, PR #4)
- **NSE calendar** (`trademind_quant.calendar`): Capital Market holidays and special sessions for 2024–2026 transcribed from NSE circulars, including ad-hoc election holidays, Budget-day weekend sessions, Muhurat sessions with their actual times and 2024 DR-drill sessions. Versioned (`nse-cm-2026.11.27`) with sources. `latest_closed_session(as_of)`; dates outside verified years raise an error instead of guessing.
- **Bars and data quality:** `Bar` model; validation (timezone-aware, IST session date, positive/finite prices, OHLC consistency, volume, ordering/duplicates); `bars_as_of` hides any session not closed by `as_of`; gap detection against the calendar.
- **Indicators:** SMA, EMA, RSI, MACD, Bollinger, true range, ATR, ADX/+DI/−DI, anchored VWAP, OBV, highest/lowest. Pure Python, warm-up periods explicit, non-finite input rejected. Tested with hand-computed cases, invariants, a no-look-ahead property test, and an independent pandas implementation of each formula.
- **Strategies:** deterministic interface returning every condition checked, indicator values and tick-rounded reference levels (entry reference, ATR stop, R-multiple target); parameterised, versioned and config-hashed. Built-in `trend_pullback` v1 and `breakout` v1 (long-only).
- **Scanner:** one outcome per symbol: a result, or a skip reason (no data, invalid data, stale vs the expected session, missing sessions, calendar coverage). Property test: future bars never change a scan.
- **App wiring:** fixture generator follows the NSE calendar (holidays, special-session times; never emits unclosed sessions; flags dates beyond coverage); `load_fixture_data --end`; `run_scan` management command (text or JSON, parameter overrides, as-of, staleness tolerance). Read-only; no persistence yet.

**Exit criteria:** critical calculations have unit tests (59 quant tests run locally; pandas cross-checks included); as-of/no-look-ahead and malformed/stale-data checks demonstrated in tests.

**Known limits / carried forward:**
- The calendar must be extended when NSE publishes the 2027 list (usually mid-December) and whenever NSE adds an ad-hoc holiday; scans after 31 Dec 2026 fail loudly until then.
- Calendar is code data, not the `market_sessions` table yet; move to the database if non-developers need to edit it.
- Strategies have no demonstrated edge; that is Stage 5's job (backtests with costs, walk-forward, overfitting checks).
- Corporate actions (splits/bonuses) are not handled; required before backtesting real data.

## Not started

- Stages 4–9 (signals and risk gate, backtest/paper, Groww read-only, SaaS readiness, execution review, learned ranking).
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

Review and merge Stage 3. Then Stage 4: persisted strategies/scan runs/signals with evidence snapshots, the deterministic risk policy and position sizing, signal outcome tracking (§13 layer 2), and an optional LLM explanation layer that cannot bypass the risk gate.
