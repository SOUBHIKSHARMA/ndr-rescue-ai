# NDR Rescue AI

AI-assisted delivery recovery for failed deliveries (NDRs). It contacts customers in English, Hindi, Hinglish and Tamil, captures a structured outcome, validates it against business rules, and writes it back to the TMS exactly once. Built for Dellivery's NDR pilot (FDE Round 2).

## Status
Work in progress. Completed: S1 (scaffold), S2 (TMS sandbox contract verified), S3 (database schema and safety constraints), S4 (TMS client with rate limiting, retries/backoff, pagination, idempotency, and lost-response reconciliation).

## Local setup (Windows 11, PowerShell)
Prerequisites: Python 3.12, Node.js LTS, PostgreSQL (17 or 18).

Database: create a PostgreSQL user and database for the app, then set DATABASE_URL in backend/.env (see backend/.env.example).

Backend:

    cd backend
    py -3.12 -m venv .venv
    .\.venv\Scripts\Activate.ps1
    python -m pip install -r requirements.txt
    Copy-Item .env.example .env        # then fill in real values
    python -m alembic upgrade head     # creates the database tables
    python -m pytest -q
    python -m uvicorn app.main:app --reload --port 8000

Frontend:

    cd frontend
    Copy-Item .env.example .env.local
    npm.cmd install
    npm.cmd run dev

Health check: http://localhost:8000/api/health (reports database status)
Console: http://localhost:3000

## Feature status
| Feature | Status |
|---|---|
| Backend health endpoint (with database check) + console scaffold | Done (S1, S3) |
| TMS sandbox contract verified (shapes only, no PII) - see docs/tms-contract.md | Done (S2) |
| Database schema: shipments, NDR cases, conversations, messages, outcomes, write-back outbox, timeline, jobs, audit logs | Done (S3) |
| Database-level safety rules (one committed outcome per case, max one reminder, unique idempotency keys, required data source) | Done (S3) |
| TMS client (pagination, rate limit, retries, idempotency, lost-response handling) | Done (S4) |
| Conversation agent (English, Hindi, Hinglish, Tamil) | Planned |
| Write-back + per-shipment timeline | Planned |
| Operations console (shipments, conversations, takeover, metrics) | Planned |
| Evaluation API (/api/eval/*) | Planned |
| Evaluation harness (300 conversations) | Planned |

## Test log
| Date | Stage | Test | Result |
|---|---|---|---|
| 2026-12-22 | S1 | pytest: GET /api/health returns status ok | Pass |
| 2026-12-22 | S1 | Manual: console at localhost:3000 shows live backend status (ok, v0.1.0, local) | Pass |
| 2026-12-22 | S2 | Manual: TMS sandbox read probes (NDR list, shipment, pincode, 404 error) - response shapes recorded | Pass |
| 2026-12-22 | S2 | Manual: TMS sandbox write probes on a synthetic NDR - repeated Idempotency-Key returned identical response | Pass |
| 2026-12-22 | S3 | pytest: health endpoint reports database ok | Pass |
| 2026-12-22 | S3 | pytest: 8 database constraint tests (data source required and validated, no duplicate AWB per tenant, one committed outcome per case, max one reminder, one write-back per case/action, unique idempotency key) | Pass |
| 2026-12-22 | S4 | pytest: 10 retry/backoff and per-tenant rate limiter tests (Retry-After seconds & HTTP-date, cap, jitter, 25/60s rolling window, 429 penalty) | Pass |
| 2026-12-22 | S4 | pytest: 13 TmsClient MockTransport tests (pagination, max_pages, 500/429 retries, 404/409/422 mapping, digit masking, idempotency header reuse, auth secret hygiene, pincode booleans) | Pass |
| 2026-12-22 | S4 | pytest: 10 idempotency and lost-response tests (stable bounded keys, timeout-after-apply dedupe, RECONCILED/AMBIGUOUS paths, is_applied for all 5 actions, 422 skips reconcile) | Pass |

## AI usage log
| Date | Tool | Used for | Human verification |
|---|---|---|---|
| 2026-12-21 | Claude (Anthropic) | Discovery, architecture and plan drafts | Reviewed and revised |
| 2026-12-22 | Claude (Anthropic) | S1 scaffold code and setup commands | Run and tested locally |
| 2026-12-22 | Antigravity (Google) | S2 TMS sandbox probe scripts and contract notes | Probes run against the sandbox; shapes reviewed |
| 2026-12-22 | Claude (Anthropic) | S3 database models, migration and constraint tests | Migration applied locally; 10 tests passing |
| 2026-12-22 | Antigravity (Google) | S4 TMS client code (retry, rate limiter, contracts, client, idempotency, reconcile) and tests | 43 tests run and passing locally |

## Data and privacy
Pilot data contains customer PII. It is kept only in backend/data/ (git-ignored), is never committed, and is never sent to third-party AI services. Secrets live only in local .env files, which are git-ignored. TMS probe output records field names and types only, never values.