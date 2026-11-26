# TradeMind AI — Initial Technical Architecture

**Status:** Approved 27 November 2026 (see §12). Stage 1 implementation authorised.  
**Assessment date:** 26 November 2026  
**Scope:** NSE cash equities, end-of-day/delayed research first, swing-trading workflow, paper trading, read-only Groww account link later.

## 1. Repository assessment

The workspace contains no application files, manifests, migrations, or commits. It is an empty Git repository on `main`. There is no legacy architecture or user data to preserve. This document and `DEVELOPMENT_PROGRESS.md` are the first project artifacts.

## 2. Recommendation

Start with a **Python-first modular monolith** for product APIs and quantitative analysis. Keep PostgreSQL as the durable system of record and Redis for queues, cache, rate limits, and short-lived coordination. This avoids a Laravel-to-Python service boundary and duplicate contracts while the product is small. Do not split into more services until measured load, team ownership, or a security boundary justifies it.

The original Laravel preference remains a valid option, especially if Laravel experience or an existing Laravel codebase is a major asset. Since this repository is empty and the core differentiator is a Python quantitative/AI system, the recommendation is Django for the product backend and a pure-Python quantitative package in the same deployment initially. Django supplies mature authentication, ORM, migrations, admin, and SaaS ecosystem support. FastAPI remains useful if the analysis engine later needs a separate service, but creating that boundary on day one adds operational and contract overhead.

The architecture separates deterministic calculations from language-model interpretation. The quantitative engine and risk service own all prices, quantities, eligibility, and trade rejection. LLMs receive timestamped, provenance-tagged facts and can only return schema-validated analysis text/labels. No model path can place an order.

### Proposed stack

| Area | Choice | Reason / boundary |
|---|---|---|
| Web UI | React + TypeScript + Tailwind; Vite; a maintained chart library behind a chart adapter | User requested React. Keep chart vendor and data licensing replaceable. |
| Product API | Current stable Django release at implementation time; REST API; Django auth/admin/ORM | One Python deployment for product and quantitative domains reduces operational overhead. Pin exact framework/runtime versions when Phase 2 starts. |
| Analysis | Python package within the Django deployment initially; pandas/NumPy; pure functions for indicators and strategy rules | Independent, reproducible calculations with clean module boundaries. Extract behind FastAPI only when isolation, resource profile, or team ownership justifies it. |
| Persistence | PostgreSQL | Relational transactional records and JSONB for versioned evidence/config payloads. Use time partitions for candle volume if needed. |
| Cache / queue | Redis + Celery | Background jobs, locks, throttles, transient quote cache. Never use it as the only record of an order or signal. |
| Realtime | Defer WebSockets until a licensed live feed and product need are established | Begin with polling and queued updates. Add a Django-compatible broadcast layer later. |
| Deployment | Docker Compose for development; containerized production deployment | Postgres, Redis, Django API, worker/scheduler, and frontend. Keep local credentials out of images. |
| Data | Explicit provider adapters, first a deterministic fixture/mock provider | Groww read-only integration is a later phase. A broker API subscription is not assumed to grant redistribution rights to SaaS customers. |

Do **not** add TimescaleDB in the first iteration. Start with PostgreSQL tables and monthly/weekly partitioning only when ingestion and retention volumes justify the operational cost. Revisit TimescaleDB after a representative data-volume test.

## 3. System boundaries and flow

```mermaid
flowchart LR
  UI[React dashboard] --> API[Django product API]
  API --> PG[(PostgreSQL)]
  API --> R[(Redis queues/cache)]
  R --> Worker[Python workers]
  Worker --> Q[Quant package]
  Q --> D[Market data adapters]
  Q --> R
  Worker --> LLM[LLM provider adapter]
  Worker --> Risk[Deterministic risk gate]
  API --> Broker[Groww read-only adapter, later]
  Broker --> G[Groww official API]
  Q --> PG
```

1. Ingestion obtains data from an authorized provider and records provider, instrument, interval, source timestamp, retrieval timestamp, currency, adjustment status, and quality flags.
2. A queued scan selects an instrument universe and a versioned deterministic strategy. Indicator calculations consume only data available at the evaluation timestamp.
3. Quant results produce a candidate plus exact supporting facts. Invalid, stale, incomplete, or out-of-session data yields `no_trade`/`watchlist`, never fabricated prices.
4. Optional analyst agents review this evidence independently. The final LLM response is parsed against a strict JSON schema; parse or provider failure leaves the deterministic result and can suppress publication.
5. The risk service independently validates limits and sizes positions using a configured risk budget, instrument lot/tick constraints, liquidity checks, and portfolio state. Rejection is authoritative.
6. A persisted signal expires and is immutable in its evidence/version snapshot. Paper trades are a separate ledger. A future broker adapter remains read-only until a separately approved regulatory, broker, security, and operational readiness gate.

