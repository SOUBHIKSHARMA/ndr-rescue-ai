# NDR Rescue AI

AI-assisted recovery for failed cash-on-delivery shipments (NDRs) for Dellivery's pilot (FDE Round 2). When a delivery fails, it messages the customer within 30 minutes in English, Hindi, Hinglish or Tamil (plus Bangla and Telugu), agrees a fix (a new slot, a corrected address, paying online, or a return), writes it to the TMS exactly once, and gives the NDR desk a console to watch every chat and take over.

## Live

| What | Link |
|---|---|
| Console (and the eval API through the same address) | https://ndr-rescue-ai-inky.vercel.app |
| WhatsApp-style customer chat (play the customer) | https://ndr-rescue-ai-inky.vercel.app/chat |
| Backend API | https://ndr-rescue-ai.onrender.com |
| API docs | https://ndr-rescue-ai.onrender.com/docs (also `/docs` on the console address) |
| Health | https://ndr-rescue-ai.onrender.com/api/health |

Hosting is free (Render web service + Neon Postgres in Singapore, console on Vercel) and stays live until at least 31 Jan 2027. The free backend sleeps after 15 idle minutes, so **the first request after a quiet period can take about a minute**.

**Official eval API** (exact contract, enabled in production):
- `POST /api/eval/conversations` with `{"awb", "tms_api_key"}` → `{"conversation_id", "messages": [{"text"}]}`
- `POST /api/eval/conversations/{conversation_id}/messages` with `{"text"}` → `{"messages": [{"text"}]}` (returned after any TMS write-back has finished)

## Test logins

| Where | Login | Notes |
|---|---|---|
| Console | `ops@ndr-rescue.demo` / `rescue-demo-2026` | Demo operator, created automatically at startup. Customer names, phones, addresses and pincodes are masked everywhere in the console |
| Customer chat | No login | Pick what went wrong and a language; a test delivery is created in our TMS sandbox and the bot messages you. Open the console alongside to watch the chat live and take it over |

## Feature status

| Requirement | What's built | Status |
|---|---|---|
| M1 Discovery | `docs/discovery.md` (problem, users, workflow, metrics, scope, assumptions, risks) | Done |
| M2 TMS integration | Pagination, 25-calls/min limiter (under the 30 limit), retries with backoff and `Retry-After`, `Idempotency-Key` on every write, lost-response reconciliation by reading the shipment back | Done |
| M3 Agent | Deterministic 6-language engine: openings by failure reason, day/slot within today to +3 days (no Sundays), address with house number, landmark and TMS-validated pincode, prepaid switch, RTO after one gentle check, one reminder then hand-off, abuse close, off-topic redirect | Done |
| M4 Write-back | Re-attempt, address, payment mode, RTO and opt-out written through an outbox, exactly once; shipment timeline | Done |
| M5 Console | Login, live shipment list with filters, conversation view, human takeover and hand back, metrics (contacted, resolved, rescued %, average resolution time, 30-min SLA) | Done |
| M6 Safety | PII masked in logs and the console, addresses never sent to AI services, STOP honoured (even during takeover or after a chat closed), no refunds/discounts/free delivery from the bot or operators | Done |
| Customer channel | WhatsApp-style web chat at `/chat`: creates a real sandbox NDR, chats through the same engine and write-backs, shows operator messages after takeover | Done |
| Official eval API | `/api/eval/*`, evaluator keys encrypted at rest, synchronous write-backs | Done |
| LLM fallback for unclear replies | Designed (model proposes, the same policy validates); not enabled | Not built |
| G2 per-brand configuration | — | Not built |
| G1 evaluation harness | `python -m scripts.eval_harness`: runs the 300 gold conversations from the pilot pack through the real engine **on the local machine** (simulated TMS, rolled-back transaction, anonymised failure output). Results in [docs/eval-results.md](docs/eval-results.md) | Done |
| Real WhatsApp Business API | The WhatsApp-style web chat is the channel (the brief allows it); going live on WhatsApp only swaps the sending layer | Out of scope |

## Bonus features (working live)

