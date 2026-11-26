# TradeMind AI — Development Progress

**Updated:** 27 November 2026  
**Current phase:** Stage 1 — skeleton  
**Status:** Architecture approved; Stage 1 in progress.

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

Build Stage 1 (skeleton): monorepo, Docker Compose, PostgreSQL/Redis, Django API, React shell, health checks, env template, CI. Exit criterion: a fresh clone boots from documented steps with no secrets committed.