## 4. Service responsibilities

### Django product backend

- Tenant and user identity, role checks, API versioning, rate limiting, settings, subscriptions/entitlements, audit events, strategy configuration and job orchestration.
- Store signals, runs, portfolios, paper orders/fills, broker connection metadata, and all ownership relationships.
- Enforce tenant scoping at repository/query boundaries and in database keys; authorization must not rely only on UI hiding.
- Publish no public recommendation endpoint until counsel determines the RA/IA and data licensing position.

### Python quantitative package

- Pure, independently testable indicators: SMA, EMA, RSI, MACD, Bollinger Bands, ATR, VWAP, ADX, volume, support/resistance, trend, momentum, breakout.
- Strategy interface: `evaluate(instrument, as_of, bars, config) -> Candidate | NoTrade`; strategy version and config hash accompany every result.
- Reject duplicate timestamps, missing intervals, invalid OHLC relationships, nonpositive prices, out-of-order bars, and data past `as_of`.
- Use `Asia/Kolkata` exchange calendar/session definitions with an explicit versioned holiday source. Persist UTC timestamps and preserve exchange-local session date.

### Risk and execution boundary

- Central policy is deterministic and versioned: per-trade risk, daily loss, max open positions, gross/net/sector exposure, liquidity and price collars, stale-data limits, duplicate idempotency keys, and kill switch.
- Suggested quantity is bounded by both risk budget (`floor(risk_amount / per_share_stop_distance)`) and exposure/liquidity limits, then rounded down to exchange-valid quantity increments.
- Stop/target touch ambiguity within one OHLC candle uses a conservative, documented fill policy. Apply fees, statutory charges, and slippage from versioned schedules; do not hardcode a timeless tax rate.
- Paper broker has its own orders, fills, cash, positions, and reconciliation. It cannot call a live broker implementation.

## 5. Proposed initial database schema

All tenant-owned tables include `tenant_id`; tenant-owned unique keys and foreign keys are composite `(tenant_id, id)` where practical. PostgreSQL row-level security may be added as defense in depth, but application query scoping and tests remain mandatory. Use UUID primary keys, `timestamptz` for instants, `numeric` for money/prices/quantities, and immutable run/signal snapshots.

| Table | Important fields / constraints |
|---|---|
| `tenants` | `id`, `name`, `status`, `created_at`; subscription identity separated from tenant-owned data. |
| `users` | `id`, `email` unique, password hash or external identity, MFA state, status. |
| `tenant_memberships` | `tenant_id`, `user_id`, role (`owner/admin/analyst/viewer`), status; unique tenant/user. |
| `plans`, `subscriptions`, `usage_counters` | Plan version, provider reference, entitlement window, usage; payment provider integration deferred. |
| `instruments` | Canonical `instrument_id`, exchange, segment, symbol, ISIN, name, tick size, lot size, currency, active dates; unique exchange/segment/symbol. |
| `market_data_sources` | Provider, terms/license reference, allowed use, live/delayed flag, retention policy, state. Do not place provider secrets here. |
| `candles` | Source, instrument, interval, start/end, OHLCV, received time, quality/adjustment flags; unique source/instrument/interval/start. Partition by time if warranted. |
| `corporate_actions` | Instrument, action type, ex-date, announcement time, ratio/cash value, source; adjustment lineage. |
| `market_sessions` | Calendar version, exchange, local date, open/close, holiday/session status. |
| `strategies` | Tenant, name, description, version, rules/config JSON, code hash, status; strategy versions immutable after use. |
| `scan_runs` | Tenant, strategy version, universe snapshot, `as_of`, data source IDs, status, started/finished, code/config hashes. |
| `signals` | Tenant, scan run, instrument, side/disposition, entry range, stop, targets, R multiple, quantity, exposure, expiry, state, evidence snapshot, model/risk versions. Price fields nullable for no-trade/watchlist. |
| `agent_analyses` | Tenant, signal/run, role, provider/model/version, structured output, prompt/schema version, input evidence hash, timestamps, failure state. Never store secrets or hidden chain-of-thought; persist concise rationale/evidence. |
| `portfolios`, `portfolio_positions` | Tenant, paper/live-read-only source, currency/cash, instrument, quantity, average cost, mark timestamp and source. Broker snapshots are source-tagged. |
| `risk_policies`, `risk_decisions` | Tenant policy versions/limits; every accepted/rejected proposed trade with reasons, values, policy version and time. |
| `paper_orders`, `paper_fills`, `paper_ledger_entries` | Separate simulated order lifecycle; idempotency key unique per tenant; costs/slippage model version and fill basis. Ledger entries append-only. |
| `broker_connections` | Tenant, broker name, encrypted secret reference, granted scopes, token metadata/expiry, connection status, created/rotated timestamps. Encrypt with managed KMS/key rotation; no plaintext credentials in DB, logs, or source. |
| `broker_snapshots` | Tenant, connection, snapshot type, broker timestamp, retrieval timestamp, payload hash, normalized data. |
| `audit_events` | Tenant, actor, action, subject, request/correlation ID, timestamp, redacted before/after metadata; append-only permissions. |
| `outbox_events` | Transactional outbox for reliable asynchronous job/event delivery. |

