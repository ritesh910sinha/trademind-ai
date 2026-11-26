# ADR 0001 — Django modular monolith with in-process quant package

**Status:** Accepted, 27 November 2026

## Context

The repository started empty. The product's differentiator is a Python quantitative and AI analysis system. A Laravel product API with a separate Python analysis service was considered.

## Decision

Use one Python deployment: a Django product API (auth, ORM, migrations, admin, orchestration) plus a pure-Python quantitative package (`libs/quant`) installed into the same image. Celery workers on Redis run background jobs. PostgreSQL is the system of record.

## Consequences

- One language, one deployment, no cross-service contract to keep in sync while the product is small.
- `libs/quant` stays free of Django, I/O and network calls so it can be tested in isolation and extracted behind FastAPI later if isolation, resource profile or team ownership requires it.
- TimescaleDB and WebSockets are deferred until measured need (see `ARCHITECTURE.md` §2).