| Bonus | How to see it |
|---|---|
| Pincode serviceability check | In the customer chat pick "The courier couldn't find my address" and send an address with a 6-digit pincode. The bot calls the TMS pincode endpoint and writes the address only if the pincode is valid **and** serviceable; otherwise it asks for another pincode |
| Replies in Tamil or Hindi script | In the customer chat pick தமிழ் (Tamil) or हिन्दी (Hindi): the bot writes in Tamil script or Devanagari. Customers who reply in Roman-script Hindi get Hinglish |
| Outbound voice call for non-responders | Not built (needs a paid calling provider); non-responders get one reminder and then go to the desk's "Needs a person" queue |

Also beyond the brief: Bangla and Telugu; the WhatsApp-style customer chat; STOP honoured even during a human takeover or after a chat has closed; one live link that serves the console, the eval API and the API docs.

## Evaluation (G1)

| Run | Overall | Notes |
|---|---|---|
| First run of the harness (before tuning) | 205/300 (68.3%) | Weak on addresses (20%), returns (0%), off-topic redirects (22%) |
| After two rounds of rule fixes driven by the anonymised failures | **300/300 (100%)** | All 9 actions, all 4 languages, every slot/day/address field, 11/11 bad pincodes rejected, 0 forbidden promises |

**Read the 100% carefully:** the rules were tuned on these same 300 conversations, so this is accuracy on known patterns, not a prediction for the organisers' hidden conversations. Every fixed phrasing is kept as a regression test (`tests/test_agent_phrasings.py`). AI cost per rescued shipment is ₹0.00 because the engine makes no model calls; messaging-channel cost is not included. The pilot data stays in git-ignored `backend/data/` and never leaves the machine.

## Console metrics (definitions)

- **Contacted:** cases where the first message was sent.
- **Resolved:** contacted cases with an agreed outcome (re-delivery, address fix, prepaid, return or STOP). No-reply, abusive and escalated chats are hand-offs, not resolutions.
- **Rescued:** cases whose re-delivery, address correction or prepaid switch was confirmed written to the TMS. Rescued % = rescued ÷ contacted.
- **Average resolution time:** first message → agreed outcome.
- **Contacted within 30 minutes:** counted from when the NDR reached our system (sandbox NDRs carry historical attempt times). The from-attempt figure is also returned by `GET /api/console/metrics` as `sla_from_attempt_pct`.

The sandbox's simulated customers never reply, so **"Our sandbox"** shows mostly no-reply hand-offs; **"Evaluator chats"** shows real end-to-end conversations.

## Architecture

See [ARCHITECTURE.md](ARCHITECTURE.md) for the diagram, data model and trade-offs, and `docs/tms-contract.md` for the TMS behaviour observed on the sandbox.

## Local setup (Windows 11, PowerShell)

Prerequisites: Python 3.12, Node.js LTS, PostgreSQL (17 or 18).

Database: create a PostgreSQL user and database for the app, then set `DATABASE_URL` in `backend/.env` (see `backend/.env.example`).

Backend:

    cd backend
    py -3.12 -m venv .venv
    .\.venv\Scripts\Activate.ps1
    python -m pip install -r requirements.txt
    Copy-Item .env.example .env        # then fill in real values (never commit .env)
    python -m alembic upgrade head     # creates the database tables
    python -m pytest -q                # 185 tests
    python -m uvicorn app.main:app --reload --port 8000

Frontend:

    cd frontend
    Copy-Item .env.example .env.local
    npm.cmd install
    npm.cmd run dev

Health check: http://localhost:8000/api/health · Console: http://localhost:3000 (log in with the demo operator above).

`backend/.env.example` lists every setting. `APP_ENCRYPTION_KEY` (a Fernet key) is required for the eval API and the console; `WORKER_ENABLED=true` turns on the 5-minute sync and the reminder/retry jobs.

## Deployment