Avoid storing duplicate candle series from multiple sources without a clear source identity. Model symbol aliases and effective dates to reduce survivorship/look-up errors. Backtest universe membership must be historical (`instrument_memberships` or equivalent), not today's NSE list retroactively applied.

## 6. REST API outline (initial version)

Base path: `/api/v1`. JSON request/response, UTC RFC 3339 instants, decimal values serialized as strings, cursor pagination, stable error envelope `{ "error": { "code", "message", "request_id", "details" } }`. All user data endpoints require authenticated tenant membership; every mutation checks role and entitlement.

| Method / route | Purpose |
|---|---|
| `GET /me`, `GET /tenant` | Identity and current tenant context. |
| `GET /market/overview`, `GET /instruments`, `GET /candles` | Data only where source terms permit display; response includes source and as-of metadata. |
| `GET/POST /strategies`, `GET /strategies/{id}`, `POST /strategies/{id}/runs` | Version/config management and asynchronous scan/backtest job submission. |
| `GET /runs/{id}` | Run state, errors, source coverage, strategy/code/data versions. |
| `GET /signals`, `GET /signals/{id}` | Tenant-scoped immutable recommendations with evidence, freshness and expiry. |
| `POST /paper/orders`, `GET /paper/orders`, `GET /paper/portfolio` | Simulation only. Requires idempotency key and risk gate. |
| `GET /risk/policy`, `PATCH /risk/policy`, `POST /risk/kill-switch` | Read/update guarded limits; switch action is audited. |
| `GET/POST /broker-connections`, `POST /broker-connections/{id}/sync`, `DELETE /broker-connections/{id}` | Future read-only broker connection lifecycle. Secrets are write-only and never returned. |
| `GET /audit-events`, `GET /usage` | Authorized owner/admin views. |

Async endpoints return `202 Accepted` with `run_id`/`status_url`; mutations use `Idempotency-Key`. Webhook delivery is later, signed, replay-protected, and opt-in. **No live order placement API is in the MVP contract.**

## 7. Open-source evaluation

This is a repository metadata and documentation review, not a source-level security audit, dependency SBOM review, or legal opinion. Before taking code or packages, pin a commit/release, inspect the full license and notices, run dependency and secret scanning in isolation, review transitive licenses, and record provenance.

