# TradeMind AI — Development Progress

**Updated:** 27 November 2026  
**Current phase:** Stage 5 — backtest and paper trading  
**Status:** Stages 1–4 merged. Stage 5a (backtester, PR #6) and Stage 5b (paper trading, journal, insights, web screens, PR #7, stacked on #6) in review. Stage 5 complete once both merge.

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

### Stage 3 — Quant foundation (merged, PR #4)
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

### Stage 4 — Signals, risk gate, outcomes and explainable AI (merged, PR #5)
- **Risk gate** (`trademind_quant.risk`): kill switch, price levels present, stop below entry, minimum reward-to-risk, maximum stop distance, minimum price, liquidity (20-session average traded value), no duplicate position, maximum open positions, and at least one lot after sizing. Every check is evaluated so rejections list every reason. Position size = min(risk budget ÷ risk per share, position cap, available cash), whole lots.
- **Outcomes** (`trademind_quant.outcomes`): target / stop / expired / pending over a 10-session horizon using only closed sessions; gaps exit at the open; a bar touching both levels counts as a stop. Measured in R from the reference close (real fills and costs are Stage 5).
- **Strategy scorecard** (`trademind_quant.evidence`): sample size, hit rate with Wilson interval, average R, profit factor, max drawdown in R; status incubating (<30 outcomes) / active / under review (average R ≤ 0).
- **Signals app:** tenant-scoped strategy configs (config-hashed), versioned and immutable risk policies with an audited kill switch, scan runs (async, idempotency key, failure recorded), immutable signals storing evidence, risk checks and policy version, outcomes for **every** signal (accepted or rejected), evidence snapshots. Open accepted signals count as positions until the Stage 5 paper ledger. Daily outcome/evidence task at 16:45 IST on weekdays.
- **AI explanations (optional, off by default):** provider abstraction with a standard-library Anthropic adapter, enabled only with `LLM_PROVIDER`, `LLM_MODEL` and an API key. Runs after the risk decision and is stored separately. Strict JSON schema; every non-trivial number must already be in the evidence; promotional claims ("guaranteed", "risk-free") rejected; errors and invalid output are recorded and never affect the signal.
- **API:** `/strategies/catalog`, `/strategies` (create: analyst+), `/strategies/{id}`, `/strategies/{id}/runs` (202 + `Idempotency-Key`), `/strategies/{id}/evidence`, `/runs/{id}`, `/signals`, `/signals/{id}`, `/risk/policy` (update: admin+), `/risk/kill-switch` (admin+).

**Exit criteria:** tests show that AI unavailability, errors and invented numbers cannot change a signal or bypass the risk gate; every rule in the risk gate can reject a candidate; every signal gets an outcome record computed without look-ahead. CI: 89 quant tests, 107 API tests.

**Known limits / carried forward:**
- No web screens for strategies/signals yet (API only); planned alongside Stage 5 paper trading.
- Risk decisions are stored on the signal row rather than a separate `risk_decisions` table; split it out if signals are ever re-evaluated.
- Sector exposure limits need sector data; daily loss limits need the paper ledger (Stage 5).
- No AI provider has been exercised against a live API in this environment; the adapter is tested with a mocked HTTP layer.

### Stage 5a — Backtester (in review, PR #6)
- **Costs** (`trademind_quant.costs`): Groww equity-delivery charges on NSE as of Nov 2026 — brokerage (lower of ₹20 or 0.1%, min ₹5), STT 0.1% both sides, NSE transaction ₹306.99/crore + ₹0.01 IPFT (from 1 Mar 2026), SEBI ₹10/crore, stamp duty 0.015% on buys, DP ₹20 per sell, GST 18% on brokerage/exchange/SEBI/DP. Versioned (`groww-nse-delivery-2026-03`). Slippage in basis points, rounded to the tick against the trader.
- **Corporate actions:** split/bonus back-adjustment in the quant package; `corporate_actions` table; history loader applies them. Dividends recorded but returns are price-only.
- **Engine** (`trademind_quant.backtest`): event-driven daily loop — entries at next open (skipped if the open gaps through stop/target), sized by the live risk gate against current equity/cash/positions; exits with gap, same-bar-stop-first and horizon rules; signals generated only from bars closed that day. Historical universe from listing dates; invalid symbols excluded and listed. Reproducible manifest: strategy hash, policy, cost model, calendar version, data source, SHA-256 data fingerprint.
- **Metrics:** total return, CAGR, volatility, Sharpe, Sortino, max drawdown and its length, average exposure, trades, win rate, average R, profit factor, expectancy (₹), holding period, total charges and their share of gross P&L, turnover.
- **Validation** (`trademind_quant.validation`): walk-forward parameter selection (train → test, rolling); probabilistic and deflated Sharpe ratio; probability of backtest overfitting by CSCV.
- **App:** `backtest_runs` table; `POST /strategies/{id}/backtests` and `/walk-forward` (202, idempotent, analyst+, parameter grid ≤ 12 combinations, ≤ 3 years); `GET /backtests`, `/backtests/{id}`; `run_backtest` management command.

**Exit criteria:** reproducible run manifest (same inputs → identical trades, metrics and manifest hash); no-look-ahead test (future bars change nothing); metrics include performance and exposure statistics. CI: 113 quant tests, 119 API tests.

**Known limits:** no dividends in returns; corporate actions must be entered manually until a data vendor is chosen; pure-Python engine suits tens of symbols, not the full NSE universe (vectorise or move to a worker pool later); walk-forward selects by in-sample Sharpe only.

### Stage 5b — Paper trading, journal, insights, web screens (in review, PR #7)
- **Risk gate:** new daily loss limit (default 2% of capital in realised losses per session) in the quant package and risk policy.
- **Paper trading** (`paper` app): one virtual account per workspace; orders from accepted signals (risk gate re-run against the paper portfolio) or manual buys with stop/target; manual sells; cancel; `Idempotency-Key` required. Orders fill at the next session open with slippage and Groww/NSE charges; gaps through stop/target, the kill switch, the daily loss limit and insufficient cash reject the fill. Open positions exit automatically at stop/target/horizon. Append-only cash ledger; closed round trips recorded. Sessions are processed in order and idempotently (daily at 16:50 IST, or "Process now" for admins); the task refreshes synthetic data first.
- **Consent (DPDP):** append-only consent records for journal/insights, broker import and product improvement; withdrawing journal consent erases the user's journal entries; every change audited.
- **Journal:** notes on paper trades and manual entries for trades made elsewhere (consent required).
- **Behaviour insights** (`trademind_quant.insights`): disposition ratio, stop adherence/oversizing, size after a loss, per-setup win rate with Wilson interval and average R, cost drag — each withheld below 20 trades and always showing its sample size.
- **Web screens:** tabs for Overview, Strategies (create from the catalogue, run scans, start backtests), Signals (conditions, risk checks, outcome, AI explanation, one-click paper trade), Backtests (metrics, equity curve, trades, walk-forward summary), Paper trading (portfolio, positions, orders, closed trades), Journal (consent, insights, entries) and Risk (policy form, kill switch). Role-aware: viewers read, analysts trade and scan, admins change policy and paper account.

**Exit criteria:** insights show sample size and are withheld below the minimum (tested); paper fills, exits, ledger and idempotency tested end to end. CI: 120 quant, 129 API and 6 web tests.

**Known limits:** one paper account per workspace (no reset); orders are market-at-next-open only; insights cover paper and manually entered trades until broker import (Stage 6).

## Not started

- Stage 6 (Groww read-only) needs a Groww account and API key; Stage 7 needs legal, data-licensing and security sign-off; Stage 8 needs separate written approval; Stage 9 is post-launch. (backtest/paper, Groww read-only, SaaS readiness, execution review, learned ranking).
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

Merge #6 then #7. Stage 6 (Groww read-only: holdings, positions, trade history, CSV import into the journal) can start as soon as a Groww Trade API key is available; CSV import can be built before that.
