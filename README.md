# NDR Rescue AI

AI-assisted delivery recovery for failed deliveries (NDRs). It contacts customers in English, Hindi, Hinglish, Tamil, Bangla and Telugu, captures a structured outcome, validates it against business rules, and writes it back to the TMS exactly once. Built for Dellivery's NDR pilot (FDE Round 2).

## Status
Work in progress. Completed: S1 (scaffold), S2 (TMS sandbox contract verified), S3 (database schema and safety constraints), S4 (TMS client with rate limiting, retries/backoff, pagination, idempotency, and lost-response reconciliation), S5 (NDR intake sync + deterministic 6-language conversation engine and safety guards), S6 (real TMS write-backs via outbox, background worker, PII log filter), S8 (official eval API with encrypted evaluator keys and synchronous write-backs).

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

Health check: http://localhost:8000/api/health (reports database and worker status)
Console: http://localhost:3000

## Feature status
| Feature | Status |
|---|---|
| Backend health endpoint (with database & worker check) + console scaffold | Done (S1, S3, S6) |
| TMS sandbox contract verified (shapes only, no PII) - see docs/tms-contract.md | Done (S2) |
| Database schema: shipments, NDR cases, conversations, messages, outcomes, write-back outbox, timeline, jobs, audit logs, encrypted tenant credentials | Done (S3, S8) |
| Database-level safety rules (one committed outcome per case, max one reminder, unique idempotency keys, required data source) | Done (S3) |
| TMS client (pagination, rate limit, retries, idempotency, lost-response handling) | Done (S4) |
| NDR intake sync (GET /v1/ndr polling, upsert, 30-min SLA, SyncRun/TmsCall logs) | Done (S5) |
| Deterministic conversation engine (English, Hindi, Hinglish, Tamil, Bangla, Telugu; slot/address/pincode validation, prepaid, refusal/never-ordered recovery, STOP, polite close, single reminder) | Done (S5+) |
| TMS write-backs via outbox (idempotent, lost-response reconciliation, TMS-only writes), background worker, PII log masking | Done (S6) |
| Official eval API (/api/eval/*), encrypted evaluator keys, synchronous write-backs | Done (S8) |
| Operations console (shipments, conversations, takeover, metrics) | Planned (S9) |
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
| 2026-12-22 | S5 | pytest: 5 NDR intake sync tests (upsert, SLA deadline, idempotent re-sync, unknown reason -> OTHER, salted phone hash, mid-run failure) | Pass |
| 2026-12-22 | S5 | Manual: sync_once run 1 against sandbox - 40 pages, 2000 upserted, 2000 new, 6 retries (5xx), 0 rate limits, 70.4s | Pass |
| 2026-12-22 | S5 | Manual: sync_once run 2 against sandbox - 40 pages, 2000 upserted, 0 new (no duplicates), 5 retries (5xx), 0 rate limits, 66.2s | Pass |
| 2026-12-22 | S5 | pytest: 47 deterministic conversation engine tests (EN/HI/Hinglish/TA openings & reschedules, Sunday/window check, 5-digit & unserviceable pincode, prepaid, refusal/never-ordered RTO, STOP registry, abuse close, no-promise template audit, single reminder + no-response handoff, PII masking/log filter, language detection) — 95 total passing | Pass |
| 2026-12-22 | S5+ | pytest: 16 bonus language tests for Bangla (bn), Marathi (mr), and Telugu (te) — detection, openings, one-turn reschedules, STOP, and 7-language × 27-template safety audit — 111 total passing | Pass |
| 2026-12-22 | S5+ | pytest: Marathi removed; 16 tests verify Bangla (bn), Telugu (te), 5 Hindi Devanagari phrases → Language.HI, and 6-language × 27-template safety audit — 111 total passing | Pass |
| 2026-12-25 | S6 | pytest: 13 S6 write-back tests; 124 total | Pass |
| 2026-12-25 | S8 | pytest: 8 eval API tests + 1 hosting DB URL test (with uvicorn-safe PII log filter & DB-isolated queries); 133 total | Pass |
| 2026-12-25 | S8 | Live: scripts.eval_smoke against local backend + real TMS sandbox (DLVC2A7100000) — exact contract keys, reattempt confirmed and verified in TMS (2026-12-26 evening) | Pass |

## AI usage log
| Date | Tool | Used for | Human verification |
|---|---|---|---|
| 2026-12-21 | Claude (Anthropic) | Discovery, architecture and plan drafts | Reviewed and revised |
| 2026-12-22 | Claude (Anthropic) | S1 scaffold code and setup commands | Run and tested locally |
| 2026-12-22 | Antigravity (Google) | S2 TMS sandbox probe scripts and contract notes | Probes run against the sandbox; shapes reviewed |
| 2026-12-22 | Claude (Anthropic) | S3 database models, migration and constraint tests | Migration applied locally; 10 tests passing |
| 2026-12-22 | Antigravity (Google) | S4 TMS client code (retry, rate limiter, contracts, client, idempotency, reconcile) and tests | 43 tests run and passing locally |
| 2026-12-22 | Antigravity (Google) | S5 NDR intake sync, Alembic context migration, safety guards, 4-language conversation engine, jobs, and tests | Two live sandbox syncs (2000 NDRs, 0 dupes) + 95 tests passing locally |
| 2026-12-22 | Antigravity (Google) | Bonus languages: Bangla (bn), Marathi (mr), and Telugu (te) migration, detection, STOP/guards, templates, and tests | Migration applied locally; 111 tests passing |
| 2026-12-22 | Antigravity (Google) | Removed Marathi (mr) to avoid Hindi/Marathi Devanagari misdetection; added Hindi Devanagari detection tests | 111 tests passing locally |
| 2026-12-25 | Claude (Anthropic) | S6 code, tested in a sandbox copy | Applied and verified locally with Antigravity; 124 tests passing |
| 2026-12-25 | Antigravity (Google) | S6 applied and verified locally (outbox write-backs, worker, PII log filter, README) | 124 tests passing locally |
| 2026-12-25 | Claude (Anthropic) | S8 code, tested in a sandbox copy | Applied and verified locally with Antigravity; 133 tests + live eval_smoke passing |
| 2026-12-25 | Antigravity (Google) | S8 applied and verified locally (eval API, Fernet encryption, DB URL normaliser, uvicorn PII filter fix, live smoke check, README) | 133 tests + live eval_smoke passing |

## Data and privacy
Pilot data contains customer PII. It is kept only in backend/data/ (git-ignored), is never committed, and is never sent to third-party AI services. Secrets live only in local .env files, which are git-ignored. TMS probe output records field names and types only, never values.