| Project | Structure / activity / license | Fit, reuse, and limitations |
|---|---|---|
| [OpenAlgo](https://github.com/marketcalls/openalgo) | Public Python Flask + React trading platform with broker adapters, SDKs, data tools and integration surfaces. Its releases page shows active releases through 20 Nov 2026. AGPL-3.0 is identified by the project. | Useful for domain research and broker API behavior, but adopting/embedding/modifying it in a networked proprietary SaaS can trigger strong copyleft obligations; no code copied or dependency added. Build a narrow broker adapter against official Groww docs. Its broad execution-oriented scope does not replace our tenant/risk/compliance needs. Dependency/security review not completed. |
| [TradingAgents](https://github.com/TauricResearch/TradingAgents) | Python multi-agent framework, Apache-2.0; active repository/release activity observed in Nov 2026. Role-based research, bull/bear debate, risk/final decision structure. | Use as architecture inspiration only initially: role separation and evidence review. Its model outputs are not a validated trading edge, and its provider/data/backtest assumptions need independent review. Apache notices/patent/license obligations apply if later reused. Dependencies not audited. |
| [CBT Framework](https://github.com/Trade-With-Claude/cbt-framework) | Small command/agent/template framework with `agents/`, `engine/`, `commands/`, `hooks/`, `references/`; MIT. GitHub showed only four commits at review time. | Workflow and experiment documentation ideas may be useful. It targets Claude Code and advertised crypto venues, not an embedded Indian-equities product. Sparse history is insufficient evidence of mature maintenance. Do not adopt runtime dependency; review individual templates later. Dependency/security not audited. |
| [Claude Trading Skills](https://github.com/agiprolabs/claude-trading-skills) | Agent Skills collection for analysis/backtesting and related finance workflows; MIT, with current repo content claiming 68 skills. | Potential source of checklists and analyst procedures, not a quant runtime or validated strategy. Skills are instructions/examples, crypto/DeFi weighted, and require fact-checking and NSE adaptation. MIT notice required for substantial reuse. Dependencies and scripts must be reviewed individually before use. |

## 8. External services, dependencies, and cost drivers

### Required before a useful production MVP

- **Market data:** licensed source for the intended display, storage, derived analytics, backtesting, and customer distribution use. NSE's data policy explicitly treats commercial market data under agreements/pricing and restricts redistribution unless agreed. A user-authorized Groww account API must not be presumed to license pooling or redistribution to other tenants. Start with synthetic fixtures; acquire an appropriately licensed provider before production market screens/signals.
- **Groww:** active Groww account, Trade API subscription/keys and documented authentication flow. Current cURL documentation says access tokens expire daily at 06:00 and describes API key/secret approval flow; API rate limits vary by category. Implement read-only scopes later and refresh according to official policy; verify conditions at integration time.
- **LLM provider (optional):** Anthropic and/or OpenAI API credentials, budget limits, retention/privacy terms and model availability. Quantitative/paper-trading MVP should run without an LLM.
- **Deployment:** managed PostgreSQL and Redis or a secured container host, TLS/domain, backups, monitoring/error tracking, secrets manager/KMS, email provider, and CI dependency/security scanning.
- **Commercial operations (later):** payment provider, customer support/grievance processes, privacy/data-retention terms, and legal review of SEBI, exchange, broker and data-vendor conditions.

### Main cost drivers (no budget assumed)

Licensed real-time/historical data and redistribution rights; API subscriptions; LLM token volume; database/time-series retention; highly available worker/queue infrastructure; backups/observability; security assessment; and regulatory/legal advice. Obtain provider quotes and usage terms before committing to a commercial feature scope. No cost estimates are asserted because provider plans and licensing terms vary and change.

## 9. Compliance and operational gates

- Paid security-specific research/recommendations may fall under SEBI Research Analyst requirements; personalized portfolio advice may invoke Investment Adviser obligations. SEBI materials state that technical analysis is not by itself an exemption for security-specific research recommendations. Product wording, workflow, customer targeting, and compensation matter; obtain Indian securities counsel before paid signals or advice.
- Retail API algorithmic trading requirements and timelines have changed. SEBI's 2025 circular and subsequent extension provide phased broker/exchange obligations with the framework applying from 1 April 2026. Broker onboarding, order tagging, static IP or other controls must be confirmed against current Groww/exchange implementation before any execution is enabled.
- NSE's data policy requires purpose-specific licensing, and commercial use/redistribution terms are agreement-dependent. A simulated paper product using live exchange data also requires a purpose/terms review; do not assume paper trading is an allowed data use.
- Maintain auditable recommendation rationale, input data/source timestamps, model/schema/version, risk decision, and customer consent/usage records as counsel determines applicable. No returns or profitability claims without reproducible, out-of-sample evidence.

## 10. MVP roadmap and acceptance gates

| Stage | Scope | Exit criteria |
|---|---|---|
| 0 — Foundation (current) | Empty-repo assessment, architecture, schema/API, licensing/service risks, roadmap. | User approves or edits this architecture. No production code before approval. |
| 1 — Skeleton | Monorepo, Docker Compose, Postgres/Redis, Django API, React shell, health checks, env template, CI. | Fresh clone boots from documented steps; no secrets committed. |
| 2 — Identity/data boundary | Authentication, tenant membership/roles, audit/outbox, rate limits; instrument and data-source schemas; fixture provider. | Cross-tenant isolation tests and migrations pass; all data has provenance/freshness. |
| 3 — Quant foundation | Indicator library and deterministic strategy framework; NSE session/calendar adapter; scanner over fixtures then licensed data. | Critical calculations have unit tests; as-of/no-lookahead and malformed/stale data checks demonstrated. |
| 4 — Explainable opportunities | Candidate schema, evidence snapshots, optional LLM provider abstraction with strict JSON schema; deterministic risk policy. | LLM unavailable/malformed output cannot bypass risk or create unsupported prices; every candidate can be rejected. |
| 5 — Backtest + paper | Conservative fills, charges/slippage model, capital/position state, historical universe and corporate actions, OOS/walk-forward, paper ledger. | Reproducible run manifest; no look-ahead leakage checks; metrics include requested performance and exposure statistics. |
| 6 — Groww read-only | Secure broker credential lifecycle; account, holdings, positions, funds and available quotes/history as officially supported. | Sandbox/controlled integration evidence, rate-limit handling, token rotation, no live order path. |
| 7 — SaaS readiness | Subscription entitlements, tenant ops, licensed multi-tenant data arrangement, support/audit/retention, privacy/security review. | Legal and data licensing sign-off, penetration/security review, tested restore/incident procedures. |
| 8 — Execution consideration (not committed) | Only after separate written approval and broker/exchange/regulatory review; adapter order methods remain disabled until then. | Broker/API and exchange requirements satisfied; kill switch, reconciliation, idempotency, static IP/network rules, staged rollout and monitoring approved. |

## 11. Initial repository structure

```text
.
├── apps/
│   ├── api/                    # Django product API and orchestration
│   └── web/                    # React + TypeScript dashboard
├── libs/
│   └── quant/                  # Python quantitative package; optionally extracted behind FastAPI later
├── packages/
│   ├── api-contracts/          # OpenAPI schemas / generated TS types
│   └── shared-fixtures/        # Sanitized deterministic fixtures only
├── infra/
│   ├── docker/                 # Dockerfiles
│   └── compose.yaml
├── docs/
│   ├── data-provenance.md
│   ├── security-model.md
│   └── decisions/              # ADRs
├── ARCHITECTURE.md
├── DEVELOPMENT_PROGRESS.md
├── .env.example
└── README.md
```

This is a proposal, not an instruction to create all these directories now. Keep Django migrations authoritative for application schema; keep API contracts in OpenAPI and generate client types to avoid drift. If Laravel is selected, use Laravel migrations as schema authority and keep the quant package behind a versioned internal contract.

## 12. Decisions

**Resolved 27 November 2026:** all five recommendations below were accepted — Django modular monolith; TimescaleDB and WebSockets deferred; fixture/mock market data until a licensed source is chosen; no public/paid recommendations and no live order placement in the MVP; tenant-safe schema from day one with customer onboarding and subscriptions deferred.

1. Approve Python-first Django modular monolith, or retain Laravel product backend with Python analysis service. Recommendation: Django monolith because the repository is empty and Python is central to quant/AI work; Laravel remains sensible if team skills or future hiring favor it.
2. Approve deferring TimescaleDB and WebSockets pending measured need.
3. Approve fixture/mock market data until a licensed data source is selected.
4. Approve no public/paid recommendations and no live order placement in MVP pending Indian legal and broker/exchange review.
5. Confirm whether MVP is initially single-tenant for the owner's account while retaining tenant-safe schema from day one, or multi-tenant at launch. Recommendation: tenant-safe schema from day one, but defer customer onboarding/subscriptions.

## References reviewed

- [OpenAlgo repository and license](https://github.com/marketcalls/openalgo), [OpenAlgo releases](https://github.com/marketcalls/openalgo/releases)
- [TradingAgents repository](https://github.com/TauricResearch/TradingAgents), [TradingAgents license](https://github.com/TauricResearch/TradingAgents/blob/main/LICENSE)
- [CBT Framework repository](https://github.com/Trade-With-Claude/cbt-framework), [CBT Framework MIT license](https://github.com/Trade-With-Claude/cbt-framework/blob/main/LICENSE)
- [Claude Trading Skills repository](https://github.com/agiprolabs/claude-trading-skills), [MIT license](https://github.com/agiprolabs/claude-trading-skills/blob/main/LICENSE.md)
- [Groww Trade API docs](https://groww.in/trade-api/docs), [Groww cURL docs: auth/rates](https://groww.in/trade-api/docs/curl)
- [NSE Data Sharing & Usage Policy](https://betanseapi.nseindia.com/static/market-data/nse-data-policy)
- [SEBI Research Analyst guidance, 8 Jan 2025](https://www.sebi.gov.in/legal/circulars/jan-2025/guidelines-for-research-analysts_90634.html), [SEBI IA Master Circular, 27 Jun 2025](https://www.sebi.gov.in/legal/master-circulars/jun-2025/master-circular-for-investment-advisers_94821.html)
- [SEBI retail algorithmic trading circular, 4 Feb 2025](https://www.sebi.gov.in/legal/circulars/feb-2025/safer-participation-of-retail-investors-in-algorithmic-trading_91614.html), [extension circular, Sep 2025](https://www.sebi.gov.in/sebi_data/attachdocs/sep-2025/1759232056254.pdf)