| Piece | Host | Settings |
|---|---|---|
| Backend | Render web service (free), root `backend` | Build `pip install -r requirements.txt`; start `alembic upgrade head && uvicorn app.main:app --host 0.0.0.0 --port $PORT`; health check `/api/health`; env vars as in `.env.example` with `EVAL_API_ENABLED=true`, `WORKER_ENABLED=true`, `INITIATE_BATCH_SIZE=2000` |
| Database | Neon Postgres (free, no expiry) | Direct (non-pooled) connection string as `DATABASE_URL` |
| Console | Vercel (free), root `frontend` | `NEXT_PUBLIC_API_BASE_URL=https://ndr-rescue-ai.onrender.com`; the console address must be listed in the backend's `CORS_ORIGINS` |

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
| 2026-12-26 | S8 | Live: scripts.eval_smoke against the public Render URL (https://ndr-rescue-ai.onrender.com) — create 200, message 200, bot booked Mon 28 Dec evening, TMS next_attempt confirmed 2026-12-28 evening | Pass |
| 2026-12-26 | S8 | Live: Render logs show a TMS sandbox HTTP 500 on page 6 of the NDR sync, retried automatically and answered 200 | Pass |
| 2026-12-26 | S9 | pytest on laptop: 12 console API tests (login, metrics, filters, PII masking, takeover, refund guard, STOP) + 2 STOP-during-takeover engine tests — 147 total | Pass |
| 2026-12-26 | S9 | Frontend on laptop: npm run lint (0 errors) and npm run build (routes /, /login, /shipments) | Pass |
| 2026-12-26 | S9 | Browser walk-through against a local API: login, overview, shipment list, open chat, take over, refund message blocked (422), operator message sent, hand back | Pass |
| 2026-12-26 | S9 | Live: console on Vercel — demo login, Overview metrics and Needs-a-person list load from the Render API | Pass |
| 2026-12-26 | S9 | Live: https://ndr-rescue-ai-inky.vercel.app/api/health passes through to the backend — status ok, environment production, database ok, worker enabled | Pass |
| 2026-12-26 | S9 | Metrics fix (no-reply not counted as resolved; SLA from receipt): 147 tests passing in a clean copy of the commit; live Overview shows Resolved 1, 100% contacted within 30 minutes | Pass |
| 2026-12-27 | Final | pytest on laptop after pulling the chat, docs and bonus commits: 156 passed; gitleaks over 15 commits: no leaks; pushed and auto-deployed | Pass |
| 2026-12-27 | Final | Live, incognito, real TMS sandbox: customer chat address flow (pincode asked, checked with the TMS, address saved; console showed "Saved in TMS"), Tamil chat opened in Tamil script, console login and shipment view | Pass |
| 2026-12-27 | G1 | Harness on laptop, first run on the 300 gold conversations: 205/300 (68.3%) | Baseline |
| 2026-12-27 | G1 | After two rounds of fixes: pytest on laptop 185 passed; harness on laptop 300/300 (100%), 0 safety violations, 11/11 bad pincodes rejected (tuned on the same set; see Evaluation) | Pass |
| 2026-12-27 | Chat | pytest: 9 customer-chat tests (sandbox NDR creation with Idempotency-Key, English booking written once, Hindi in Devanagari, Hinglish fallback, operator messages after takeover, STOP, tenant isolation, start limit) — 156 total, in a clean copy of the commit | Pass |
| 2026-12-27 | Chat | Browser walk-through against a local stand-in TMS: start chat, off-topic question redirected, "tomorrow evening" booked and confirmed; Tamil cash-not-ready chat opened in Tamil script; console takeover and operator message appeared in the customer chat | Pass |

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
| 2026-12-26 | Claude (Anthropic) | S9 console API + Next.js console, STOP-during-takeover fix, metric definitions fix, one-link API pass-through, deployment guidance (Render, Neon, Vercel), S12 docs | Tested in a clean copy (147 tests, lint, build, browser walk-through); applied, pushed and checked live |
| 2026-12-27 | Claude (Anthropic) | G1 harness, dataset profiler that prints structure only, rule fixes from the anonymised harness failures, regression tests | Harness and 185 tests run on the laptop; for this tuning Claude saw only anonymised failures and aggregate numbers |
| 2026-12-27 | Claude (Anthropic) | WhatsApp-style customer chat (API + page), tests, browser walk-through, doc updates | 156 tests, lint, build and a browser walk-through passing in a clean copy |
| 2026-12-26 | Antigravity (Google) | S9 applied and verified on the laptop (fonts, 24 files, tests, lint, build), handoff notes | 147 tests + lint + build passing locally |

## Data and privacy
Pilot data contains customer PII. It is kept only in `backend/data/` (git-ignored), is never committed, and is never sent to third-party AI services; only aggregate statistics were used during discovery. Secrets live only in local `.env` files and the hosts' environment settings. Every commit is scanned with `gitleaks git . --redact`. TMS probe output records field names and types only, never values.
